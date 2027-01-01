"""Main window, session state and Windows events."""

import ctypes
import html
import time
from contextlib import suppress
from ctypes import wintypes

from PySide6.QtCore import QByteArray, QEvent, QRect, QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QActionGroup, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QGridLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSpacerItem,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from iphonedesk.engine import READY, STOP_UNCONFIRMED
from iphonedesk.inputs import TRANSFER_ACTIONS
from iphonedesk.ui import diagnostics, startup, taskbar
from iphonedesk.ui.chat import ChatPanel
from iphonedesk.ui.keyboard import EDITOR_LIMIT, K, PCKeyboard
from iphonedesk.ui.language import Language
from iphonedesk.ui.media import WAKE_TIP, MediaControls, check, title
from iphonedesk.ui.passcode import UNLOCK, PasscodeUnlock
from iphonedesk.ui.picker import PhonePicker
from iphonedesk.ui.preferences import DEFAULT_BOTTOM, Preferences
from iphonedesk.ui.releases import ReleaseNotes, should_show_after_update
from iphonedesk.ui.screen import Screen
from iphonedesk.ui.style import ACCENT, SUBTLE, WINDOW_STYLE, icon
from iphonedesk.ui.wait import MediaWait
from iphonedesk.ui.widgets import DeskDialog, TitleBar, border_hit, button, row
from support import APP_NAME, STATE, VERSION

FRAME_POLL_MS = 8
PLACEMENT_DELAY_MS = 300
COMPACT_CAPTION_WIDTH = 322
ROUTE_LABEL_WIDTH = 364
FORMAT_REFUSED = "PC로 가져올 수 없는 형식입니다. ("
COPY_REFUSALS = {
    "protected": "보호된 내용이라 PC로 가져오지 않았습니다.",
    "format": "PC로 가져올 수 없는 형식입니다.",
    "size": "너무 커서 PC로 가져오지 못했습니다. 글은 512 KB, 이미지는 8 MB와 2,500만 화소까지 됩니다.",
    "several": "여러 개를 한꺼번에 복사하면 PC로 가져올 수 없습니다. 하나씩 복사하세요.",
    "slow": "iPhone이 제때 응답하지 않아 복사한 내용을 가져오지 못했습니다.",
    "busy": "PC 클립보드가 사용 중입니다. iPhone에서 다시 복사하세요.",
    "newer": "PC에서 새로 복사한 내용이 있어 iPhone에서 복사한 내용은 가져오지 않았습니다.",
}


def screen_id(screen):
    return screen.serialNumber() or screen.name()


def visible_placement(rect, screen_name, old_area, minimum):
    """Keep desktop coordinates, including negative ones, unless the display layout changed."""
    matches = [s for s in QApplication.screens() if screen_name and screen_id(s) == screen_name]
    screen = matches[0] if len(matches) == 1 else None
    if screen is not None and isinstance(old_area, QRect) and old_area.isValid():
        rect = rect.translated(screen.availableGeometry().topLeft() - old_area.topLeft())
    if screen is None:
        # A missing monitor may have been renamed or replaced at the same desktop coordinates.
        screen = QApplication.screenAt(rect.center()) or QApplication.primaryScreen()
    area = screen.availableGeometry()
    size = rect.size().expandedTo(minimum).boundedTo(area.size())
    x = max(area.left(), min(rect.x(), area.right() + 1 - size.width()))
    y = max(area.top(), min(rect.y(), area.bottom() + 1 - size.height()))
    return QRect(x, y, size.width(), size.height())


class SaveNotice(QDialog):
    """Keep a late export visible without showing the last phone screen or interrupting the writer."""

    def __init__(self, win):
        super().__init__(
            win,
            Qt.WindowType.Window
            | Qt.WindowType.CustomizeWindowHint
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowMinimizeButtonHint,
        )
        self.setWindowTitle(APP_NAME)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        hidden = Qt.WidgetAttribute.WA_DontShowOnScreen
        self.setAttribute(hidden, win.testAttribute(hidden))
        body = QVBoxLayout(self)
        body.setContentsMargins(22, 18, 22, 18)
        body.setSpacing(12)
        caption = win.ui("저장을 마치는 중입니다. 완료되면 자동으로 종료됩니다.")
        body.addWidget(QLabel(caption))
        progress = QProgressBar()
        progress.setRange(0, 0)
        progress.setAccessibleName(caption)
        body.addWidget(progress)

    def reject(self):
        # Escape must not turn a stalled save back into an invisible process.
        self.showMinimized()


class Window(QWidget):
    def __init__(self, engine, *, local_stats_port=None):
        super().__init__()
        self.engine = engine
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.was_maximized = False
        self.connection = ""
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(icon("logo"))
        self.setObjectName("Desk")
        self.setMinimumSize(260, 442)
        self.offset = 0
        self.state = "pause"
        # The (transport, target, view only) to reconnect. Kept in memory and set only while waiting.
        self.wait_path = None
        self.wait_kind = ""
        # False while the worker still owes a status, such as after ending a share.
        self.wait_settled = False
        self.started = None
        self.last_session = ""
        self.closing = False
        self.transferring = False
        self.wts = False
        self.save_notice = None
        self.session_change = 0
        self.command_timer = QTimer(self)
        self.command_timer.setInterval(250)
        self.command_timer.timeout.connect(self.update_brand)
        self.last_pairing = None
        self.shortcuts = []
        self.settings = QSettings(str(STATE / "window.ini"), QSettings.Format.IniFormat)
        self.pc_mode = self.settings.value("pcKeyboard", True, type=bool) is not False
        self.ui = Language(self.settings.value("language", "auto"))
        self.updater = None
        self.tray = None
        self.open_menu = None
        self.preferences = None
        self.release_notes = None
        self.toast_source = ""
        self.chat = None
        self.was_chat = False
        self.build()
        self.media_ui = MediaControls(self)
        self.passcode = PasscodeUnlock(self)
        self.placement_timer = QTimer(self)
        self.placement_timer.setSingleShot(True)
        self.placement_timer.timeout.connect(self._save_placement)
        self._pending_placement = None
        self._restore_geometry()
        self._last_geometry = self.geometry()
        self._connect_engine()
        self._start_timers()
        self._register_shortcuts()
        self.update_labels()
        self.status("pause", READY)
        self.activity = diagnostics.Activity(self, local_stats_port)

    def _restore_geometry(self):
        rect = self.settings.value("normalGeometry")
        if isinstance(rect, QRect) and rect.isValid():
            name = self.settings.value("geometryScreen")
            area = self.settings.value("geometryArea")
            self.setGeometry(visible_placement(rect, name, area, self.minimumSize()))
            return
        # Keep reading the original Qt blob when there is no explicit desktop rectangle.
        saved = self.settings.value("geometry") if self.settings.contains("geometry") else None
        if isinstance(saved, QByteArray) and self.restoreGeometry(saved):
            return
        available = QApplication.primaryScreen().availableGeometry()
        # Start with the same footprint as a portrait share.
        height = min(1100, int(available.height() * 0.87))
        width = max(364, int((height - 108) * 402 / 874) + 12)
        if not self.sidebar.isHidden():
            width += self.sidebar.width()
        self.resize(min(width, available.width()), height)
        self.move(
            max(available.left(), available.right() - self.width() - 44),
            max(available.top(), available.center().y() - self.height() // 2),
        )

    def _track_placement(self):
        if (
            not self.isVisible()
            or self.closing
            or self.isMinimized()
            or self.isMaximized()
            or self.isFullScreen()
            or (self.chat and (self.chat.docked or self.chat.expanded))
        ):
            return
        rect = self.geometry()
        if rect == self._last_geometry:
            return
        self._last_geometry = rect
        screen = QApplication.screenAt(rect.center()) or self.screen()
        # Snapshot now. The timer can fire after a maximize, minimize or chat expansion.
        self._pending_placement = rect, screen_id(screen), screen.availableGeometry(), self.saveGeometry()
        self.placement_timer.start(PLACEMENT_DELAY_MS)

    def _save_placement(self):
        if self._pending_placement is not None:
            self.placement_timer.stop()
            rect, name, area, qt_geometry = self._pending_placement
            self._pending_placement = None
            self.settings.setValue("normalGeometry", rect)
            self.settings.setValue("geometryScreen", name)
            self.settings.setValue("geometryArea", area)
            self.settings.setValue("geometry", qt_geometry)
        # Closing also flushes preferences when the window hasn't moved.
        self.settings.sync()

    def _connect_engine(self):
        self.engine.status.connect(self.engine_status)
        self.engine.wait_changed.connect(self.wait_changed)
        self.engine.input_result.connect(self.input_result)
        self.engine.phone_copy.connect(self.receive_copy)
        self.engine.copy_refused.connect(self.copy_refused)
        self.engine.receiving_error.connect(self.receiving_failed)
        self.engine.finished.connect(self.done)

    def _start_timers(self):
        self.tick = QTimer(self)
        self.tick.setTimerType(Qt.TimerType.PreciseTimer)
        self.tick.timeout.connect(self.refresh)
        self.tick.start(FRAME_POLL_MS)
        self.toast_timer = QTimer(self)
        self.toast_timer.setSingleShot(True)
        self.toast_timer.timeout.connect(self.message.hide)

    def _register_shortcuts(self):
        for key, cb in [
            ("Ctrl+H", self.home),
            ("Ctrl+Shift+H", lambda: self.media_ui.side_button(self.engine.generation, "wake", probe=True)),
            ("Ctrl+K", self.compose),
            ("Ctrl+R", self.rotate),
            ("Ctrl+,", self.show_preferences),
            ("Ctrl+Up", self.switcher),
            ("Ctrl+Down", self.notifications),
            ("Ctrl+Shift+V", self.copy_only),
            ("Ctrl+Shift+C", self.pause_for_media),
            ("F1", self.guide),
            ("F5", self.reset_input),
            ("F6", self.menu),
            ("F7", lambda: self.scale_window(1 / 1.15)),
            ("F8", lambda: self.scale_window(1.15)),
            ("F11", self.full),
            ("Alt+Left", self.back),
        ]:
            sc = QShortcut(QKeySequence(key), self)
            sc.activated.connect(cb)
            sc.setAutoRepeat(False)
            self.shortcuts.append(sc)

    def set_language(self, choice):
        self.ui = Language(choice)
        self.settings.setValue("language", self.ui.choice)
        self.settings.sync()
        self.update_labels()
        if self.state != "live":
            self.picker.connection_choices()
        if not self.message.isHidden():
            self.toast(self.toast_source)

    def update_labels(self):
        ui = self.ui
        if self.tray is not None:
            self.tray_open.setText(ui("열기"))
            self.tray_quit.setText(ui("종료"))
        for control in self.findChildren(QPushButton):
            source = control.property("sourceTip")
            if source:
                caption = ui(source)
                control.setToolTip(caption)
                control.setAccessibleName(caption.split("  ")[0])
        self.sync_window_buttons()
        self.pc.update_labels()
        self.view.setAccessibleName(ui("iPhone 화면"))
        self.picker.update_labels(ui)
        self.wait.update_labels(ui)
        if self.updater is not None:
            self.updater.refresh()
        self.field.setAccessibleName(ui("iPhone에 입력할 텍스트"))
        self.field.setPlaceholderText(ui("한글·텍스트 입력 후 Enter"))
        self.sync_editor_button()
        self.sync_connection()
        self.update_brand()
        self.media_ui.update()
        self.passcode.update_labels()
        self.view.update()
        if self.chat:
            self.chat.update_labels()
        if self.release_notes is not None:
            self.release_notes.update_labels()

    def build(self):
        self.setStyleSheet(WINDOW_STYLE)
        self.stack = QVBoxLayout(self)
        self.stack.setSpacing(0)
        self.stack.setContentsMargins(0, 0, 0, 0)
        self._build_title_bar()
        self.content = QGridLayout()
        self.content.setSpacing(0)
        self.content.setRowStretch(0, 1)
        self.content.setColumnStretch(0, 1)
        self.stack.addLayout(self.content, 1)
        self.view = Screen(self)
        self.content.addWidget(self.view, 0, 0)
        self.picker = PhonePicker(self)
        self.content.addWidget(self.picker, 0, 0)
        self.wait = MediaWait(self)
        self.wait.hide()
        self.content.addWidget(self.wait, 0, 0)
        self._build_sidebar()
        self._build_input_bar()
        self._build_controls()
        self.sidebar.setHidden(self.settings.value("sidebarHidden", False, type=bool) is True)
        self.picker.view_check.toggled.connect(self.update_controls)
        self.message = QLabel(self)
        self.message.setObjectName("toast")
        self.message.setWordWrap(True)
        self.message.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.hide()
        self.picker.installEventFilter(self)
        self.wait.installEventFilter(self)

    def _build_title_bar(self):
        self.head = TitleBar(self)
        self.compact_caption = False
        bar = row(self.head, (11, 5, 5, 5), 1)
        self.mark = QLabel()
        self.mark.setFixedSize(24, 24)
        self.mark.setPixmap(self.windowIcon().pixmap(QSize(24, 24)))
        self.brand = QLabel(APP_NAME)
        self.brand.setObjectName("brand")
        for item in (self.mark, self.brand):
            item.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            bar.addWidget(item)
            bar.addSpacing(5)
        self.dot = QLabel()
        self.dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.dot.setFixedSize(6, 6)
        bar.addWidget(self.dot)
        bar.addStretch(1)
        self.pin = button("pin", "항상 위에 표시", self.toggle_pin, color=SUBTLE)
        self.pin.setObjectName("pin")
        self.pin.setCheckable(True)
        self.more = button("more", "메뉴 및 단축키", self.menu, color=SUBTLE)
        self.min_btn = button("minimize", "최소화  ·  공유 유지", self.showMinimized, color=SUBTLE)
        self.max_btn = button("maximize", "최대화", self.toggle_maximized, color=SUBTLE)
        self.close_btn = button("close", "닫기  ·  Alt+F4", self.close, color=SUBTLE)
        self.close_btn.setObjectName("close")
        self.caption_buttons = (self.pin, self.more, self.min_btn, self.max_btn, self.close_btn)
        for b in self.caption_buttons:
            if b is self.min_btn:
                sep = QLabel()
                sep.setObjectName("divider")
                sep.setFixedSize(1, 15)
                sep.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                bar.addSpacing(5)
                bar.addWidget(sep)
                bar.addSpacing(5)
            b.setFixedSize(32, 30)
            b.setIconSize(QSize(18, 18) if b in (self.pin, self.more) else QSize(16, 16))
            bar.addWidget(b)
        self.stack.addWidget(self.head)

    def _build_sidebar(self):
        self.sidebar = QWidget()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(52)
        tools = QVBoxLayout(self.sidebar)
        tools.setContentsMargins(0, 10, 0, 7)
        tools.setSpacing(8)
        self.capture_btn = button(
            "camera",
            "화면 캡처  ·  원본 크기 PNG 저장",
            lambda: self.media_ui.request(self.engine.generation, "png"),
            color="#d6b9ff",
        )
        self.record_btn = button(
            "record",
            "iPhone 화면 녹화 시작",
            lambda: self.media_ui.request(
                self.engine.generation, "record", not self.media_ui.state.recording
            ),
            color="#d6b9ff",
        )

        def phone_button(action, tip, *, repeat=False):
            # A release must never send a press started on another iPhone.
            b = button(action, tip, lambda: self.media_ui.side_button(b.property("pressGeneration"), action))
            b.pressed.connect(lambda: b.setProperty("pressGeneration", self.engine.generation))
            if repeat:
                b.setAutoRepeat(True)
                b.setAutoRepeatInterval(160)
            return b

        self.volume_up_btn = phone_button("volume_up", "iPhone 음량 높이기", repeat=True)
        self.volume_down_btn = phone_button("volume_down", "iPhone 음량 낮추기", repeat=True)
        self.lock_btn = phone_button("lock", "iPhone 잠그기")
        self.wake_btn = phone_button("wake", WAKE_TIP)
        self.phone_buttons = (self.volume_up_btn, self.volume_down_btn, self.lock_btn)
        self.stop_btn = button("stopSharing", "화면 공유 종료", self.deactivate, color="#ff99ae")
        self.stop_btn.setObjectName("stopSharing")
        for b in (self.capture_btn, self.record_btn, *self.phone_buttons, self.wake_btn, self.stop_btn):
            if b is self.stop_btn:
                self.stop_divider = QLabel()
                self.stop_divider.setObjectName("divider")
                self.stop_divider.setFixedSize(26, 1)
                tools.addWidget(self.stop_divider, 0, Qt.AlignmentFlag.AlignHCenter)
            b.setFixedSize(38, 38)
            b.setIconSize(QSize(22, 22))
            tools.addWidget(b, 0, Qt.AlignmentFlag.AlignHCenter)
        tools.addStretch()
        self.ai_btn = button("sparkles", "AI 대화", self.toggle_chat, color="#d6b5ff")
        self.ai_btn.setObjectName("chatToggle")
        self.ai_btn.setCheckable(True)
        self.ai_btn.setFixedSize(38, 38)
        self.ai_btn.setIconSize(QSize(25, 25))
        self.ai_dot = QLabel(self.ai_btn)
        self.ai_dot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.ai_dot.setGeometry(27, 2, 9, 9)
        self.ai_dot.hide()
        tools.addWidget(self.ai_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        self.hide_sidebar_btn = button("hideSidebar", "사이드바 숨기기", self.toggle_sidebar, color=SUBTLE)
        self.hide_sidebar_btn.setFixedSize(38, 38)
        self.hide_sidebar_btn.setIconSize(QSize(22, 22))
        tools.addWidget(self.hide_sidebar_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        self.content.addWidget(self.sidebar, 0, 1, 2, 1)

    def sync_record_button(self):
        # Wait for the confirmed media state, including starts and stops from the menu.
        recording = self.media_ui.state.recording
        tip = "녹화 중지 및 저장" if recording else "iPhone 화면 녹화 시작"
        if self.record_btn.property("sourceTip") != tip:
            graphic = icon("recordStop", "#ff89a1") if recording else icon("record", "#d6b9ff")
            for control in (self.record_btn, self.bottom_buttons["record"]):
                control.setProperty("sourceTip", tip)
                control.setToolTip(self.ui(tip))
                control.setAccessibleName(self.ui(tip))
                control.setIcon(graphic)

    def toggle_chat(self):
        if not self.chat:
            self.chat = ChatPanel(self, STATE / "chat")
        if self.chat.isHidden():
            self.chat.open_panel()
        else:
            self.chat.dismiss()

    def toggle_sidebar(self):
        hidden = not self.sidebar.isHidden()
        self.sidebar.setHidden(hidden)
        self.update_controls()
        self.settings.setValue("sidebarHidden", hidden)
        self.settings.sync()

    def _build_input_bar(self):
        # A sibling of the video surface, deliberately outside the window layout.
        # Typing must never resize the phone or shift its touch coordinates.
        self.input_bar = QWidget(self)
        self.input_bar.setObjectName("inputOverlay")
        self.input_bar.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation)
        self.input_bar.setFixedHeight(0)
        editors = row(self.input_bar, (1, 1, 1, 1), gap=0)
        self.pc = PCKeyboard(self)
        self.pc.textChanged.connect(self.update_composition)
        editors.addWidget(self.pc, 1)
        self.composer = QWidget()
        self.editor_top = False
        inp = row(self.composer, (2, 0, 2, 0), 0)
        self.field = QLineEdit()
        self.field.setObjectName("draft")
        self.field.setClearButtonEnabled(True)
        self.field.setMaxLength(EDITOR_LIMIT)
        self.field.setFixedHeight(36)
        self.field.returnPressed.connect(self.submit)
        self.field.installEventFilter(self)
        self.move_btn = button("collapse", "", self.move_editor)
        self.move_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.move_btn.installEventFilter(self)
        self.submit_btn = button("enter", "선택한 iPhone 입력란에 붙여넣기", self.submit, color=ACCENT)
        inp.addWidget(self.move_btn)
        inp.addWidget(self.field, 1)
        inp.addWidget(self.submit_btn)
        editors.addWidget(self.composer, 1)
        self.composer.hide()
        self.view.installEventFilter(self)

    def _build_controls(self):
        self.bottom = QWidget()
        self.bottom.setObjectName("bottom")
        self.bottom.setFixedHeight(52)
        bar = row(self.bottom, gap=0)
        # Keep the navigation buttons in place and the toggle at the same corner.
        area = QWidget()
        bar.addWidget(area, 1)
        self.navigation = QWidget()
        row(area).addWidget(self.navigation)
        self.show_sidebar_btn = button("showSidebar", "사이드바 열기", self.toggle_sidebar, color=ACCENT)
        self.show_sidebar_btn.setObjectName("showSidebar")
        self.show_sidebar_btn.setFixedSize(self.sidebar.width(), self.bottom.height())
        self.show_sidebar_btn.setIconSize(QSize(22, 22))
        bar.addWidget(self.show_sidebar_btn)
        row(self.navigation, (8, 6, 8, 6), 0)
        self.bell_btn = button("bell", "알림 센터  ·  Ctrl+↓", self.notifications, True)
        self.control_center_btn = button("control_center", "제어 센터", self.control_center, True)
        self.home_btn = button("home", "홈  ·  휠 클릭 / Ctrl+H", self.home, True, "#d6b9ff")
        self.home_btn.setObjectName("home")
        self.switch_btn = button("apps", "앱 전환기  ·  Ctrl+↑", self.switcher, True)
        self.text_btn = button(
            "text", "문장 작성  ·  Ctrl+K\nEnter로 iPhone에 붙여넣습니다.", self.compose, True
        )
        self.bottom_buttons = {
            "notifications": self.bell_btn,
            "control_center": self.control_center_btn,
            "home": self.home_btn,
            "switcher": self.switch_btn,
            "compose": self.text_btn,
            "back": button("back", "뒤로 가기  ·  Alt+←", self.back, True),
            "fullscreen": button("full", "전체 화면  ·  F11", self.full, True),
            "rotate": button("rotate", "화면 회전  ·  Ctrl+R", self.rotate, True),
            "capture": button("camera", "화면 캡처", self.capture_btn.click, True, "#d6b9ff"),
            "record": button("record", "iPhone 화면 녹화 시작", self.record_btn.click, True, "#d6b9ff"),
            "chat": button("sparkles", "AI 대화", self.ai_btn.click, True, "#d6b5ff"),
            "camera_wait": button(
                "videoCamera",
                "카메라·마이크 사용  ·  Ctrl+Shift+C",
                self.pause_for_media,
                True,
                "#d6b9ff",
            ),
        }
        for control in self.bottom_buttons.values():
            control.setParent(self.navigation)
            # The unlock button hides some of them. The others stay in place.
            policy = control.sizePolicy()
            policy.setRetainSizeWhenHidden(True)
            control.setSizePolicy(policy)
        saved = self.settings.value("bottomButtons")
        order = tuple(saved.split(",")) if isinstance(saved, str) else ()
        visible = [key for key in order if key != "hidden"]
        if (
            len(order) != len(DEFAULT_BOTTOM)
            or len(visible) != len(set(visible))
            or not all(key in self.bottom_buttons for key in visible)
        ):
            order = DEFAULT_BOTTOM
        self._layout_bottom(order)
        self.content.addWidget(self.bottom, 1, 0)
        # Reserve the navigation row in the picker. Long setup instructions can borrow the space.
        self.navigation_space = QSpacerItem(0, 0)
        self.content.addItem(self.navigation_space, 1, 0)

    def _layout_bottom(self, order):
        self.bottom_order = order
        layout = self.navigation.layout()
        for control in self.bottom_buttons.values():
            layout.removeWidget(control)
            control.hide()
        for key in order:
            if key != "hidden":
                control = self.bottom_buttons[key]
                layout.addWidget(control, 1, Qt.AlignmentFlag.AlignCenter)
                control.show()
        self.navigation.setMaximumWidth(16 + 100 * layout.count())

    def set_bottom_order(self, order):
        self._layout_bottom(order)
        self.update_controls()
        if order == DEFAULT_BOTTOM:
            self.settings.remove("bottomButtons")
        else:
            self.settings.setValue("bottomButtons", ",".join(order))
        self.settings.sync()
        if self.settings.status() == QSettings.Status.AccessError:
            self.toast("하단 바 설정을 저장하지 못했습니다.")

    def eventFilter(self, obj, event):
        if (
            obj in (self.picker, self.wait)
            and event.type() == QEvent.Type.Resize
            and not self.message.isHidden()
        ):
            self.position_toast()
        if obj is self.view and event.type() in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show):
            if not self.media_ui.badge.isHidden():
                self.media_ui.position_badge()
            self.position_input_bar()
        if event.type() == QEvent.Type.KeyPress:
            if obj in (self.field, self.move_btn) and event.key() == K.Key_Escape:
                self.hide_editor()
                return True
            if obj is self.move_btn and event.key() in (K.Key_Return, K.Key_Enter):
                if not event.isAutoRepeat():
                    self.move_editor()
                return True
        return super().eventFilter(obj, event)

    def sync_editor_button(self):
        tip = self.ui("작성창을 아래로 이동" if self.editor_top else "작성창을 위로 이동")
        self.move_btn.setIcon(icon("expand" if self.editor_top else "collapse", SUBTLE))
        self.move_btn.setToolTip(tip)
        self.move_btn.setAccessibleName(tip)

    def move_editor(self):
        self.editor_top = not self.editor_top
        self.sync_editor_button()
        self.position_input_bar()

    def position_input_bar(self):
        view = self.view.geometry()
        width = min(516, max(0, view.width() - 20))
        height = self.input_bar.height()
        x = view.x() + (view.width() - width) // 2
        # Leave a strip below the editor for swipes from the bottom edge.
        gap = max(12, min(28, round(view.height() / 40)))
        if self.editor_top and not self.composer.isHidden():
            # Reserve the upper strip for the recording and audio indicators.
            y = view.y() + 48
        else:
            y = view.y() + view.height() - height - gap
        self.input_bar.setGeometry(x, y, width, height)
        if not self.message.isHidden():
            self.position_toast()

    def update_composition(self):
        live = self.state == "live" and not self.engine.view_only and not self.engine.paused
        manual = live and not self.composer.isHidden()
        automatic = live and self.pc_mode and not manual
        target = self.field if manual else self.pc if automatic else None
        if self.view.focusProxy() is not target:
            self.view.setFocusProxy(target)
        # Keep the IME target focused at zero height so Windows can start the
        # next composition. An empty preview must not obscure the home indicator.
        if not automatic and self.focusWidget() is self.pc:
            # Otherwise Qt moves the focus into the docked chat.
            self.view.setFocus()
        self.pc.setVisible(automatic)
        pending = automatic and bool(self.pc.text() or self.pc.preedit)
        height = 38 if manual or pending else 0
        if self.input_bar.height() != height:
            self.input_bar.setFixedHeight(height)
        self.position_input_bar()

    def engine_status(self, generation, state, message):
        # Queued Qt signals can outlive the connection that produced them.
        if generation == self.engine.generation and not self.closing:
            self.status(state, message)

    def status(self, state, message):
        live = state == "live"
        if self.closing or (live and not self.engine.enabled):
            return
        if self.wait_path is not None:
            if not live:
                self._wait_status(state, message)
                return
            self.wait_path = None
            self.wait_kind = ""
        if self.state != state:
            self.close_menu()
        if not live and self.chat:
            self.chat.disconnected()
        self.state = state
        if self.updater is not None:
            self.updater.refresh()
        self.picker.reset_scan()
        preview = live and self.engine.view_only
        self.update_brand()
        if live:
            self._show_session(message, preview)
        else:
            self._show_picker(state, message)
        self.update_controls()
        self.update_composition()
        self.sync_connection()
        if self.isMinimized() and not self.engine.enabled:
            # A share kept while minimized has ended. Don't look for iPhones until the window is back.
            self.engine.set_minimized(True)
            self.picker.stop_timers()

    def moveEvent(self, event):
        super().moveEvent(event)
        self._track_placement()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._track_placement()
        compact = self.width() < COMPACT_CAPTION_WIDTH
        if self.compact_caption != compact:
            self.compact_caption = compact
            side = 20 if compact else 24
            self.mark.setFixedSize(side, side)
            self.mark.setPixmap(self.windowIcon().pixmap(self.mark.size()))
            # Status colors on the label can change while the window is narrow.
            self.head.setStyleSheet("QLabel#brand {font-size:12px;}" if compact else "")
            self.head.layout().setContentsMargins(4 if compact else 11, 5, 5, 5)
            self.head.layout().setSpacing(0 if compact else 1)
            for button in self.caption_buttons:
                button.setFixedWidth(26 if compact else 32)
        if (event.oldSize().width() >= ROUTE_LABEL_WIDTH) != (self.width() >= ROUTE_LABEL_WIDTH):
            self.sync_connection()

    def sync_connection(self):
        # Keep room for the permission indicator and caption buttons in narrow windows.
        live = self.state == "live" and self.started is not None
        route = self.connection.partition("  ·  ")[0]
        show_route = live and self.width() >= ROUTE_LABEL_WIDTH and route in ("USB", "Wi-Fi")
        self.dot.setText(route if show_route else "")
        if show_route:
            self.dot.setFixedSize(44, 20)
            self.dot.setStyleSheet("border-radius:7px;background:#46335f;color:#ebdaff;font-size:12px;")
        else:
            self.dot.setFixedSize(6, 6)
            colors = {"loading": "#e9b872", "wait": "#a89cb9"}
            color = ACCENT if live else colors.get(self.state, "#758291")
            self.dot.setStyleSheet(f"border-radius:3px;background:{color};")
        hint = self.ui("연결 중" if self.state == "loading" else "연결 안 됨")
        if self.state == "wait":
            hint = self.wait.title.text()
        menu = self.ui("메뉴 및 단축키")
        if live:
            hint = self.connection + "  ·  " + self.started
            menu += "  ·  " + self.ui("화면 공유 종료")
        # Qt detects rich text in tooltips, even when the label itself is plain.
        self.dot.setToolTip(html.escape(hint, quote=False))
        self.dot.setAccessibleName(hint)
        self.more.setToolTip(menu)

    def update_controls(self):
        live = self.state == "live"
        view_only = self.engine.view_only if live else self.picker.view_check.isChecked()
        wake = live and not view_only and self.engine.can_wake()
        ready = live and not self.engine.paused and not wake
        for item in (self.capture_btn, self.stop_divider, self.stop_btn):
            item.setVisible(live)
        self.capture_btn.setEnabled(ready)
        self.record_btn.setEnabled(ready)
        for b in self.phone_buttons:
            b.setVisible(live and not view_only and not (wake and b is self.lock_btn))
            b.setEnabled(ready and not view_only)
        self.wake_btn.setVisible(wake)
        self.wake_btn.setEnabled(wake)
        has_buttons = self.navigation.layout().count() > 0
        locked = live and bool(self.passcode.offer)
        side = locked and not has_buttons and not self.sidebar.isHidden()
        self.passcode.side_btn.setVisible(side)
        self.record_btn.setVisible(live and not side)
        height = self.bottom.height() if has_buttons and not view_only and self.state != "wait" else 0
        self.navigation_space.changeSize(0, height, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Maximum)
        self.content.invalidate()
        navigate = ready and not view_only and has_buttons
        self.navigation.setEnabled(navigate)
        self.navigation.setVisible(navigate or (locked and has_buttons))
        self.passcode.show_row(locked and not side)
        self.show_sidebar_btn.setVisible(self.sidebar.isHidden())
        self.bottom.setVisible(navigate or (locked and not side) or self.sidebar.isHidden())

    def _show_session(self, message, preview):
        target = self.engine.target
        self.engine.set_receiving(
            not preview and target and self.settings.value("receiveClipboard/" + target, True, type=bool)
        )
        self.update_composition()
        self.picker.preferred = self.engine.transport
        self.started = time.strftime("%H:%M:%S")
        self.connection = message
        if not self.isMinimized():
            self.tick.start(FRAME_POLL_MS)
        self.offset = 0
        self.picker.hide()
        self.wait.hide()
        self.view.show()
        if not self.isMinimized() and not (self.chat and self.chat.has_focus()):
            self.view.setFocus()

    def _end_session(self):
        """Clear the last picture, any unsent input and the media controls."""
        self.passcode.close()
        self.passcode.set_offer("")
        self.media_ui.reset()
        if self.started:
            self.last_session = self.started + " ~ " + time.strftime("%H:%M:%S")
            self.started = None
        self.pc.reset()
        self.view.lost()
        self.view.hide()
        self.message.hide()
        self.hide_editor()
        self.field.clear()
        self.field.setReadOnly(False)
        self.transferring = False
        self.tick.stop()
        self.connection = ""

    def _show_picker(self, state, message):
        self._end_session()
        self.wait.hide()
        self.picker.show()
        self.picker.present(state, message)

    def _show_wait(self, kind, detail=""):
        """Replace the video or picker until sharing resumes or the user picks a device."""
        entering = self.state != "wait"
        self.wait_kind = kind
        if entering:
            self.close_menu()
            if self.chat:
                self.chat.disconnected()
            if self.engine.control is not None:
                self.engine.control.disable()
            self.engine.set_receiving(False)
            self.state = "wait"
            if self.updater is not None:
                self.updater.refresh()
            self.picker.reset_scan()
            self._end_session()
        self.wait.present(kind, self.wait_path, detail)
        if entering:
            self.picker.hide()
            self.wait.show()
            self.update_controls()
            self.update_composition()
            if not (self.chat and self.chat.has_focus()):
                self.wait.setFocus()
        self.update_brand()
        self.sync_connection()

    def _wait_status(self, state, message):
        """Fold the worker's status into the wait view instead of returning to the picker."""
        if state == "loading" and self.wait_kind == "reconnecting":
            self._show_wait("reconnecting", message)
        elif state == "pause":
            self.wait_settled = True
            if message == STOP_UNCONFIRMED:
                self._show_wait("unconfirmed")
            else:
                self._show_wait("manual", "" if message == READY else message)

    def wait_changed(self, generation, mode, detail):
        # A signal from a canceled wait must not reopen it or replace the picker.
        if generation != self.engine.generation or self.closing:
            return
        if mode in ("busy", "reconnecting") and self.engine.enabled:
            if self.wait_path is None:
                self.wait_path = self.engine.transport, self.engine.target, self.engine.view_only
            self.wait_settled = False
            self._show_wait(mode, detail)
        elif mode == "manual" and self.wait_path is not None:
            # The worker is idle or only watches the camera. If the tunnel ends by itself later,
            # nothing else arrives, so engine.enabled here cannot tell whether to expect a status.
            self.wait_settled = True
            self._show_wait("manual", detail)

    def can_pause_for_media(self):
        e = self.engine
        return (
            self.state == "live"
            and e.enabled
            and e.running
            and not e.paused
            and not e.can_wake()
            and not self.isMinimized()
            and not self.closing
        )

    def pause_for_media(self):
        """Pause sharing for the iPhone's camera or microphone. This never starts sharing."""
        if not self.can_pause_for_media():
            return
        e = self.engine
        self.wait_path = e.transport, e.target, e.view_only
        self.wait_settled = False
        # Revoke input first, as with any other way to end the share. The worker keeps the tunnel
        # to notice the camera, unless the stream is already ending.
        if not e.pause_for_media(e.generation):
            e.change(False)
        self._show_wait("stopping")

    def reconnect_wait(self):
        e = self.engine
        if (
            self.wait_path is None
            or self.wait_kind not in ("busy", "manual", "unconfirmed")
            or e.minimized
            or self.closing
        ):
            return
        if self.wait_kind in ("busy", "manual") and e.enabled and e.wait_mode != "off":
            # The tunnel is still open. The worker ignores this if its own retry has just started.
            e.retry_wait(e.generation)
            return
        if not self.require_session_monitor():
            return
        transport, target, view_only = self.wait_path
        self.wait_settled = False
        self._show_wait("reconnecting")
        e.change(True, transport, target, view_only=view_only)

    def leave_wait(self):
        """Forget the pending reconnect and return to the picker once the phone is released."""
        if self.wait_path is None or self.closing:
            return
        # The worker can end the tunnel at any moment. Only a new generation shows that
        # deactivate() had a session to stop and that a pause status will follow.
        before = self.engine.generation
        self.wait_path = None
        self.wait_kind = ""
        self.deactivate()
        idle = self.wait_settled and self.engine.generation == before
        if idle:
            self.status("pause", READY)
        else:
            self.status("off", "화면 공유 종료 중…")

    def refresh(self):
        if self.state != "live" or self.isMinimized():
            return
        # Backlight events can arrive without a frame or a change in video health.
        if self.wake_btn.isEnabled() != self.engine.can_wake():
            self.close_menu()
            self.update_controls()
            self.media_ui.update()
        self.passcode.sync()
        if self.engine.paused:
            return
        if self.engine.running and self.engine.frames:
            try:
                frame = self.engine.frames.pop()
            except IndexError:
                return
            self.view.frame(frame)

    def toggle(self, transport=None):
        if self.closing or self.state == "off" or self.picker.confirming:
            return
        if self.engine.enabled:
            self.deactivate()
            return
        phone = self.picker.selected_phone()
        if self.state != "pause" or self.engine.minimized or not phone:
            return
        mode = transport or self.picker.preferred_mode(phone)
        if mode == "allow":
            if phone.allowed or not phone.usb:
                return
        elif not phone.available or (not phone.ip if mode in ("wifi", "check_wifi") else not phone.usb):
            return
        if not self.require_session_monitor():
            return
        self.status("loading", "iPhone 확인 중…")
        self.engine.change(
            True, mode, phone.digest, view_only=mode in ("wifi", "usb") and self.picker.view_check.isChecked()
        )

    def flush_pc(self):
        return (
            not self.isMinimized()
            and not self.engine.view_only
            and not self.engine.paused
            and (not self.pc_mode or self.pc.flush())
        )

    def set_pc_mode(self, enabled):
        if not self.flush_pc():
            return
        self.pc_mode = enabled
        self.settings.setValue("pcKeyboard", enabled)
        self.update_composition()
        self.view.setFocus()
        self.toast(
            "Windows 한/영 키로 입력합니다." if enabled else "iPhone 하드웨어 키보드 배열을 사용합니다."
        )

    def reset_input(self):
        if self.state == "pause":
            self.picker.scan_phones()
            return
        if not self.engine.running or self.engine.view_only or self.engine.paused or self.isMinimized():
            return
        self.view.release()
        self.toast("터치와 키보드 재연결 중…")
        self.engine.send("reset")

    def home(self):
        if self.flush_pc():
            self.engine.send("home")

    def back(self):
        if self.flush_pc():
            self.view.gesture([(0.001, 0.48, 0.76, 0.48)], 0.29)

    def notifications(self):
        if self.engine.running and not self.view.pressed and self.flush_pc():
            self.engine.send("notifications")

    def control_center(self):
        if self.engine.running and not self.view.pressed and self.flush_pc():
            self.engine.send("control_center")

    def switcher(self):
        if self.engine.running and not self.view.pressed and self.flush_pc():
            self.engine.send("switcher")

    def toggle_maximized(self):
        if self.isFullScreen():
            self.full()
        elif self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def scale_window(self, factor):
        if self.state != "live" or self.isMinimized() or self.isFullScreen() or self.isMaximized():
            return
        fixed = QSize(self.chat.docked_width if self.chat else 0, 0)
        self._resize_centered((self.size() - fixed) * factor + fixed)

    def _resize_centered(self, size):
        area = self.screen().availableGeometry()
        center = self.geometry().center()
        width = min(area.width(), max(self.minimumWidth(), size.width()))
        height = min(area.height(), max(self.minimumHeight(), size.height()))
        self.resize(width, height)
        self.move(
            max(area.left(), min(area.right() + 1 - width, center.x() - width // 2)),
            max(area.top(), min(area.bottom() + 1 - height, center.y() - height // 2)),
        )

    def full(self):
        if self.isFullScreen():
            # Restore the normal placement first. On Windows a direct
            # full-screen -> maximized transition can lose the maximized state.
            self.showNormal()
            if self.was_maximized:
                self.showMaximized()
        else:
            self.was_maximized = self.isMaximized()
            self.showFullScreen()

    def sync_window_buttons(self):
        large = self.isMaximized() or self.isFullScreen()
        self.max_btn.setIcon(icon("restore" if large else "maximize", SUBTLE))
        caption = self.ui("이전 크기로" if large else "최대화")
        self.max_btn.setToolTip(caption)
        self.max_btn.setAccessibleName(caption)
        full = self.bottom_buttons["fullscreen"]
        full.setIcon(icon("exitfull" if self.isFullScreen() else "full"))
        tip = self.ui("전체 화면 종료  ·  F11" if self.isFullScreen() else "전체 화면  ·  F11")
        full.setToolTip(tip)
        full.setAccessibleName(tip.split("  ")[0])

    def rotate(self):
        if not self.engine.running:
            return
        self.view.release()
        self.offset = (self.offset + 90) % 360
        if not self.isMaximized() and not self.isFullScreen():
            available = self.screen().availableGeometry()
            prev = self.geometry()
            # Rotate the video area while keeping the sidebar and navigation in place.
            video = self.view.size()
            size = self.size() - video + video.transposed()
            self.resize(
                min(available.width() - 48, size.width()),
                min(available.height() - 80, size.height()),
            )
            self.move(
                max(
                    available.left() + 12,
                    min(available.right() - self.width() - 12, prev.center().x() - self.width() // 2),
                ),
                max(
                    available.top() + 48,
                    min(available.bottom() - self.height() - 12, prev.center().y() - self.height() // 2),
                ),
            )
        self.view.update()

    def toggle_pin(self):
        ctypes.windll.user32.SetWindowPos(
            ctypes.c_void_p(int(self.winId())), -1 if self.pin.isChecked() else -2, 0, 0, 0, 0, 0x13
        )

    def compose(self):
        if not self.engine.running or self.engine.view_only or self.engine.paused:
            return
        if self.composer.isVisible():
            self.hide_editor()
        elif self.flush_pc():
            self.show_editor()

    def show_editor(self):
        self.composer.show()
        self.update_composition()
        self.field.setFocus()

    def hide_editor(self):
        # Hiding the focused line can move the focus into the chat, so look first.
        elsewhere = self.focusWidget() is self or (self.chat and self.chat.has_focus())
        self.composer.hide()
        self.update_composition()
        if not elsewhere:
            self.view.setFocus()

    def keyPressEvent(self, event):
        if self.focusWidget() is self and self.state == "live" and event.text().isprintable():
            if self.passcode.take(event):
                return
            # The passcode sheet has closed by itself, and the rest of the passcode must go nowhere.
            if event.text():
                self.toast("iPhone 화면을 클릭하면 다시 입력할 수 있습니다.")
            return
        super().keyPressEvent(event)

    def paste(self):
        self.transfer_pc("clipboard")

    def copy_only(self):
        self.transfer_pc("copy")

    def transfer_pc(self, action):
        if not self.engine.running or self.transferring or not self.flush_pc():
            return
        from iphonedesk.device.clipboard import pc_content

        try:
            payload = pc_content(QGuiApplication.clipboard().mimeData())
        except ValueError as e:
            self.toast(str(e))
            return
        if not payload:
            self.toast("PC에서 텍스트나 이미지를 복사해 주세요.")
            return
        self.view.setFocus()
        self.send_clip(action, payload)

    @property
    def chat_active(self):
        return self.chat is not None and self.chat.client.access.mode != "off"

    def update_brand(self):
        control = self.engine.control
        active = self.state == "live" and control is not None and control.enabled
        grant = control.permission if active else None
        in_chat = active and self.chat_active
        was_chat, self.was_chat = self.was_chat, in_chat
        working = self.chat is not None and self.chat.client.busy
        self.ai_dot.setVisible(in_chat or working)
        tip = self.ui("AI 대화")
        if in_chat or working:
            color = ACCENT if not in_chat else "#ffcf87" if grant.control else "#95e4db"
            dot = f"background:{color};border:1px solid #34254b;border-radius:4px;"
            if self.ai_dot.styleSheet() != dot:
                self.ai_dot.setStyleSheet(dot)
        if in_chat:
            full = self.chat.client.access.choice == "full"
            tip += " · " + self.ui(
                "전체 허용" if full else "화면과 조작 허용" if grant.control else "화면만 허용"
            )
        if working:
            tip += " · " + self.ui("작업 중")
        self.ai_btn.setToolTip(tip)
        self.ai_btn.setAccessibleName(tip)
        text = APP_NAME
        style = ""
        if active and not self.command_timer.isActive():
            self.command_timer.start()
        if active and not in_chat:
            pairing = control.pairing
            op, until = control.activity
            prefix = "MCP " if self.width() < 350 else "MCP · "
            text = prefix + self.ui("대기")
            style = "color:#ffcf87;"
            if pairing is not None:
                text = "MCP " + pairing.code
                if self.last_pairing is not pairing:
                    self.toast("⋯ 메뉴에서 확인 번호를 대조하고 권한을 선택하세요.")
                    self.last_pairing = pairing
            elif grant is not None:
                text = prefix + self.ui("조작" if grant.control else "열람")
                style = "color:#d4bcff;" if grant.control else "color:#95e4db;"
                now = time.monotonic()
                if op and now < until:
                    label = {"screen": "화면", "tap": "탭", "swipe": "쓸기", "type": "입력", "button": "버튼"}
                    text = prefix + self.ui(label[op])
                    style = "color:#15101c;background:#ffd697;border-radius:4px;padding:1px 2px;"
        else:
            self.last_pairing = None
            if not active and self.command_timer.isActive():
                self.command_timer.stop()
                if not was_chat and self.state == "live" and not self.closing:
                    self.toast("로컬 명령을 껐습니다.")
        if self.state == "live" and self.engine.view_only:
            text = self.ui("보기 전용")
        if self.brand.styleSheet() != style:
            self.brand.setStyleSheet(style)
        self.brand.setText(text)
        self.brand.setAccessibleName(text)
        media = self.media_ui.state
        self.setWindowTitle(title(active and not in_chat, media.recording))
        if self.preferences is not None:
            self.preferences.sync()

    def set_commands(self, enabled):
        control = self.engine.control
        if self.state != "live" or self.engine.view_only or not control or self.closing:
            return
        if not enabled:
            control.disable()
            self.update_brand()
            return
        if not self.wts:
            self.toast("Windows 잠금을 감지할 수 없습니다. 앱을 다시 여세요.")
            return
        session = self.session_change
        dialog = DeskDialog(
            self,
            "로컬 명령 요청을 받을까요?",
            [
                "1분 안에 도구에서 iphone_status 또는 deskctl status를 실행하세요.",
                "⋯ 메뉴에서 확인 번호가 같을 때만 승인하세요. 승인 전에는 화면과 입력이 차단됩니다.",
            ],
            accept="요청 받기",
        )
        try:
            result = dialog.exec()
        finally:
            dialog.deleteLater()
        if (
            result != QDialog.DialogCode.Accepted
            or self.closing
            or session != self.session_change
            or self.isMinimized()
            or self.state != "live"
            or self.engine.view_only
            or self.engine.control is not control
        ):
            return
        if not control.enable():
            self.toast("로컬 명령을 켤 수 없습니다. 다른 iPhoneDesk 창을 확인하세요.")
        self.update_brand()

    def approve_commands(self, control, pairing, allow_input):
        if self.engine.control is not control or pairing is not control.pairing or not control.enabled:
            return
        access = (
            "공유 중에 이 도구가 화면을 보고 터치와 글 입력을 할 수 있습니다."
            if allow_input
            else "공유 중에 이 도구가 화면을 볼 수 있습니다. 터치와 글 입력은 차단됩니다."
        )
        dialog = DeskDialog(
            self,
            "확인 번호가 일치하나요?",
            [
                "직접 실행한 도구의 경로와 6자리 번호가 모두 맞을 때만 허용하세요.",
                access,
                "AI 도구가 요청한 화면은 대화에 전달됩니다.",
                "Windows를 잠그거나 5분간 도구 입력이 없으면 권한이 해제됩니다.",
            ],
            device=f"{pairing.peer.mode.upper()}  ·  {pairing.code}  ·  PID {pairing.peer.pid}",
            program=pairing.program,
            accept="화면과 조작 허용" if allow_input else "화면만 허용",
        )
        try:
            result = dialog.exec()
        finally:
            dialog.deleteLater()
        if self.engine.control is not control or pairing is not control.pairing:
            return
        if (
            result != QDialog.DialogCode.Accepted
            or self.closing
            or self.isMinimized()
            or self.state != "live"
            or self.engine.view_only
            or not self.wts
        ):
            control.disable()
        else:
            control.approve(pairing, control=allow_input)
        self.update_brand()

    def set_receiving(self, enabled):
        target = self.engine.target
        if not target or self.state != "live" or self.engine.view_only or not self.engine.running:
            return
        self.settings.setValue("receiveClipboard/" + target, bool(enabled))
        self.settings.sync()
        self.engine.set_receiving(enabled)
        if self.settings.status() == QSettings.Status.AccessError:
            self.toast("설정을 저장할 수 없습니다. 폴더 쓰기 권한을 확인하세요.")
            return
        control = self.engine.control
        if enabled and control and control.acting:
            self.toast("AI나 로컬 도구의 조작이 끝나면 자동 복사를 시작합니다.")
            return
        self.toast(
            "공유 중에 이 iPhone에서 새로 복사한 내용을 PC로 가져옵니다."
            if enabled
            else "iPhone에서 PC로 자동 복사를 껐습니다."
        )

    def accepts_copy(self, scope):
        receiver = self.engine.receiver
        return bool(
            scope is not None
            and self.state == "live"
            and not self.closing
            and self.engine.running
            and not self.engine.view_only
            and self.engine.receive_token is not None
            and receiver
            and receiver.scope() == scope
        )

    def receiving_failed(self, scope):
        if self.accepts_copy(scope) and not self.isMinimized():
            self.toast("iPhone 클립보드에 재연결 중…")

    def copy_refused(self, scope, reason, kind):
        if self.accepts_copy(scope):  # A minimized window shows it once it is back.
            self.toast(FORMAT_REFUSED + kind + ")" if kind else COPY_REFUSALS[reason])

    def receive_copy(self, item, attempt=0):
        if not self.accepts_copy(item.scope) or time.monotonic() - item.started > 5:
            return
        receiver = self.engine.receiver
        if receiver is None or receiver.latest != item.started:
            return
        from iphonedesk.device import clipboard as phone_clipboard

        try:
            taken = phone_clipboard.publish(item, int(self.winId()))
        except phone_clipboard.winclip.error:
            if attempt < 3:
                QTimer.singleShot(45, lambda: self.receive_copy(item, attempt + 1))
            else:
                self.toast(COPY_REFUSALS["busy"])
            return
        if not taken:
            self.toast(COPY_REFUSALS["newer"])
        elif self.isMinimized():
            if self.toast_source.startswith(FORMAT_REFUSED) or self.toast_source in COPY_REFUSALS.values():
                self.message.hide()  # It was about an older copy.
        elif self.settings.value("receiveClipboardNotice", False, type=bool):
            self.toast("iPhone에서 복사한 내용을 PC로 가져왔습니다.")
        else:
            self.settings.setValue("receiveClipboardNotice", True)
            self.toast(
                "iPhone에서 복사한 내용을 PC로 가져왔습니다. ⋯ → 설정 → 입력에서 자동 복사를 끌 수 있습니다."
            )

    def send_clip(self, action, payload):
        self.transferring = True
        self.toast("iPhone으로 복사 중…")
        self.engine.send(action, payload)

    def input_result(self, generation, action, ok, message):
        # Old paste acknowledgements must never clear a new session's draft.
        if self.closing or not self.engine.current(generation) or not self.engine.running:
            return
        if action == "typing":
            self.pc.result(ok, message)
        elif action in TRANSFER_ACTIONS:
            if ok and action == "paste":
                self.paste_ok()
            self.transfer_result(ok, message)
        else:
            self.toast(message)

    def transfer_result(self, ok, msg):
        self.transferring = False
        if not ok:
            self.field.setReadOnly(False)
        if self.engine.running:
            self.toast(msg)

    def submit(self):
        if self.isMinimized() or not self.engine.running or self.field.isReadOnly() or self.transferring:
            return
        text = self.field.text()
        if text:
            self.field.setReadOnly(True)
            self.send_clip("paste", text)

    def paste_ok(self):
        if self.field.isReadOnly():
            self.field.clear()
            self.field.setReadOnly(False)
            self.hide_editor()

    def toast(self, txt):
        self.toast_source = txt
        self.message.setText(self.ui(txt))
        self.position_toast()
        self.message.raise_()
        self.message.show()
        if self.isMinimized():
            self.toast_timer.stop()  # Nobody can read it yet. The time starts when the window is back.
        else:
            self.toast_timer.start(3200)

    def position_toast(self):
        badge = self.media_ui.badge
        area = {"live": self.view, "wait": self.wait}.get(self.state, self.picker)
        self.message.setFixedWidth(min(420, area.width() - 26))
        self.message.adjustSize()
        y = area.y() + (14 if badge.isHidden() else badge.geometry().bottom() + 10)
        if self.editor_top and not self.composer.isHidden():
            y = max(y, self.input_bar.geometry().bottom() + 10)
        self.message.move(area.x() + (area.width() - self.message.width()) // 2, y)

    def make_menu(self):
        menu = QMenu(self)
        ui = self.ui
        live = self.engine.running and self.state == "live"
        wake = live and not self.engine.view_only and self.engine.can_wake()
        interactive = live and not self.engine.view_only and not self.engine.paused and not wake
        if live:
            if wake:
                gen = self.engine.generation
                menu.addAction(
                    ui("iPhone 화면 깨우기") + "\tCtrl+Shift+H",
                    lambda: self.media_ui.side_button(gen, "wake"),
                )
            if self.passcode.state() == "ready":
                menu.addAction(ui(UNLOCK), self.passcode.start)
            if not menu.isEmpty():
                menu.addSeparator()
            if interactive:
                self._add_access_actions(menu)
            self.media_ui.add_capture(menu)
            menu.addSeparator()
            if interactive:
                self._add_input_menu(menu)
            menu.addAction(ui("화면 회전\tCtrl+R"), self.rotate)
            if self.engine.view_only:
                menu.addAction(ui("전체 화면\tF11"), self.full)
        elif self.state == "pause":
            self.picker.add_wifi_menu(menu)
        if not menu.isEmpty():
            menu.addSeparator()
        menu.addAction(ui("설정") + "\tCtrl+,", self.show_preferences)
        if live or self.tray is not None:
            menu.addSeparator()
        if live:
            menu.addAction(ui("카메라·마이크 사용") + "\tCtrl+Shift+C", self.pause_for_media).setEnabled(
                self.can_pause_for_media()
            )
            menu.addAction(ui("화면 공유 종료"), self.deactivate)
        if self.tray is not None:
            menu.addAction(ui("종료"), self.quit_app)
        return menu

    def _add_input_menu(self, menu):
        ui = self.ui
        controls = menu.addMenu(ui("입력 및 제어"))
        controls.addAction(ui("문장 작성") + "\tCtrl+K", self.compose)
        controls.addAction(ui("PC에서 붙여넣기\tCtrl+V"), self.paste).setEnabled(not self.transferring)
        controls.addAction(ui("iPhone에 복사만 하기\tCtrl+Shift+V"), self.copy_only).setEnabled(
            not self.transferring
        )
        controls.addSeparator()
        controls.addAction(ui("iPhone 화면 키보드 복원"), lambda: self.engine.send("keyboard"))
        controls.addAction(ui("입력 다시 연결\tF5"), self.reset_input)
        controls.addSeparator()
        self.media_ui.add_buttons(controls)

    def _add_access_actions(self, menu):
        ui = self.ui
        control = self.engine.control
        if self.chat_active:
            menu.addAction(ui("AI 대화에서 iPhone 접근 끄기"), lambda: self.chat.authorize("off"))
        elif control and control.enabled:
            if (pairing := control.pairing) is not None:
                menu.addAction(ui("확인 번호") + "  " + pairing.code).setEnabled(False)
                menu.addAction(ui("화면만 허용"), lambda: self.approve_commands(control, pairing, False))
                menu.addAction(ui("화면과 조작 허용"), lambda: self.approve_commands(control, pairing, True))
            menu.addAction(ui("로컬 명령 끄기 · MCP"), lambda: self.set_commands(False))
        else:
            return
        menu.addSeparator()

    def show_preferences(self):
        if self.closing or self.isMinimized():
            return
        if self.preferences is None:
            self.preferences = Preferences(self)
        self.preferences.present()

    def show_release_notes(self):
        if self.closing or self.isMinimized():
            return
        if self.release_notes is None:
            self.release_notes = ReleaseNotes(self)
        self.release_notes.present()

    def maybe_show_release_notes(self):
        if not self.closing and not self.isMinimized() and should_show_after_update(self.settings):
            self.show_release_notes()

    def settings_actions(self):
        """Build a fresh set of commands for the current share and device."""
        ui = self.ui
        settings = QMenu(self)
        live = self.engine.running and self.state == "live"
        interactive = live and not self.engine.view_only and not self.engine.paused
        if interactive:
            check(settings, ui("PC 키보드로 입력"), self.pc_mode, self.set_pc_mode)
            receiving = self.engine.receive_token is not None
            control = self.engine.control
            suspended = receiving and control and control.acting
            label = "iPhone → PC 자동 복사 (일시 중지)" if suspended else "iPhone → PC 자동 복사"
            check(settings, ui(label), receiving, self.set_receiving).setEnabled(bool(self.engine.target))
            check(settings, ui("홈 바 클릭과 더블클릭"), self.media_ui.home_bar, self.media_ui.set_home_bar)
        if live and not self.engine.view_only and self.passcode.target:
            # Also while the iPhone sleeps, so that the permission can always be withdrawn.
            check(settings, ui(UNLOCK), self.passcode.allowed, self.passcode.set_allowed)
        if interactive and (not control or not control.enabled or self.chat_active):
            commands = settings.addAction(ui("로컬 명령 허용 · MCP"), lambda: self.set_commands(True))
            commands.setEnabled(control is not None and not self.chat_active)
        settings.input_actions = settings.actions()
        self.media_ui.add_capture_settings(settings, live)
        connection = settings.addMenu(ui("연결 설정"))
        self.media_ui.add_connection_settings(connection)
        diagnostics.add_actions(self, connection)
        settings.addSeparator()
        settings.running = self._add_running_menu(settings)
        settings.web = check(settings, ui("웹 검색"), self.web_search, self.set_web_search)
        self._add_language_menu(settings)
        if self.updater is not None:
            self.updater.add_menu(settings)
            if not self.updater.portable:
                startup.add_action(settings, self)
        settings.addAction(ui("릴리즈 노트"), self.show_release_notes)
        settings.addAction(ui("사용법과 단축키\tF1"), self.guide)
        return settings

    def _add_running_menu(self, menu):
        """How a message sent during an AI task is handled. The chat has the same choice."""
        from iphonedesk.ui.chat import RUNNING

        ui = self.ui
        choices = menu.addMenu(ui("작업 중 보내는 방식"))
        current = self.settings.value("chatRunning")
        for mode, source in RUNNING.items():
            entry = choices.addAction(ui(source))
            entry.setCheckable(True)
            entry.setChecked(mode == (current if current in RUNNING else "steer"))
            entry.triggered.connect(lambda checked, m=mode: self.set_running(m))
        return choices.menuAction()

    def set_running(self, mode):
        self.settings.setValue("chatRunning", mode)
        if self.chat:
            self.chat.sync_running()

    @property
    def web_search(self):
        """Whether the AI chat may search the web. Off until the user turns it on."""
        return self.settings.value("chatWeb") == "on"

    def set_web_search(self, on):
        self.settings.setValue("chatWeb", "on" if on else "off")
        if self.chat:
            self.chat.sync_web()

    def _add_language_menu(self, menu):
        ui = self.ui
        languages = menu.addMenu(ui("언어 / Language"))
        choices = QActionGroup(languages)
        for code, label in (("auto", ui("Windows 기본값")), ("en", "English"), ("ko", "한국어")):
            entry = languages.addAction(label)
            entry.setCheckable(True)
            entry.setData(code)
            choices.addAction(entry)
            entry.setChecked(code == ui.choice)
        choices.triggered.connect(lambda entry: self.set_language(entry.data()))

    def close_menu(self):
        if self.open_menu is not None:
            self.open_menu.close()

    def menu(self):
        if self.open_menu is not None or self.closing:
            return
        m = self.open_menu = self.make_menu()
        anchor = self.more.mapToGlobal(self.more.rect().bottomRight())
        anchor.setX(anchor.x() - m.sizeHint().width() + 1)
        try:
            m.exec(anchor)
        finally:
            self.open_menu = None
            m.deleteLater()

    def guide(self):
        dialog = DeskDialog(
            self,
            "사용법과 단축키",
            [
                "창을 닫으면 화면 공유가 끝납니다. 최소화하면 유지됩니다.",
                "창을 닫은 뒤에는 시스템 트레이의 iPhoneDesk 아이콘을 우클릭해 열거나 종료할 수 있습니다."
                if self.tray is not None
                else "오른쪽 사이드바에서 화면 공유를 종료할 수 있습니다.",
                "앱 비밀번호 입력과 결제는 되도록 iPhone에서 직접 하세요.",
                f"{APP_NAME}  {VERSION}",
            ],
            details=[
                "USB와 Wi-Fi 모두 개발자 모드가 필요합니다. 이 PC가 Mac으로 보일 수 있습니다.",
                "화면만 보려면 연결 전에 보기 전용을 켜세요. 조작하려면 끄고 다시 연결하세요.",
                "iOS 27.2 이상에서는 iPhone에서 카메라를 열면 공유가 잠시 멈추고 끝나면 돌아옵니다. 마이크를 쓰려면 ⋯ → 카메라·마이크 사용을 선택하세요.",
                "잠금 화면에서도 왼쪽 버튼으로 클릭하거나 드래그할 수 있습니다. 휠로 알림을 보고 Shift+휠로 위젯을 봅니다. 암호로 잠금 해제를 누르면 PC에서 암호를 입력할 수 있습니다.",
                "iPhone 입력란을 클릭하고 PC로 입력하세요. 잠시 멈추면 iPhone 클립보드를 통해 붙여넣습니다.",
                "로컬 명령은 ⋯ 메뉴에서 확인 번호를 대조한 뒤 허용하세요. 5분간 입력이 없으면 꺼집니다.",
            ],
            shortcuts=[
                ("기기 새로고침 · 입력 다시 연결", "F5"),
                ("메뉴 열기", "F6"),
                ("설정", "Ctrl + ,"),
                ("창 작게 · 크게", "F7  /  F8"),
                ("홈 · 앱 전환기", "Ctrl + H  /  Ctrl + ↑"),
                ("iPhone 화면 깨우기", "Ctrl + Shift + H"),
                ("카메라·마이크 사용", "Ctrl + Shift + C"),
                ("알림 센터", "Ctrl + ↓"),
                ("뒤로 가기", "우클릭  /  Alt + ←"),
                ("확대 · 축소", "Ctrl + 휠"),
                ("화면 회전 · 전체 화면", "Ctrl + R  /  F11"),
                ("문장 작성", "Ctrl + K"),
                ("붙여넣기 · 복사만 하기", "Ctrl + V  /  Ctrl + Shift + V"),
            ],
        )
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def install_tray(self):
        if self.tray is not None or not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip(APP_NAME)
        menu = QMenu(self)
        self.tray_open = menu.addAction(self.ui("열기"), self.restore_window)
        menu.setDefaultAction(self.tray_open)
        menu.addSeparator()
        self.tray_quit = menu.addAction(self.ui("종료"), self.quit_app)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self.tray_activated)
        self.tray.show()
        self.close_btn.setProperty("sourceTip", "트레이로 보내기  ·  공유 종료")
        self.update_labels()

    def tray_activated(self, reason):
        activation = QSystemTrayIcon.ActivationReason
        if reason in (activation.Trigger, activation.DoubleClick):
            self.restore_window()

    def restore_window(self):
        if self.closing:
            return
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        if not self.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen):
            self.raise_()
            self.activateWindow()

    def showEvent(self, event):
        super().showEvent(event)
        self.resume_picker()
        if QApplication.platformName() != "windows" or self.isFullScreen():
            return
        # Qt's frameless windows use WS_POPUP. Keep the custom caption but
        # restore the native size loop and eligibility for PowerToys FancyZones.
        user32 = ctypes.windll.user32
        hwnd = ctypes.c_void_p(int(self.winId()))
        GWL_STYLE, WS_THICKFRAME = -16, 0x00040000
        style = user32.GetWindowLongW(hwnd, GWL_STYLE)
        if not style & WS_THICKFRAME:
            user32.SetWindowLongW(hwnd, GWL_STYLE, style | WS_THICKFRAME)
            # Refresh the frame without activating, moving, resizing or reordering it.
            SWP_FRAMECHANGED, SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE = 32, 1, 2, 4, 16
            flags = SWP_FRAMECHANGED | SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE
            user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, flags)

    def monitor_session(self):
        # Register only for this Windows user's session while this window exists.
        if self.wts or self.closing:
            return
        try:
            self.wts = bool(
                ctypes.windll.wtsapi32.WTSRegisterSessionNotification(ctypes.c_void_p(int(self.winId())), 0)
            )
        except OSError:
            self.wts = False

    def require_session_monitor(self):
        # The session service may not have been ready at sign-in. Retry on a user action only.
        if self.closing:
            return False
        if not self.wts:
            self.monitor_session()
        if not self.wts:
            self.toast("Windows 잠금을 감지할 수 없습니다. 앱을 다시 여세요.")
        return self.wts

    def revoke_session(self):
        self.session_change += 1
        self.passcode.close()
        self.deactivate(defer_ui=True)
        if self.chat:
            self.chat.suspend()

    def nativeEvent(self, etype, msg):
        event = wintypes.MSG.from_address(int(msg))
        if taskbar.RESTORE_MESSAGE and event.message == taskbar.RESTORE_MESSAGE:
            self.restore_window()
            return True, 1
        if event.message == 0x84 and not self.isMaximized() and not self.isFullScreen():  # WM_NCHITTEST
            hwnd = ctypes.c_void_p(int(event.hWnd))
            bounds = wintypes.RECT()
            if ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(bounds)):
                x = ctypes.c_short(event.lParam & 0xFFFF).value - bounds.left
                y = ctypes.c_short((event.lParam >> 16) & 0xFFFF).value - bounds.top
                hit = border_hit(
                    x,
                    y,
                    bounds.right - bounds.left,
                    bounds.bottom - bounds.top,
                    round(8 * self.devicePixelRatioF()),
                )
                if hit:
                    return True, hit
        if event.message == 0x02E0 and hasattr(self, "shell_identity"):  # WM_DPICHANGED
            QTimer.singleShot(0, self.shell_identity.refresh)
        # USB device change
        if event.message == 0x219 and event.wParam == 7:
            self.picker.device_changed()
        if (event.message == 0x02B1 and event.wParam in (2, 4, 6, 7)) or (
            event.message == 0x218 and event.wParam in (4, 6, 18)
        ):
            # Also revoke on resume if there was no opportunity to handle suspend.
            self.revoke_session()
        return super().nativeEvent(etype, msg)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "max_btn"):
            self.sync_window_buttons()
            if self.isMinimized():
                self.stay_shared()
            elif event.oldState() & Qt.WindowState.WindowMinimized:
                self.resume_picker()
                if self.state == "live":
                    self.tick.start(FRAME_POLL_MS)
                    self.refresh()  # An approval can open at once. It must show the current picture.
                if not self.message.isHidden():
                    self.toast_timer.start(3200)
            if self.chat:
                QTimer.singleShot(0, self.chat, self.chat.fit_window)
                QTimer.singleShot(0, self.chat, self.chat.follow_window)

    def stay_shared(self):
        """Minimizing keeps the share, recording and AI task. Only closing the window ends them."""
        self.passcode.close()
        self.pc.reset()  # Half-typed text must not reach whatever the iPhone shows later.
        self.close_menu()
        if self.preferences is not None:
            self.preferences.close()
        if self.release_notes is not None:
            self.release_notes.close()
        if not self.engine.enabled:  # Nothing is shared. Don't look for iPhones until the window is back.
            self.engine.set_minimized(True)
            self.picker.stop_timers()

    def stop_for_background(self):
        if self.closing:
            return
        self.session_change += 1
        self.passcode.close()
        generation = self.engine.generation
        self.engine.set_minimized(True)
        self._save_placement()
        if self.chat:
            if self.chat.isWindow():
                self.chat.dismiss(stop=True)
            else:
                self.chat.suspend()
        self.close_menu()
        if self.preferences is not None:
            self.preferences.close()
        if self.release_notes is not None:
            self.release_notes.close()
        if self.engine.generation != generation:
            self.wait_settled = False
        self.show_stopping(self.engine.generation)
        if hasattr(self, "activity"):
            self.activity.interrupt()
        self.picker.stop_timers()
        self.message.hide()

    def resume_picker(self):
        if self.closing or self.isMinimized() or not self.engine.minimized:
            return
        self.engine.set_minimized(False)
        if self.state == "pause":
            self.picker.scan_phones()

    def deactivate(self, *, defer_ui=False):
        if self.closing or not self.engine.enabled:
            return
        # Revoke input before returning to Windows, even inside a modal dialog.
        self.engine.change(False)
        self.wait_settled = False
        generation = self.engine.generation
        if defer_ui:
            QTimer.singleShot(0, lambda: self.show_stopping(generation))
        else:
            self.show_stopping(generation)

    def show_stopping(self, generation):
        if generation != self.engine.generation:
            return
        if self.wait_kind in ("busy", "reconnecting", "stopping"):
            # Keep the route for a later click. Coming back must never reconnect by itself.
            # A manual or unconfirmed wait already shows the right state.
            self.wait_settled = False
            self._show_wait("manual")
        elif self.state in ("live", "loading"):
            self.status("off", "화면 공유 종료 중…")

    def closeEvent(self, event):
        if QApplication.instance().isSavingSession():
            self.quit_app()
            event.accept()
            return
        if self.closing and not self.engine.thread.is_alive():
            event.accept()
            return
        event.ignore()
        if self.tray is not None and self.tray.isVisible() and QSystemTrayIcon.isSystemTrayAvailable():
            self.stop_for_background()
            self.hide()
            return
        self.quit_app()

    def quit_app(self):
        if self.closing:
            return
        # Revoke the session before any potentially slow preference or media writes.
        self.closing = True
        self.engine.closing = True
        self.passcode.close()
        self.engine.change(False)
        if self.preferences is not None:
            self.preferences.close()
        if self.release_notes is not None:
            self.release_notes.close()
        if self.chat:
            self.chat.shutdown()
        if self.tray is not None:
            self.tray.hide()
        self._save_placement()
        self.activity.close()
        self.picker.stop_timers()
        if self.wts:
            self.wts = False
            with suppress(OSError):
                ctypes.windll.wtsapi32.WTSUnRegisterSessionNotification(ctypes.c_void_p(int(self.winId())))
        self.view.lost()
        self.hide()
        QTimer.singleShot(12000, self.quit_when_saved)

    def quit_when_saved(self):
        if self.engine.media is not None or self.engine.saves.pending():
            if self.save_notice is None:
                self.save_notice = SaveNotice(self)
                self.save_notice.show()
            QTimer.singleShot(500, self.quit_when_saved)
        else:
            self.done()

    def done(self):
        if self.closing:
            if self.save_notice is not None:
                self.save_notice.hide()
            QApplication.instance().quit()
        else:
            self.wait_path = None
            self.wait_kind = ""
            self.status("pause", "연결 도구가 종료되었습니다. 창을 다시 열어 주세요.")
            self.picker.setEnabled(False)
