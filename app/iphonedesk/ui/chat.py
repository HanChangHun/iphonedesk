"""A detachable conversation beside the mirrored iPhone."""

import sqlite3
import time
from functools import wraps
from math import ceil

from PySide6.QtCore import QEvent, QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QContextMenuEvent, QGuiApplication, QKeySequence, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QStyledItemDelegate,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from iphonedesk.chat import Chat
from iphonedesk.chat_history import History
from iphonedesk.chat_options import PROVIDERS, Options
from iphonedesk.claude import ClaudeChat
from iphonedesk.commands.chat import LEVELS
from iphonedesk.ui.chat_memory import MemoryDialog
from iphonedesk.ui.chat_review import InputReview
from iphonedesk.ui.chat_settings import ChatSettings, Dropdown
from iphonedesk.ui.style import ACCENT, SUBTLE, icon
from iphonedesk.ui.widgets import DeskDialog, button, row

WIDTH = 364
MIN_DOCK_WIDTH = 254
PHONE_ACTIVITY = {
    "iphone_status": "iPhone 연결 확인 중…",
    "iphone_screen": "화면 확인 중…",
    "iphone_tap": "화면 탭 중…",
    "iphone_swipe": "화면 쓸기 중…",
    "iphone_type": "텍스트 입력 중…",
    "iphone_button": "버튼 입력 중…",
}
STATUS = {
    "paused": "작업을 일시 정지했습니다.",
    "stopped": "작업을 중단했습니다.",
    "unconfirmed": "입력을 허용하지 않아 AI 작업을 중단했습니다.",
    "review_timeout": "입력 확인 시간이 지나 AI 작업을 중단했습니다.",
    "review_changed": "화면이나 접근 권한이 바뀌어 AI 작업을 중단했습니다.",
    "missing": "이 PC에 {cli}를 설치하고 로그인해 주세요.",
    "no_cli": "이 PC에 Codex CLI 또는 Claude Code를 설치한 후 다시 찾아 주세요.",
    "fast_ready": "Fast를 사용할 수 있습니다. 켜기 전까지는 일반 속도를 사용합니다.",
    "fast_unavailable": "현재 모델이나 계정에서는 Fast를 사용할 수 없습니다.",
    "login": "터미널에서 {login}을 실행해 주세요.",
    "unsupported": "{cli}를 업데이트한 후 다시 시도해 주세요.",
    "failed": "{provider} 연결과 로그인 상태를 확인해 주세요.",
    "timeout": "{provider} 응답이 없어 작업을 중단했습니다.",
    "options": "모델이나 설정을 사용할 수 없습니다. 모델 목록을 새로 고치고 다시 선택해 주세요.",
    "storage": "대화를 저장할 수 없습니다. 저장 공간을 확인해 주세요.",
    "busy": "다른 도구가 iPhone을 사용 중입니다.",
    "offline": "iPhone을 조작할 수 있는 모드로 연결해 주세요.",
    "long": "메시지는 8,000자까지 보낼 수 있습니다.",
}
ACCESS = {
    "off": "iPhone 접근 꺼짐",
    "screen": "화면만 허용",
    "control": "화면과 조작 허용",
    "full": "전체 허용",
}
REVIEWS = {"control": "입력 전 확인", "full": "묻지 않음"}

STYLE = """
QWidget#chat {background:#17141f;border-left:1px solid #393045;}
QWidget#chatBar {background:#1e192a;border-bottom:1px solid #393045;}
QPushButton#chatTitle {font-size:15px;font-weight:650;color:#f5f1ff;padding:0 22px 0 5px;}
QPushButton#option, QPushButton#fast {padding:0 8px;font-size:12px;color:#c9bddc;border-radius:8px;}
QPushButton#option {text-align:left;padding-right:22px;}
QPushButton#fast[active="true"] {color:#f1deff;background:#4a3068;border:1px solid #8d61bd;}
QPushButton#option:disabled, QPushButton#fast:disabled {color:#a397b5;}
QLabel#chatHero {font-size:19px;font-weight:650;color:#faf6ff;}
QLabel#chatNote {font-size:12px;color:#b5abc9;}
QLabel#chatStatus {font-size:12px;color:#d5b8ff;}
QWidget#chatBox {background:#282234;border:1px solid #554669;border-radius:15px;}
QPlainTextEdit {font:14px 'Segoe UI','Malgun Gothic';color:#faf7ff;
    background:transparent;selection-background-color:#764bb7;border:0;padding:0;}
QPushButton#suggestion {background:#231e2f;color:#e6dcf9;border:1px solid #3e3351;
    padding:8px 13px;text-align:left;border-radius:11px;}
QPushButton#suggestion:hover, QPushButton#access:hover {background:#392a51;border-color:#8865bd;}
QPushButton#access {color:#d9c9ed;text-align:left;padding:0 22px 0 8px;background:#352d44;border-radius:9px;}
QPushButton#access[granted="true"] {color:#ecdbff;background:#533883;}
QPushButton#send {background:#8142dd;border-radius:12px;}
QPushButton#send:hover {background:#965af2;}
QPushButton#send:disabled {background:#4a405b;}
QPushButton#stop {background:#613248;border-radius:11px;}
QPushButton#stop:hover {background:#893854;}
QScrollArea, QWidget#transcript {background:transparent;border:none;}
QTextEdit {font:14px 'Segoe UI','Malgun Gothic';color:#f4f0fa;padding:9px 12px;
    border:none;border-radius:13px;selection-background-color:#8761c5;}
QTextEdit#user {background:#533884;}
QTextEdit#assistant {background:#262131;}
QListWidget::item {color:#eee8fa;padding:9px 7px;border-radius:8px;}
QListWidget::item:selected {background:#473164;}
QListWidget::item:hover:!selected {background:#30273e;}
QWidget#quickActions QPushButton:hover {background:#594474;}
QScrollBar:vertical {background:transparent;width:6px;margin:0;}
QScrollBar::handle:vertical {background:#524463;border-radius:3px;min-height:24px;}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {height:0;}
"""


def stored(fn):
    @wraps(fn)
    def guarded(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except (OSError, sqlite3.Error, ValueError, KeyError):
            self.client.stop()
            self.set_status("storage")
            self.pages.setEnabled(False)

    return guarded


class Composer(QPlainTextEdit):
    submitted = Signal()

    def keyPressEvent(self, event):
        if (
            event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            if not event.isAutoRepeat():
                QGuiApplication.inputMethod().commit()
                self.submitted.emit()
            event.accept()
        else:
            super().keyPressEvent(event)


class Bubble(QTextEdit):
    """Selectable plain text. Size to the wrapped document, including unbroken links."""

    def __init__(self, parent, role, text, panel):
        super().__init__(parent)
        self.panel = panel
        self.setObjectName(role)
        self.setReadOnly(True)
        self.installEventFilter(panel)
        self.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByKeyboard | Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(0)
        self.document().documentLayout().documentSizeChanged.connect(
            lambda size: self.setFixedHeight(ceil(size.height()) + 20)
        )
        self.ensurePolished()
        self.display(text)

    def sizeHint(self):
        # Prefer the full bubble width, but let the transcript wrap it on a narrow desktop.
        return QSize(self.maximumWidth(), self.height())

    def display(self, text):
        selection = self.textCursor()
        anchor, position = selection.anchor(), selection.position()
        fm = self.fontMetrics()
        width = min(WIDTH - 96, max(fm.horizontalAdvance(line) for line in text.split("\n")) + 4)
        self.setMaximumWidth(width + 24)
        self.setPlainText(text)
        if anchor != position:
            cursor = self.textCursor()
            end = self.document().characterCount() - 1
            cursor.setPosition(min(anchor, end))
            cursor.setPosition(min(position, end), QTextCursor.MoveMode.KeepAnchor)
            self.setTextCursor(cursor)

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.StandardKey.Copy):
            self.copy_selection()
            event.accept()
        else:
            super().keyPressEvent(event)

    def copy_selection(self):
        cursor = self.textCursor()
        if cursor.hasSelection():
            QGuiApplication.clipboard().setText(cursor.selection().toPlainText())

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        if self.textCursor().hasSelection():
            menu.addAction(self.panel.ui("선택한 내용 복사"), self.copy_selection)
        menu.addAction(
            self.panel.ui("메시지 전체 복사"), lambda: QGuiApplication.clipboard().setText(self.toPlainText())
        )
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(event.globalPos())


def label(name, *, wrap=False):
    item = QLabel()
    item.setObjectName(name)
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setWordWrap(wrap)
    item.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return item


def action(callback, name=""):
    b = Dropdown() if name in ("chatTitle", "access") else QPushButton()
    b.setObjectName(name)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setMinimumHeight(30)
    b.clicked.connect(callback)
    return b


def column(widget, margin=0, spacing=0):
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(margin, margin, margin, margin)
    layout.setSpacing(spacing)
    return layout


class SessionDelegate(QStyledItemDelegate):
    """Leave room for the two quick actions only on the row showing them."""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        view = self.parent()
        if option.rect.isValid() and view.hot is view.item(index.row()):
            space = option.rect.width() - view.tools.width() - 28
            if not option.icon.isNull():
                space -= option.decorationSize.width() + 6
            option.text = option.fontMetrics.elidedText(option.text, Qt.TextElideMode.ElideRight, space)


class SessionList(QListWidget):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.hot = None
        self.pointer = None
        self.single_press = False
        self.setMouseTracking(True)
        self.setIconSize(QSize(16, 16))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setItemDelegate(SessionDelegate(self))
        self.open_timer = QTimer(self)
        self.open_timer.setSingleShot(True)
        self.open_timer.timeout.connect(panel.open_selected)
        self.itemClicked.connect(self._clicked)
        self.currentItemChanged.connect(self._selection_changed)
        self.verticalScrollBar().valueChanged.connect(self._scrolled)

        # Share one pair of buttons across all rows, including large search results.
        self.tools = QWidget(self.viewport())
        self.tools.setObjectName("quickActions")
        self.tools.hide()
        layout = row(self.tools, gap=2)
        self.pin = button("pin", "", lambda: self._quick(panel.pin_selected))
        self.archive = button("archive", "", lambda: self._quick(panel.archive_selected))
        for b in (self.pin, self.archive):
            b.pressed.connect(self.open_timer.stop)
            b.setFixedSize(28, 28)
            b.setIconSize(QSize(17, 17))
            layout.addWidget(b)
        self.tools.setFixedSize(layout.sizeHint())

    def _quick(self, callback):
        if self.hot:
            self.open_timer.stop()
            self.setCurrentItem(self.hot)
            callback()

    def _selection_changed(self, item):
        self.open_timer.stop()
        if self.hasFocus() and self.pointer is None:
            self.show_tools(item)

    def _scrolled(self):
        self.open_timer.stop()
        if self.pointer is not None:
            self.show_tools(self.itemAt(self.pointer))
        else:
            self.show_tools(self.currentItem() if self.hasFocus() else None)

    def _clicked(self, item):
        # A double click renames the row without switching the active chat.
        if self.single_press and not item.data(Qt.ItemDataRole.UserRole).archived:
            self.open_timer.start(QApplication.doubleClickInterval())

    def hide_tools(self):
        self.pointer = None
        self.show_tools(None)

    def show_tools(self, item):
        self.hot = item
        self.viewport().update()
        if not item:
            self.tools.hide()
            return
        session = item.data(Qt.ItemDataRole.UserRole)
        self.pin.setIcon(icon("pin", ACCENT if session.pinned else SUBTLE))
        self.archive.setIcon(icon("unarchive" if session.archived else "archive", SUBTLE))
        for b, name in (
            (self.pin, "고정 해제" if session.pinned else "고정"),
            (self.archive, "복원" if session.archived else "보관"),
        ):
            b.setToolTip(self.panel.ui(name))
            b.setAccessibleName(b.toolTip())
        rect = self.visualItemRect(item)
        self.tools.move(
            self.viewport().width() - self.tools.width() - 5, rect.center().y() - self.tools.height() // 2
        )
        self.tools.setVisible(self.viewport().rect().contains(self.tools.geometry()))

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.show_tools(self.currentItem())

    def focusOutEvent(self, event):
        self.open_timer.stop()
        super().focusOutEvent(event)
        self.hide_tools()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.hide_tools()

    def hideEvent(self, event):
        self.open_timer.stop()
        self.panel.session_menu.close()
        self.hide_tools()
        super().hideEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.show_tools(self.hot)

    def mousePressEvent(self, event):
        self.open_timer.stop()
        self.single_press = event.button() == Qt.MouseButton.LeftButton
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        self.pointer = event.position().toPoint()
        item = self.itemAt(self.pointer)
        if item is not self.hot:
            self.show_tools(item)

    def mouseDoubleClickEvent(self, event):
        self.open_timer.stop()
        # Qt may still emit itemClicked on release after a canceled rename.
        self.single_press = False
        if event.button() == Qt.MouseButton.LeftButton and (item := self.itemAt(event.position().toPoint())):
            self.setCurrentItem(item)
            self.panel.rename_selected()
        else:
            super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event):
        if event.reason() == QContextMenuEvent.Reason.Keyboard:
            self.show_menu()
        elif item := self.itemAt(event.pos()):
            self.setCurrentItem(item)
            self.show_menu(event.globalPos())

    def show_menu(self, point=None):
        self.open_timer.stop()
        if item := self.currentItem():
            if point is None:
                visible = self.visualItemRect(item).intersected(self.viewport().rect())
                point = self.viewport().mapToGlobal(visible.center())
            self.panel.session_menu.popup(point)

    def keyPressEvent(self, event):
        self.open_timer.stop()
        self.pointer = None
        key = event.key()
        if key == Qt.Key.Key_Menu or (
            key == Qt.Key.Key_F10 and event.modifiers() == Qt.KeyboardModifier.ShiftModifier
        ):
            self.show_menu()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.panel.open_selected()
        elif key == Qt.Key.Key_F2 and not event.isAutoRepeat():
            self.panel.rename_selected()
        elif key == Qt.Key.Key_Delete and not event.isAutoRepeat():
            self.panel.delete_selected()
        else:
            super().keyPressEvent(event)
            self.show_tools(self.currentItem())


class ChatPanel(QWidget):
    def __init__(self, win, directory):
        super().__init__(win)
        self.hide()
        self.win, self.directory = win, directory
        self.setObjectName("chat")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet(STYLE)
        self.input_review = None
        self.memory_dialog = None
        self.client = self._client(Options())
        self.db = None
        self.key = None
        self.title = ""
        self.drafts = {}
        self.follow = True
        self.records = []
        self.status = ""
        self.reply = None
        self.pending = ""
        self.granted = False
        self.phone_minimum = win.minimumWidth()
        self.compact = False
        self.docked = False
        self.dock_geometry = None
        self.floating = False
        self.poll = QTimer(self)
        self.poll.setInterval(250)
        self.poll.timeout.connect(self.sync_access)
        self._build()
        self.update_labels()

    @property
    def ui(self):
        return self.win.ui

    def _client(self, options):
        cls = {"codex": Chat, "claude": ClaudeChat}[options.provider]
        client = cls(self.win.engine, self, options=options)
        client.access.review = self._review_input
        client.progress.connect(self.set_status)
        client.accepted.connect(self.accepted)
        client.answer.connect(self.stream)
        client.finished.connect(self.complete)
        return client

    def _build(self):
        body = column(self)
        header = QWidget()
        header.setObjectName("chatBar")
        bar = self.header = row(header, (15, 8, 9, 8), 2)
        self.logo = QLabel()
        self.logo.setPixmap(icon("sparkles", ACCENT).pixmap(23, 23))
        bar.addWidget(self.logo)
        self.provider_btn = action(lambda: self.settings.popup("provider"), "chatTitle")
        bar.addWidget(self.provider_btn)
        bar.addStretch()
        self.memory_btn = button("memory", "메모리 및 맞춤 설정", self.open_memory, color=SUBTLE)
        self.memory_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.history_btn = button("history", "대화 목록", self.toggle_list, color=SUBTLE)
        self.new_btn = button("plus", "새 대화", self.new_chat, color=SUBTLE)
        self.float_btn = button("detach", "", self.toggle_float, color=SUBTLE)
        self.close_btn = button("close", "대화창 닫기", self.dismiss, color=SUBTLE)
        self.header_buttons = (
            self.memory_btn,
            self.history_btn,
            self.new_btn,
            self.float_btn,
            self.close_btn,
        )
        for b in self.header_buttons:
            b.setFixedWidth(30)
            bar.addWidget(b)
        body.addWidget(header)
        self.pages = QStackedWidget()
        self.conversation, self.library = QWidget(), QWidget()
        self.pages.addWidget(self.conversation)
        self.pages.addWidget(self.library)
        body.addWidget(self.pages, 1)
        self._build_conversation()
        self._build_library()
        self.notice = label("chatStatus", wrap=True)
        self.notice.setContentsMargins(12, 0, 12, 9)
        body.addWidget(self.notice)
        for child in self.findChildren(QWidget):
            child.installEventFilter(self)

    def _build_conversation(self):
        body = column(self.conversation, 13, 9)
        self.caption = label("chatNote")
        self.caption.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        body.addWidget(self.caption)
        self.feed = QStackedWidget()
        # The welcome page must not set the minimum height of a conversation.
        self.feed.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Ignored)
        body.addWidget(self.feed, 1)
        self.welcome = QWidget()
        intro = column(self.welcome, 6, 9)
        intro.addStretch()
        self.star = label("star")
        self.star.setPixmap(icon("sparkles", "#c49bff").pixmap(44, 44))
        intro.addWidget(self.star)
        self.hero = label("chatHero")
        intro.addWidget(self.hero)
        # Both translations have explicit line breaks. Word wrapping here would
        # propagate the welcome page's height-for-width to the main window.
        self.note = label("chatNote")
        intro.addWidget(self.note)
        intro.addSpacing(9)
        self.read_example = action(self.fill_example, "suggestion")
        self.act_example = action(self.fill_example, "suggestion")
        for b in (self.read_example, self.act_example):
            intro.addWidget(b)
        intro.addStretch()
        self.feed.addWidget(self.welcome)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        bar = self.scroll.verticalScrollBar()
        bar.rangeChanged.connect(self._range_changed)
        bar.valueChanged.connect(self._scrolled)
        self.feed.addWidget(self.scroll)
        self.settings = ChatSettings(self)
        body.addWidget(self.settings)
        self.box = QWidget()
        self.box.setObjectName("chatBox")
        box = column(self.box, 9, 4)
        self.editor = Composer()
        self.editor.setFixedHeight(48)
        self.editor.setTabChangesFocus(True)
        self.editor.submitted.connect(self.submit)
        self.editor.textChanged.connect(self.sync_send)
        box.addWidget(self.editor)
        controls = self.controls = row(None, gap=5)
        self.access_btn = action(self.access_menu, "access")
        self.access_btn.setIcon(icon("phone", ACCENT))
        controls.addWidget(self.access_btn)
        controls.addStretch()
        self.resume_btn = action(self.resume)
        controls.addWidget(self.resume_btn)
        self.pause_btn = button("pause", "작업 일시 정지", self.pause, color=SUBTLE)
        self.stop_btn = button("stop", "작업 중단", self.stop, color="#ffb0bc")
        self.stop_btn.setObjectName("stop")
        self.send_btn = button("send", "메시지 보내기", self.submit, color="#ffffff")
        self.send_btn.setObjectName("send")
        for b in (self.pause_btn, self.stop_btn, self.send_btn):
            controls.addWidget(b)
        box.addLayout(controls)
        body.addWidget(self.box)
        self.disclosure = label("chatNote", wrap=True)
        body.addWidget(self.disclosure)

    def _build_library(self):
        layout = column(self.library, 14, 8)
        tabs = row(None)
        self.recent = action(lambda: self.set_archive_tab(False))
        self.archived = action(lambda: self.set_archive_tab(True))
        for b in (self.recent, self.archived):
            b.setCheckable(True)
            tabs.addWidget(b)
        self.recent.setChecked(True)
        layout.addLayout(tabs)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda: self.refresh_list())
        layout.addWidget(self.search)
        self.sessions = SessionList(self)
        layout.addWidget(self.sessions, 1)
        self.empty = label("chatNote")
        layout.addWidget(self.empty)
        self.session_menu = menu = QMenu(self.sessions)
        hidden = Qt.WidgetAttribute.WA_DontShowOnScreen
        menu.setAttribute(hidden, self.win.testAttribute(hidden))
        self.choose = menu.addAction("", self.open_selected)
        self.rename = menu.addAction("", self.rename_selected)
        self.pin = menu.addAction("", self.pin_selected)
        self.archive = menu.addAction("", self.archive_selected)
        menu.addSeparator()
        self.delete = menu.addAction("", self.delete_selected)
        for entry, key in ((self.rename, Qt.Key.Key_F2), (self.delete, Qt.Key.Key_Delete)):
            entry.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            entry.setShortcut(QKeySequence(key))
        self.sessions.currentItemChanged.connect(self.update_actions)

    def update_labels(self):
        ui = self.ui
        for b in self.findChildren(QPushButton):
            if source := b.property("sourceTip"):
                b.setAccessibleName(ui(source))
                b.setToolTip(ui(source))
        self.hero.setText(ui("무엇을 도와드릴까요?"))
        self.read_example.setText(ui("지금 화면에 보이는 내용을 요약해 줘"))
        self.act_example.setText(ui("설정에서 배터리 사용량을 찾아 줘"))
        placeholder = ui("{provider}에 메시지 보내기").format(provider=PROVIDERS[self.client.provider])
        self.editor.setPlaceholderText(placeholder)
        self.editor.setAccessibleName(placeholder)
        self.settings.update_labels()
        self._update_disclosure()
        self.recent.setText(ui("대화 목록"))
        self.archived.setText(ui("보관함"))
        self.sessions.setAccessibleName(ui("대화 목록"))
        self.sessions.show_tools(self.sessions.hot)
        self.search.setPlaceholderText(ui("제목과 메시지 검색"))
        self.empty.setText(ui("대화가 없습니다."))
        self.rename.setText(ui("이름 변경"))
        self.choose.setText(ui("열기"))
        self.delete.setText(ui("삭제"))
        self.resume_btn.setText(ui("이어 하기"))
        self.update_actions()
        self._caption()
        self.sync_access()
        self.set_status(self.status)
        tip = ui("창에 붙이기" if self.isWindow() else "새 창으로 분리")
        self.float_btn.setIcon(icon("showSidebar" if self.isWindow() else "detach", SUBTLE))
        self.float_btn.setToolTip(tip)
        self.float_btn.setAccessibleName(tip)

    def _caption(self):
        # Use the title's existing line for phone activity. Never move the composer to show progress.
        text = self.ui(PHONE_ACTIVITY[self.status]) if self.status in PHONE_ACTIVITY else self.title
        self.caption.setVisible(bool(self.title))
        self.caption.setText(
            self.caption.fontMetrics().elidedText(
                text, Qt.TextElideMode.ElideRight, max(200, self.width() - 38)
            )
        )
        self.caption.setToolTip(self.title.replace("<", "‹"))

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Resize and obj is self.feed:
            # Leave room for the editor, disclosure and any status message.
            height = event.size().height()
            self.star.setVisible(height >= 235)
            self.act_example.setVisible(height >= 180)
            self.note.setVisible(height >= 135)
            self.hero.setVisible(height >= 90)
        # Prevent phone shortcuts (including paste) from escaping the chat editor.
        if event.type() == QEvent.Type.ShortcutOverride:
            event.accept()
            return True
        return super().eventFilter(obj, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._caption()
        self.logo.setVisible(self.width() >= 336)
        compact = self.width() < 300
        if compact == self.compact:
            return
        self.compact = compact
        self.header.setContentsMargins(5 if compact else 15, 8, 3 if compact else 9, 8)
        for b in self.header_buttons:
            b.setFixedWidth(24 if compact else 30)
        for widget, normal, narrow in ((self.conversation, 13, 4), (self.welcome, 6, 0), (self.box, 9, 4)):
            side = narrow if compact else normal
            widget.layout().setContentsMargins(side, normal, side, normal)
        self.controls.setSpacing(2 if compact else 5)

    def sizeHint(self):
        return QSize(WIDTH, super().sizeHint().height())

    @property
    def docked_width(self):
        return self.width() if self.docked else 0

    @property
    def expanded(self):
        return self.dock_geometry is not None

    def has_focus(self):
        focus = QApplication.focusWidget()
        return focus is not None and self.isAncestorOf(focus)

    @stored
    def open_panel(self):
        self.place(self.floating)
        if self.db is None or not self.pages.isEnabled():
            if self.db:
                self.db.close()
            self.db = History(self.directory)
            self.pages.setEnabled(True)
            self.select(self.db.last(), restoring=True)
        else:
            self.settings.scan(choose=True)
        self.poll.start()

    def place(self, floating):
        win = self.win
        area = win.screen().availableGeometry()
        self.hide()
        self.setParent(win, Qt.WindowType.Window if floating else Qt.WindowType.Widget)
        # A detached panel has its own native window. A docked panel uses the main window again.
        hidden = Qt.WidgetAttribute.WA_DontShowOnScreen
        self.setAttribute(hidden, floating and win.testAttribute(hidden))
        if floating:
            self.setMinimumSize(336, 410)
            self.setMaximumWidth(16777215)
            self.resize(WIDTH, max(410, min(win.height(), area.height() - 64)))
            x = win.x() + win.width() + 10
            if x + WIDTH > area.right():
                x = win.x() - WIDTH - 10
            self.move(max(area.left(), x), max(area.top(), win.y()))
        else:
            self.setMinimumSize(MIN_DOCK_WIDTH, 0)
            self.setMaximumWidth(WIDTH)
            self.docked = True
            win.content.setColumnMinimumWidth(0, self.phone_minimum - win.sidebar.width())
            win.content.addWidget(self, 0, 2, 2, 1)
            self.fit_window()
        win.ai_btn.setChecked(True)
        self.update_labels()
        self.show()
        if floating and not self.testAttribute(hidden):
            self.raise_()
            self.activateWindow()
        self._focus(self.editor)

    def _focus(self, widget):
        if not self.win.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen):
            widget.setFocus()

    def fit_window(self):
        # Windows restores the last normal size after a maximize or full-screen transition.
        win = self.win
        if win.isMaximized() or win.isFullScreen() or win.isMinimized():
            return
        if self.expanded == self.docked:
            return
        area = win.screen().availableGeometry()
        if self.docked:
            # Share the existing width when the desktop cannot fit a full extension.
            before = win.geometry()
            width = min(area.width(), win.width() + WIDTH)
            x = max(area.left(), min(win.x(), area.right() + 1 - width))
            win.setGeometry(x, win.y(), width, win.height())
            win.setMinimumWidth(self.phone_minimum + MIN_DOCK_WIDTH)
            self.dock_geometry = before, win.geometry()
        else:
            # Undo automatic changes, but preserve the phone size after a manual resize.
            before, after = self.dock_geometry
            self.dock_geometry = None
            win.setMinimumWidth(self.phone_minimum)
            resized = win.width() != after.width()
            width = win.width() - WIDTH if resized else before.width()
            width = max(self.phone_minimum, min(area.width(), width))
            x = win.x() if resized or win.x() != after.x() else before.x()
            x = max(area.left(), min(x, area.right() + 1 - width))
            win.setGeometry(x, win.y(), width, win.height())

    def _remove(self):
        self.hide()
        if self.docked:
            win = self.win
            win.content.removeWidget(self)
            win.content.setColumnMinimumWidth(0, 0)
            self.docked = False
            self.fit_window()

    def toggle_float(self):
        self.floating = not self.isWindow()
        self._remove()
        self.place(self.floating)

    def dismiss(self):
        self.suspend()
        self.settings.installed = None
        self.settings.catalogs.clear()
        self.poll.stop()
        self._remove()
        self.win.ai_btn.setChecked(False)
        if self.win.state == "live":
            self._focus(self.win.view)

    def closeEvent(self, event):
        self.dismiss()
        event.accept()

    def suspend(self):
        if self.memory_dialog:
            self.memory_dialog.reject()
        self.settings.cancel()
        self.client.stop()
        self.sync_access()

    def disconnected(self):
        if self.granted:
            self.suspend()

    def shutdown(self):
        self.dismiss()
        if self.db:
            self.db.close()
            self.db = None

    def set_status(self, code):
        self.status = code
        self._caption()
        provider = self.client.provider
        self.notice.setText(
            self.ui(STATUS.get(code, "")).format(
                provider=PROVIDERS[provider],
                cli="Codex CLI" if provider == "codex" else "Claude Code",
                login="codex login" if provider == "codex" else "claude auth login",
            )
        )
        self.notice.setVisible(bool(self.notice.text()))
        self.sync_send()

    def sync_send(self):
        busy = self.client.busy
        available = not self.settings.problem
        self.memory_btn.setVisible(self.client.provider in ("codex", "claude"))
        self.memory_btn.setEnabled(not busy and self.pages.isEnabled())
        self.history_btn.setEnabled(not busy)
        self.provider_btn.setEnabled(not busy and self.pages.isEnabled())
        self.settings.setEnabled(not busy)
        self.new_btn.setEnabled(not busy)
        self.send_btn.setEnabled(available and bool(self.editor.toPlainText().strip()))
        self.send_btn.setVisible(not busy)
        self.pause_btn.setVisible(busy)
        self.stop_btn.setVisible(busy)
        self.resume_btn.setVisible(self.status == "paused" and not busy)

    def _update_disclosure(self):
        message = "대화와 허용한 화면은 AI 모델에 전송됩니다."
        if self.db and self.client.provider in ("codex", "claude"):
            try:
                profile = self.db.memory.profile()
            except sqlite3.Error:
                profile = None
            if profile and profile.enabled:
                message = "대화와 허용한 화면, 관련 메모리를 AI에 보냅니다."
                if profile.auto:
                    message = (
                        "이 PC에 메모리를 자동 저장합니다.\n대화와 허용한 화면, 관련 메모리를 AI에 보냅니다."
                    )
        self.disclosure.setText(self.ui(message))

    def open_memory(self):
        client = self.client
        if not self.db or self.memory_dialog or client.busy or not self.pages.isEnabled():
            return
        if client.provider not in ("codex", "claude"):
            return
        try:
            profile = self.db.memory.profile()
        except sqlite3.Error:
            self.win.toast("메모리를 불러오지 못했습니다.")
            return
        dialog = self.memory_dialog = MemoryDialog(self, self.db.memory, client.provider, profile)

        def closed():
            self.memory_dialog = None
            dialog.deleteLater()
            self._focus(self.editor)

        dialog.changed.connect(client.reset_context)
        dialog.changed.connect(self._update_disclosure)
        dialog.finished.connect(closed)
        dialog.open()

    def _access_key(self):
        # Old chatShareNotice values recorded a dismissed notice, not ongoing consent.
        target = self.win.engine.target
        return f"chatPhoneAccess/{target}/{self.client.provider}" if target else None

    def _agreed(self, key, mode):
        """A confirmed choice also covers every narrower one, never a broader one."""
        notice = self.win.settings.value(key + "/notice")
        return notice in LEVELS and LEVELS.index(notice) >= LEVELS.index(mode)

    def _save_access(self, mode):
        key = self._access_key()
        if not key:
            return
        settings = self.win.settings
        settings.setValue(key + "/mode", mode)
        if mode != "off" and not self._agreed(key, mode):
            settings.setValue(key + "/notice", mode)
        settings.sync()
        if settings.status() in (QSettings.Status.AccessError, QSettings.Status.FormatError):
            self.win.toast("설정을 저장할 수 없습니다. 폴더 쓰기 권한을 확인하세요.")

    def _selected_access(self):
        mode = self.client.access.choice
        if mode != "off" or self.win.state != "live" or self.win.engine.view_only:
            return mode
        key = self._access_key()
        if not key:
            return "off"
        saved = self.win.settings.value(key + "/mode")
        return saved if saved in LEVELS and self._agreed(key, saved) else "off"

    def sync_access(self):
        if self.input_review:
            self.input_review.refresh()
        mode = self.client.access.choice
        if self.granted and mode == "off":
            self.granted = False
            self.client.stop()
            self.win.update_brand()
        granted = mode != "off"
        if self.access_btn.property("granted") != granted:
            self.access_btn.setProperty("granted", granted)
            self.access_btn.style().polish(self.access_btn)
        selected = self._selected_access()
        self.access_btn.setText(self.ui(ACCESS[selected]))
        self.access_btn.setToolTip(
            self.ui("다음 메시지를 보내면 저장한 권한을 적용합니다.") if selected != mode else ""
        )
        self.note.setText(
            self.ui("아래에서 iPhone 접근을 허용하면\n화면을 함께 보며 도와드릴 수 있어요.")
            if selected == "off"
            else self.ui("iPhone 화면을 보며 도와드릴 수 있어요.")
        )

    def access_menu(self):
        menu = QMenu(self)
        selected = self._selected_access()
        client, control = self.client, self.win.engine.control
        key = self._access_key()

        def choose(mode):
            if client is self.client and control is self.win.engine.control and key == self._access_key():
                self.authorize(mode)

        for mode, source in ACCESS.items():
            label = self.ui(source)
            if mode in REVIEWS:
                label += " · " + self.ui(REVIEWS[mode])
            item = menu.addAction(label)
            item.setCheckable(True)
            item.setChecked(selected == mode)
            item.triggered.connect(lambda checked, m=mode: choose(m))
        menu.aboutToHide.connect(menu.deleteLater)
        point = self.access_btn.mapToGlobal(self.access_btn.rect().topLeft())
        point.setY(point.y() - menu.sizeHint().height() - 4)
        menu.popup(point)

    def _screen_notice(self, provider):
        return self.ui(
            "요청한 화면은 {provider} 모델에 전송됩니다. 민감한 정보가 보이면 허용하지 마세요."
        ).format(provider=provider)

    def _confirm_access(self, mode):
        key = self._access_key()
        if key and self._agreed(key, mode):
            return True
        provider = PROVIDERS[self.client.provider]
        dialog = DeskDialog(
            self,
            "이 iPhone에 대한 권한을 기억할까요?",
            [
                {
                    "screen": "공유 중에 이 도구가 화면을 볼 수 있습니다. 터치와 글 입력은 차단됩니다.",
                    "control": "공유 중에 이 도구가 화면을 보고 터치와 글 입력을 할 수 있습니다.",
                    "full": "공유 중에 이 도구가 묻지 않고 화면을 보며 터치와 글 입력을 합니다. 메시지가 바로 전송될 수 있습니다.",
                }[mode],
                self._screen_notice(provider),
                self.ui("이 PC에서 {provider}로 이 iPhone을 사용할 때 선택한 권한을 기억합니다.").format(
                    provider=provider
                ),
                "다시 연결하거나 앱을 다시 열어도 메시지를 보내면 적용됩니다. 입력란 아래에서 언제든지 끌 수 있습니다.",
            ],
            accept=ACCESS[mode],
        )
        try:
            return dialog.exec() == QDialog.DialogCode.Accepted
        finally:
            dialog.deleteLater()

    def _review_input(self, op, args, view, expires, approve):
        """A decision belongs to just this call, share, provider and visible conversation."""
        win, client = self.win, self.client
        session, generation = win.session_change, win.engine.generation
        control, grant = win.engine.control, client.access.active_grant

        def active():
            return (
                client is self.client
                and client.busy
                and grant is not None
                and grant.control
                and client.access.active_grant is grant
                and control is not None
                and win.engine.control is control
                and control.view is view
                and control.current(view)
                and self.isVisible()
                and not self.isMinimized()
                and win.isVisible()
                and not win.isMinimized()
                and not win.closing
                and win.wts
                and win.state == "live"
                and not win.engine.paused
                and not win.engine.view_only
                and win.session_change == session
                and win.engine.generation == generation
                and time.monotonic() < expires
            )

        dialog = InputReview.create(self, op, args, view) if active() and not self.input_review else None
        if dialog is None:
            client.stop("unconfirmed")
            return
        self.input_review = dialog

        def finished(result):
            dialog.deleteLater()
            if self.input_review is not dialog:
                return
            self.input_review = None
            if result == QDialog.DialogCode.Accepted and dialog.approve.isEnabled() and active():
                approve(remember=dialog.remember)
            elif client is self.client and client.busy:
                if time.monotonic() >= expires:
                    client.stop("review_timeout")
                else:
                    client.stop("unconfirmed" if active() else "review_changed")

        dialog.finished.connect(finished)
        dialog.show_until(expires, active)

    def authorize(self, mode):
        self.client.access.forget()  # Picking any menu item, even the current one, starts over.
        if mode == "off":
            self._save_access("off")
            self.suspend()
            self.win.update_brand()
            return
        if self.client.access.choice != mode:
            self._grant_access(mode, remember=True)

    def _grant_access(self, mode, *, remember):
        win = self.win
        control = win.engine.control
        key = self._access_key()
        if (
            mode not in LEVELS
            or win.state != "live"
            or not control
            or win.engine.view_only
            or win.engine.paused
            or win.isMinimized()
            or not win.require_session_monitor()
        ):
            self.set_status("offline")
            return False
        if control.enabled and self.client.access.mode == "off":
            self.set_status("busy")
            return False
        session, generation, client = win.session_change, win.engine.generation, self.client
        if remember and not self._confirm_access(mode):
            return False
        if (
            not self.isVisible()
            or self.isMinimized()
            or client is not self.client
            or win.closing
            or not win.isVisible()
            or win.isMinimized()
            or not win.wts
            or win.state != "live"
            or win.engine.view_only
            or win.engine.paused
            or win.session_change != session
            or win.engine.control is not control
            or win.engine.generation != generation
            or self._access_key() != key
        ):
            return False
        self.granted = self.client.access.grant(mode)
        if not self.granted:
            self.set_status("busy")
        else:
            if remember:
                self._save_access(mode)
            if self.status in ("busy", "offline"):
                self.set_status("")
        self.sync_access()
        win.update_brand()
        return self.granted

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and self.isMinimized():
            self.suspend()

    def fill_example(self):
        self.editor.setPlainText(self.sender().text())
        self._focus(self.editor)

    def _reset_feed(self):
        self.follow = True
        self.reply = None
        transcript = QWidget()
        transcript.setObjectName("transcript")
        self.bubbles = column(transcript, 2, 10)
        self.bubbles.addStretch()
        self.scroll.setWidget(transcript)
        self.feed.setCurrentWidget(self.welcome)
        for role, body in self.records:
            self.bubble(role, body)
        self.scroll_down()

    def bubble(self, role, text):
        self.feed.setCurrentWidget(self.scroll)
        item = Bubble(self.scroll.widget(), role, text, self)
        align = Qt.AlignmentFlag.AlignRight if role == "user" else Qt.AlignmentFlag.AlignLeft
        self.bubbles.insertWidget(self.bubbles.count() - 1, item, 0, align)
        return item

    def _scrolled(self, value):
        self.follow = self.scroll.verticalScrollBar().maximum() - value <= 8

    def _range_changed(self, minimum, maximum):
        # Qt can finish laying out the document several events after a send or a delta.
        if self.follow:
            self.scroll.verticalScrollBar().setValue(maximum)

    def scroll_down(self):
        self.follow = True
        bar = self.scroll.verticalScrollBar()
        bar.setValue(bar.maximum())

    def stream(self, text):
        if self.reply is None:
            self.reply = self.bubble("assistant", text)
        else:
            self.reply.display(text)

    @stored
    def complete(self, text, reason):
        if self.input_review:
            dialog, self.input_review = self.input_review, None
            dialog.reject()
        if self.pending:
            # Startup failed or was canceled. Never include unsent messages in future context.
            self.editor.setPlainText(self.pending)
            self.editor.setReadOnly(False)
            self.pending = ""
            self._reset_feed()
            if reason == "paused":
                reason = "stopped"
        self.set_status(reason)
        if text:
            self.stream(text)
            self.records.append(("assistant", text))
            self.db.append(self.key, "assistant", text)
        self.reply = None
        self.sync_access()
        if reason == "done" and self.client.provider not in self.settings.catalogs:
            self.settings.activate()
        if self.pages.currentWidget() is self.library:
            self.refresh_list()

    def stop(self):
        self.client.stop()
        self.sync_access()

    def pause(self):
        self.client.stop("paused")

    def resume(self):
        self._send(self.ui("확인된 부분부터 이어서 진행해 줘. 이미 한 동작은 반복하지 마."))

    def submit(self):
        self._send(self.editor.toPlainText().strip(), clear=True)

    def _send(self, text, *, clear=False):
        if (
            not text
            or self.memory_dialog
            or self.client.busy
            or not self.isVisible()
            or self.isMinimized()
            or self.win.closing
            or self.win.engine.minimized
            or not self.win.isVisible()
            or self.win.isMinimized()
            or not self.pages.isEnabled()
        ):
            return
        if len(text) > 8000 or "\x00" in text:
            self.set_status("long")
            return
        if problem := self.settings.problem:
            self.set_status(problem)
            return
        # Only sending or resuming a request can reactivate a saved choice.
        # Rotate even a live token so a new turn gets a full deadline and no old view.
        mode = self._selected_access()
        if mode != "off" and not self._grant_access(mode, remember=False):
            return
        self.settings.cancel()
        self.pending = text
        if clear:
            self.editor.clear()
        self.editor.setReadOnly(True)
        self.bubble("user", text)
        self.scroll_down()
        if self.client.provider in ("codex", "claude"):
            self.client.memory = self.db.memory
        self.client.ask(text, self.records)
        self.sync_send()

    @stored
    def accepted(self):
        text = self.pending
        if self.key is None:
            self.title = " ".join(text.split())[:52]
            self.key = self.db.create(self.title, self.client.options)
            self.db.select(self.key)
            self._caption()
        self.db.append(self.key, "user", text)
        self.records.append(("user", text))
        self.pending = ""
        self.editor.setReadOnly(False)
        # Learn only from accepted user text, never from drafts, screens or model replies.
        if self.client.provider in ("codex", "claude"):
            try:
                note = self.db.memory.remember(self.client.provider, text)
            except (sqlite3.Error, ValueError):
                self.win.toast("메모리를 저장하지 못했습니다.")
            else:
                if note:
                    self.win.toast("메모리를 저장했습니다. 대화창 위의 메모리에서 확인하세요.")

    def new_chat(self):
        if self.db and self.pages.isEnabled():
            self.select(None, keep_access=True)

    def choose_provider(self, provider):
        if provider != self.client.provider and not self.client.busy and self.pages.isEnabled():
            self.select(None, provider=provider)

    @stored
    def choose_model(self, options):
        # Fast is an explicit choice for this provider and model only.
        self.configure(self.db.preferred(options.provider, options.model) or options)

    @stored
    def configure(self, options, *, reset=False):
        if self.client.busy or options.provider != self.client.provider:
            return
        self.db.configure(self.key, options, forget_model=self.client.options.model if reset else None)
        self.client.configure(options)
        self.settings.update_labels()
        if self.settings.problem:
            self.set_status(self.settings.problem)
        elif self.status in (
            "options",
            "failed",
            "unsupported",
            "missing",
            "login",
            "fast_ready",
            "fast_unavailable",
        ):
            self.set_status("")
        else:
            self.sync_send()

    @stored
    def select(self, key, *, provider=None, keep_access=False, restoring=False):
        previous = self.client
        if previous.busy:
            return
        self.settings.cancel()
        session = self.db.get(key) if key else None
        records = self.db.messages(key) if key else []
        if session:
            options = session.options
        else:
            source = None if restoring else provider or previous.provider
            options = self.db.preferred(source) or Options(source or "codex")
        self.db.select(key, defaults=options if not session and not restoring else None)
        if self.key is not None:
            self.drafts[self.key] = self.editor.toPlainText()
        elif key or provider:
            self.drafts[previous.provider] = self.editor.toPlainText()
        client = self._client(options)
        win = self.win
        # Only a deliberate chat switch can carry a still-live grant. Opening the
        # panel, deleting or archiving a chat must never grant phone access.
        self.granted = (
            keep_access
            and self.granted
            and previous.provider == client.provider
            and win.state == "live"
            and win.wts
            and not win.closing
            and self.isVisible()
            and not self.isMinimized()
            and win.isVisible()
            and not win.isMinimized()
            and previous.access.transfer_to(client.access)
        )
        previous.stop()
        previous.deleteLater()
        self.client = client
        self.key = key
        self.title = session.title if session else ""
        self.records = records
        self._reset_feed()
        self.editor.setPlainText(self.drafts.pop(key or options.provider, ""))
        self.set_status("")
        self.update_labels()
        win.update_brand()
        self.show_chat()
        self.settings.activate(choose=not key and not provider)

    def show_chat(self):
        self.pages.setCurrentWidget(self.conversation)
        self._focus(self.editor)

    def toggle_list(self):
        if self.client.busy or not self.db or not self.pages.isEnabled():
            return
        if self.pages.currentWidget() is self.library:
            self.show_chat()
        else:
            self.pages.setCurrentWidget(self.library)
            self.refresh_list()
            self._focus(self.search)

    def set_archive_tab(self, archived):
        self.archived.setChecked(archived)
        self.recent.setChecked(not archived)
        self.refresh_list()

    @stored
    def refresh_list(self):
        selected = self.current()
        target = selected.id if selected else self.key
        self.sessions.open_timer.stop()
        self.sessions.hide_tools()
        self.sessions.clear()
        sessions = self.db.list_sessions(self.search.text(), self.archived.isChecked())
        chosen = 0
        for index, session in enumerate(sessions):
            name = PROVIDERS[session.options.provider]
            item = QListWidgetItem(f"{name}  ·  {session.title}")
            if session.pinned:
                item.setIcon(icon("pin", ACCENT))
            item.setData(Qt.ItemDataRole.UserRole, session)
            self.sessions.addItem(item)
            if session.id == target:
                chosen = index
        self.sessions.setCurrentRow(chosen)
        self.empty.setVisible(not sessions)
        self.update_actions()

    def current(self):
        item = self.sessions.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def update_actions(self):
        selected = self.current()
        self.pin.setText(self.ui("고정 해제" if selected and selected.pinned else "고정"))
        self.archive.setText(self.ui("복원" if self.archived.isChecked() else "보관"))
        self.choose.setVisible(not self.archived.isChecked())
        for b in (self.pin, self.rename, self.choose, self.archive, self.delete):
            b.setEnabled(selected is not None)

    def open_selected(self):
        if (session := self.current()) and not session.archived:
            if self.key == session.id:
                self.show_chat()
            else:
                self.select(session.id, keep_access=True)

    @stored
    def pin_selected(self):
        if session := self.current():
            self.db.pin(session.id, not session.pinned)
            self.refresh_list()

    @stored
    def archive_selected(self):
        if session := self.current():
            if session.id == self.key:
                self.select(None)
                self.pages.setCurrentWidget(self.library)
            self.db.archive(session.id, not session.archived)
            self.refresh_list()

    @stored
    def delete_selected(self):
        if self.client.busy or not (session := self.current()):
            return
        dialog = DeskDialog(
            self,
            "이 대화를 삭제할까요?",
            ["이 PC에 저장된 대화와 메시지가 삭제됩니다. 이 작업은 되돌릴 수 없습니다."],
            device=session.title,
            accept="삭제",
            destructive=True,
        )
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            if not self.db or self.client.busy or not self.isVisible() or self.current() != session:
                return
            self.db.delete(session.id)
            if session.id == self.key:
                self.select(None)
                self.pages.setCurrentWidget(self.library)
            self.drafts.pop(session.id, None)
            self.refresh_list()
        finally:
            dialog.deleteLater()

    @stored
    def rename_selected(self):
        if not (session := self.current()):
            return
        editor = QLineEdit(session.title)
        editor.setAccessibleName(self.ui("대화 이름 변경"))
        editor.setMaxLength(100)
        dialog = DeskDialog(self, "대화 이름 변경", [], extra=editor, accept="저장")
        dialog.approve.setDefault(True)
        editor.setFocus()
        editor.selectAll()
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted or not editor.text().strip():
                return
            self.db.rename(session.id, editor.text())
            if self.key == session.id:
                self.title = editor.text().strip()
                self._caption()
            self.refresh_list()
        finally:
            dialog.deleteLater()
