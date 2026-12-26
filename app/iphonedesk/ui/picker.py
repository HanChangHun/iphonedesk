"""Select an approved iPhone, refresh its routes and confirm changes to local registrations."""

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from iphonedesk.device import profile
from iphonedesk.diagnostics import Code
from iphonedesk.engine import READY, STOP_UNCONFIRMED
from iphonedesk.ui.style import icon
from iphonedesk.ui.widgets import ChoiceBox, DeskDialog, PhoneList, SetupSteps, ViewOnlyCheck, button
from support import APP_NAME

REDISCOVERY_MS = (2000, 5000, 10000, 20000)
REVOKE_PAIRING = "페어링을 해제하려면 iPhone에서 설정 → 개인정보 보호 및 보안 → 안전 점검을 여세요."
PAIR_STEPS = {
    "waiting": (
        "무선 등록",
        "iPhone에서 설정 → 개발자 → 페어링된 Mac을 여세요.\n2분 안에 위 이름을 선택하고 페어링을 누르세요.",
    ),
    "code": (
        "iPhone에 인증번호 입력",
        "본인 iPhone에만 입력하세요. 직접 시작하지 않았다면 취소하세요.\n입력 후에는 iPhone에 페어링 기록이 남을 수 있습니다.",
    ),
    "review": (
        "iPhone 확인",
        "번호를 입력한 iPhone이 맞으면 1분 안에 등록하세요. 화면 공유는 따로 시작합니다.",
    ),
}


class PhonePicker(QWidget):
    """Own the pre-session UI and discovery timers. The main window starts and ends sharing."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.engine = win.engine
        self.preferred = "wifi"
        self.chosen = None
        self.preparing = False
        self.scanning = False
        self.keep_selection = False
        self.retry_timer = QTimer(self)
        self.retry_timer.setSingleShot(True)
        self.retry_timer.timeout.connect(self.retry_discovery)
        self.retry_count = 0
        self.confirming = False
        self.pair_step = ""
        self.pair_generation = None
        self.saved_notice = False
        self.notice = ""
        self.scan_delay = QTimer(self)
        self.scan_delay.setSingleShot(True)
        self.scan_delay.timeout.connect(self.rescan_after_change)
        self.refresh_on_complete = False
        self.hint_source = ""
        self.sharing_hint = ""
        self.unfinished = {
            k.split("/", 1)[1] for k in self.win.settings.allKeys() if k.startswith("pending/")
        }
        self._build()
        self.engine.usb_ready.connect(self.show_usb)
        self.engine.discovered.connect(self.show_phones)
        self.engine.verified_name.connect(self.cache_name)
        self.engine.pairing_step.connect(self.show_pairing)
        self.engine.paired.connect(self.remember_pairing)
        self.engine.share_pending.connect(self.mark_sharing)

    def _build(self):
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setObjectName("ready")
        bounds = QVBoxLayout(self)
        bounds.setContentsMargins(18, 8, 18, 8)
        bounds.setSpacing(0)
        bounds.addStretch(5)
        panel = QWidget()
        panel.setMaximumWidth(364)
        panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addLayout(self._picker_heading())
        self.phones = PhoneList()
        self.phones.itemSelectionChanged.connect(self.select_phone)
        self.phones.hide()
        layout.addWidget(self.phones)
        self.intro = SetupSteps()
        layout.addWidget(self.intro)
        self.pair_value = QLabel()
        self.pair_value.setObjectName("pairValue")
        self.pair_value.setTextFormat(Qt.TextFormat.PlainText)
        self.pair_value.setWordWrap(True)
        self.pair_value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pair_value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.pair_value.hide()
        layout.addWidget(self.pair_value)
        self.pair_name = QLineEdit()
        self.pair_name.setObjectName("pairName")
        self.pair_name.setReadOnly(True)
        self.pair_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pair_name.setMinimumHeight(50)
        self.pair_name.hide()
        layout.addWidget(self.pair_name)
        self.description = QLabel()
        self.description.setObjectName("description")
        self.description.setTextFormat(Qt.TextFormat.PlainText)
        self.description.setWordWrap(True)
        layout.addWidget(self.description)
        layout.addLayout(self._connection_buttons())
        self.sharing_note = QLabel()
        self.sharing_note.setObjectName("details")
        self.sharing_note.setTextFormat(Qt.TextFormat.PlainText)
        self.sharing_note.setWordWrap(True)
        layout.addWidget(self.sharing_note)
        layout.addLayout(self._sharing_options())
        self.session_label = QLabel()
        self.session_label.setObjectName("details")
        self.session_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.session_label.setWordWrap(True)
        layout.addWidget(self.session_label)
        align = QHBoxLayout()
        align.setSpacing(0)
        align.addWidget(panel)
        bounds.addLayout(align)
        bounds.addStretch(6)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Keep room for the heading and both connection choices beside the sidebar.
        margin = min(18, max(6, (self.width() - 258) // 2))
        self.layout().setContentsMargins(margin, 8, margin, 8)
        # Wrapped setup steps can share a short window with the update banner and bottom bar.
        compact = self.height() < 340
        padding = 8 if compact else 14
        self.intro.layout().setContentsMargins(14, padding, 14, padding)
        self.intro.layout().setSpacing(6 if compact else 12)

    def _picker_heading(self):
        heading = QHBoxLayout()
        heading.setSpacing(10)
        glyph = QLabel()
        glyph.setPixmap(icon("logo").pixmap(QSize(37, 37)))
        heading.addWidget(glyph)
        self.title = QLabel()
        self.title.setObjectName("hero")
        heading.addWidget(self.title, 1)
        self.scan_btn = button("refresh", "기기 새로고침  ·  F5", self.scan_phones, color="#ceb4f9")
        self.scan_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        heading.addWidget(self.scan_btn)
        return heading

    def _connection_buttons(self):
        self.connect_btn = QPushButton()
        self.wifi_btn = QPushButton()
        # Retry is a separate action. A discovery result must never turn a
        # mouse press on Retry into a click that begins sharing.
        self.find_btn = QPushButton()
        self.find_btn.setIcon(icon("usb"))
        self.find_btn.clicked.connect(self.scan_phones)
        self.pair_btn = QPushButton()
        self.pair_btn.setIcon(icon("wifi"))
        self.pair_btn.clicked.connect(self.start_pairing)
        self.approve_pair = QPushButton()
        self.approve_pair.clicked.connect(self.approve_pairing)
        self.retry_btn = QPushButton()
        self.retry_btn.setIcon(icon("refresh"))
        self.retry_btn.clicked.connect(lambda: self.scan_phones(keep_usb=True))
        choices = QHBoxLayout()
        choices.setSpacing(10)
        for action in (
            self.connect_btn,
            self.wifi_btn,
            self.retry_btn,
            self.find_btn,
            self.pair_btn,
            self.approve_pair,
        ):
            action.setObjectName("connect")
            action.setFixedHeight(44)
            action.setIconSize(QSize(20, 20))
            action.setCursor(Qt.CursorShape.PointingHandCursor)
            choices.addWidget(action, 1)
        self.wifi_btn.setIcon(icon("wifi"))
        self.connect_btn.clicked.connect(self.usb_action)
        self.wifi_btn.clicked.connect(self.wifi_action)
        return choices

    def _sharing_options(self):
        self.check_btn = QPushButton()
        self.check_btn.setObjectName("inspect")
        self.check_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.check_btn.clicked.connect(self.inspect_sessions)
        options = QHBoxLayout()
        self.view_check = ViewOnlyCheck()
        self.view_check.setChecked(self.win.settings.value("viewOnly", False, type=bool) is True)
        self.view_check.toggled.connect(lambda value: self.win.settings.setValue("viewOnly", value))
        options.addWidget(self.view_check)
        options.addStretch()
        options.addWidget(self.check_btn)
        return options

    def update_labels(self, ui):
        self.pair_name.setAccessibleName(ui("iPhone 확인"))
        self.phones.setAccessibleName(ui("연결할 iPhone"))
        self.check_btn.setText(ui("화면 공유 상태 확인"))
        self.check_btn.setToolTip(ui("공유를 시작하지 않고 활성 미디어 세션 수를 확인합니다."))
        self.view_check.setText(ui("보기 전용"))
        self.view_check.setToolTip(ui("터치, 키보드, 클립보드 없이 화면만 봅니다."))
        self.show_hint(self.hint_source, self.sharing_hint)
        self.update_last_session()
        self.phones.update_labels(ui)

    def update_last_session(self):
        if self.saved_notice:
            self.session_label.setText(
                self.win.ui("무선 등록이 이미 완료되었습니다. Wi-Fi 관리에서 확인하세요.")
            )
            return
        self.session_label.setText(
            self.win.ui("이 PC의 마지막 연결   ") + self.win.last_session if self.win.last_session else ""
        )

    def device_changed(self):
        self.scan_delay.start(750)

    def stop_timers(self):
        self.retry_timer.stop()
        self.scan_delay.stop()

    def prepare_search(self):
        """Show progress while the worker loads the iOS stack and checks pending registrations."""
        self.preparing = self.scanning = True
        self.show_hint("iPhone을 찾고 있습니다…")
        self.connection_choices()

    def reset_scan(self):
        self.stop_timers()
        self.retry_count = 0
        self.refresh_on_complete = False
        self.preparing = self.scanning = self.keep_selection = False

    def present(self, state, message):
        self.clear_pairing()
        self.notice = message if state == "pause" and message != READY else ""
        self.show_hint(message)
        self.saved_notice = state == "pause" and self.engine.take_late_pairing_notice()
        self.session_label.setVisible(self.saved_notice or bool(self.win.last_session) and state == "pause")
        self.update_last_session()
        if state == "pause":
            if self.engine.transport == "wifi":
                self.preferred = "wifi"
            self.scan_phones()
        self.connection_choices()

    def mark_sharing(self, digest, pending):
        # A crash can leave a stream active. Keep a warning, never a command
        # to reconnect or stop an unknown session after restart.
        if pending:
            self.unfinished.add(digest)
            self.win.settings.setValue("pending/" + digest, True)
        elif digest in self.unfinished:
            self.unfinished.discard(digest)
            self.win.settings.remove("pending/" + digest)
        else:
            return
        self.win.settings.sync()

    def pending_notice(self):
        selected = self.selected_phone()
        if self.unfinished and (not selected or selected.digest in self.unfinished):
            if selected and selected.available:
                return "이전 공유가 끝났는지 보려면 ‘화면 공유 상태 확인’을 누르세요."
            return "이전 공유가 끝났는지 iPhone의 기기 허브에서 확인하세요."
        return ""

    def can_retry(self):
        phone = self.selected_phone()
        return (
            self.win.state == "pause"
            and not self.scanning
            and not self.win.closing
            and not self.engine.minimized
            and self.retry_count < len(REDISCOVERY_MS)
            and phone is not None
            and phone.allowed
            and phone.wifi
            and not phone.available
            and not phone.needs_pairing
        )

    def schedule_discovery(self):
        self.retry_timer.stop()
        if self.can_retry():
            self.retry_timer.start(REDISCOVERY_MS[self.retry_count])

    def retry_discovery(self):
        if not self.win.isVisible() or not self.can_retry():
            return
        if self.confirming:
            self.schedule_discovery()
            return
        self.scan_phones(automatic=True)

    def rescan_after_change(self):
        if self.scanning:
            self.refresh_on_complete = True
        else:
            self.scan_phones()

    def cache_name(self, digest, name):
        name = profile.display_name(name)
        if digest and name and self.win.settings.value("phones/" + digest) != name:
            self.win.settings.setValue("phones/" + digest, name)
            self.win.settings.sync()

    def scan_phones(self, *, automatic=False, keep_usb=False):
        if (
            self.win.state != "pause"
            or self.win.closing
            or self.engine.minimized
            or self.scanning
            or self.confirming
        ):
            return
        if self.engine.request_scan():
            self.retry_timer.stop()
            self.retry_count = self.retry_count + 1 if automatic else 0
            phone = self.selected_phone()
            self.keep_selection = bool(
                phone and phone.allowed and phone.wifi and not phone.ip and (keep_usb or not phone.usb)
            )
            self.scanning = True
            if not self.keep_selection:
                self.show_hint(self.notice or "iPhone을 찾고 있습니다…")
            self.connection_choices()

    def show_hint(self, message, sharing=""):
        self.hint_source = message
        self.sharing_hint = sharing
        self.description.setText(self.win.ui(message))
        self.description.setVisible(bool(message))
        self.sharing_note.setText(self.win.ui(sharing))
        self.sharing_note.setVisible(bool(sharing))

    def picker_hint(self, hint=""):
        phone = self.selected_phone()
        pending = self.pending_notice()
        if self.notice in (profile.INTERRUPTED, profile.RECOVERY_FAILED):
            self.show_hint(self.notice, pending)
        elif phone and phone.allowed and not phone.available:
            # A pending close is a separate, historical fact. Only current
            # reachability determines which connection buttons are available.
            notice = self.notice if self.engine.transport == "address" else ""
            self.show_hint(notice or phone.wifi_issue or hint or profile.OFFLINE, pending)
        elif not phone and hint and pending:
            self.show_hint(hint, pending)
        else:
            notice = "" if pending and self.notice == STOP_UNCONFIRMED else self.notice
            self.show_hint(notice or pending or (phone.wifi_issue if phone else "") or hint)

    def show_usb(self, gen, phone):
        if (
            self.scanning
            and not self.confirming
            and self.chosen in (None, phone.digest)
            and phone.allowed
            and phone.usb
        ):
            self.show_phones(gen, [phone], "", partial=True)

    def show_phones(self, gen, phones, hint, *, partial=False):
        if self.win.closing or gen != self.engine.generation or self.win.state != "pause":
            return
        # USB or the user's saved selection changed during discovery. A
        # delayed result must not resurrect a forgotten or disconnected phone.
        if self.refresh_on_complete:
            if not partial:
                self.scanning = self.keep_selection = self.refresh_on_complete = False
                self.scan_delay.start(50)
            return
        self.scanning = self.keep_selection = partial
        previous = self.chosen
        names = [
            p.name or profile.display_name(self.win.settings.value("phones/" + p.digest)) or "iPhone"
            for p in phones
        ]
        pick = self.phones.populate(phones, names, previous, self.win.ui)
        if pick >= 0:
            self.chosen = phones[pick].digest
        if previous and pick < 0 and phones:
            hint = "선택한 iPhone이 없습니다. 다시 선택하세요."
        self.picker_hint(hint)
        self.connection_choices()
        if partial:
            return
        self.notice = ""
        self.schedule_discovery()

    def selected_phone(self):
        selection = self.phones.selectedItems()
        if not selection or (self.scanning and not self.keep_selection):
            return None
        return selection[0].data(Qt.ItemDataRole.UserRole)

    def select_phone(self):
        phone = self.selected_phone()
        if phone:
            self.chosen = phone.digest
            self.retry_count = 0
            self.picker_hint()
        self.connection_choices()
        self.schedule_discovery()

    def preferred_mode(self, phone):
        if phone.ip and (not phone.usb or self.preferred == "wifi"):
            return "wifi"
        return "usb"

    def connection_choices(self):
        idle = self.win.state == "pause"
        phone = self.selected_phone() if idle else None
        allowed = not phone or phone.allowed
        can_usb = bool(phone and phone.usb)
        can_wifi = bool(phone and phone.ip)
        registered = phone.wifi if phone else profile.registered()
        ui = self.win.ui
        first = idle and not self.phones.count() and not registered and not self.unfinished
        suggest_usb = first and (
            self.hint_source == profile.NO_LAN
            or self.hint_source in profile.USB_HINTS.values()
            and self.hint_source != profile.USB_HINTS[Code.USB_SERVICE]
        )
        self.title.setText(ui("첫 연결 준비" if first else "iPhone 선택") if idle else APP_NAME)
        if self.pair_step:
            self.title.setText(ui(PAIR_STEPS[self.pair_step][0]))
        self.intro.setVisible(first)
        if first:
            self.intro.update_labels(ui, usb=suggest_usb)
        if first and self.hint_source in (
            READY,
            "iPhone을 찾고 있습니다…",
            "iPhone의 잠금을 풀고 USB로 연결해 주세요.",
            profile.USB_HINTS[Code.USB_SERVICE],
        ):
            self.description.hide()
        self.find_btn.setVisible(first)
        self.find_btn.setText(ui("찾는 중…" if self.scanning else "USB 찾기"))
        self.find_btn.setToolTip(ui("기기 새로고침  ·  F5"))
        self.find_btn.setEnabled(first and not self.scanning)
        self.pair_btn.setVisible(first)
        self.pair_btn.setEnabled(not self.preparing)
        self.pair_btn.setText(ui("무선 등록"))
        self.approve_pair.setVisible(self.pair_step == "review")
        self.approve_pair.setText(ui("등록"))
        self.scan_btn.setVisible(idle and not first)
        self.scan_btn.setEnabled(not self.scanning)
        self.phones.setVisible(idle and self.phones.count() > 0)
        self.phones.setEnabled(not self.scanning or self.keep_selection)
        available = idle and bool(phone and phone.available)
        self.view_check.setVisible(available)
        self.check_btn.setVisible(available)
        self.check_btn.setEnabled(available)
        repair = bool(phone and can_usb and phone.needs_pairing)
        retry = (
            idle and allowed and registered and not can_wifi and not repair and (bool(phone) or self.scanning)
        )
        self.connect_btn.setVisible(not first and (not retry or can_usb))
        self.wifi_btn.setVisible(idle and allowed and not retry and not first)
        self.retry_btn.setVisible(retry)
        self.retry_btn.setEnabled(retry and not self.scanning)
        self.retry_btn.setProperty("searching", self.scanning)
        retry_text = "Wi-Fi 찾기" if can_usb else "iPhone 다시 찾기"
        self.retry_btn.setText(ui("Wi-Fi 찾는 중…" if self.scanning else retry_text))
        self.retry_btn.setToolTip(ui("기기 새로고침  ·  F5"))
        self.connect_btn.setIcon(icon("usb") if idle else QIcon())
        if idle:
            action_text = "USB 연결" if allowed else "이 PC에 iPhone 추가"
        else:
            action_text = "취소" if self.win.state == "loading" else "종료 중…"
        self.connect_btn.setText(ui(action_text))
        paired = registered and not repair
        self.wifi_btn.setText(ui("Wi-Fi 재등록" if repair else "Wi-Fi 연결" if paired else "Wi-Fi 등록"))
        self.wifi_btn.setToolTip(
            ui("같은 네트워크에서 선택한 iPhone에 연결" if paired else "신뢰한 iPhone을 USB로 등록")
        )
        self.connect_btn.setEnabled(can_usb if idle else self.win.state == "loading")
        self.wifi_btn.setEnabled(allowed and (can_wifi if paired else can_usb))
        use_wifi = bool(phone and allowed and can_wifi and self.preferred_mode(phone) == "wifi")
        for action, primary in (
            (self.find_btn, suggest_usb),
            (self.pair_btn, not suggest_usb),
            (self.approve_pair, True),
            (self.connect_btn, idle and not use_wifi),
            (self.wifi_btn, use_wifi),
            (self.retry_btn, not can_usb),
        ):
            action.setProperty("primary", primary)
            action.style().unpolish(action)
            action.style().polish(action)

    def _confirm(self, dialog):
        """A nested event loop may process a Windows lock or another selection."""
        if not self.win.require_session_monitor():
            return False
        session = self.win.session_change
        generation = self.engine.generation
        self.confirming = True
        try:
            return (
                dialog.exec() == QDialog.DialogCode.Accepted
                and self.win.wts
                and session == self.win.session_change
                and generation == self.engine.generation
                and not self.win.closing
                and not self.win.isMinimized()
                and self.win.state == "pause"
                and not self.engine.enabled
            )
        finally:
            self.confirming = False

    def start_pairing(self):
        win = self.win
        if self.preparing:
            return
        if win.state != "pause" or self.confirming or win.closing or win.isMinimized() or self.engine.enabled:
            return
        if not win.require_session_monitor():
            return
        from iphonedesk.device import pairing

        try:
            sources = pairing.sources()
        except OSError:
            sources = []
        if not sources:
            self.show_hint(profile.NO_LAN)
            self.connection_choices()
            return
        steps = [
            "주변 기기에 이 PC가 최대 2분간 표시됩니다. 신뢰하는 네트워크에서만 시작하세요.",
            "등록하면 이 PC에서 iPhone 화면을 보고 조작할 수 있습니다.",
        ]
        network = None
        if len(sources) > 1:
            steps.append("iPhone과 같은 네트워크의 PC 주소를 선택하세요.")
            network = ChoiceBox()
            network.setAccessibleName(win.ui("PC의 네트워크 주소"))
            network.setPlaceholderText(win.ui("PC의 네트워크 주소"))
            network.addItems(sources)
            network.setCurrentIndex(-1)
            network.setMinimumHeight(36)
        dialog = DeskDialog(
            win,
            "무선 등록",
            steps,
            extra=network,
            accept="시작",
            details=[
                "iOS 27 이상과 개발자 모드가 필요합니다. 개발자 메뉴가 없으면 USB로 연결하세요.",
                "iPhone에 이 PC가 Mac으로 표시될 수 있습니다.",
                REVOKE_PAIRING,
                "처음 연결할 때 Apple 개발자 이미지를 내려받을 수 있습니다.",
            ],
        )
        if network is not None:
            dialog.approve.setEnabled(False)
            network.currentIndexChanged.connect(lambda index: dialog.approve.setEnabled(index >= 0))
        try:
            if not self._confirm(dialog):
                return
            source = network.currentText() if network is not None else sources[0]
            if source not in sources:
                return
        finally:
            dialog.deleteLater()
        win.status("loading", "무선 등록 준비 중…")
        self.engine.change(True, "pair", address=source)

    def clear_pairing(self):
        self.pair_generation = None
        self.pair_step = ""
        self.pair_value.clear()
        self.pair_value.hide()
        self.pair_name.clear()
        self.pair_name.hide()
        self.approve_pair.hide()

    def show_pairing(self, gen, step, value):
        if (
            not self.engine.current(gen)
            or self.engine.transport != "pair"
            or self.win.state != "loading"
            or self.win.closing
            or self.win.isMinimized()
            or step not in PAIR_STEPS
        ):
            return
        self.pair_generation = gen
        self.pair_step = step
        self.pair_value.setProperty("code", step == "code")
        self.pair_value.style().unpolish(self.pair_value)
        self.pair_value.style().polish(self.pair_value)
        self.pair_value.setText(value if step != "review" else "")
        self.pair_value.setVisible(step != "review")
        self.pair_name.setText(value if step == "review" else "")
        self.pair_name.setCursorPosition(0)
        self.pair_name.setVisible(step == "review")
        self.approve_pair.setEnabled(step == "review")
        self.show_hint(PAIR_STEPS[step][1])
        self.connection_choices()

    def approve_pairing(self):
        if (
            self.pair_step == "review"
            and self.win.state == "loading"
            and not self.win.isMinimized()
            and not self.win.closing
            and self.engine.current(self.pair_generation)
        ):
            self.approve_pair.setEnabled(False)
            self.engine.approve_pairing(self.pair_generation)

    def remember_pairing(self, gen, digest, name):
        if gen == self.engine.generation and not self.win.closing:
            self.clear_pairing()
            self.chosen = digest
            self.cache_name(digest, name)

    def confirm_device(self, mode, title, paragraphs, *, details=()):
        phone = self.selected_phone()
        if self.win.state != "pause" or not phone or self.confirming or self.win.closing:
            return
        if not (phone.wifi if mode == "forget" else phone.usb):
            return
        device = self.phones.selected_name()
        dialog = DeskDialog(
            self.win,
            title,
            paragraphs,
            device=device,
            details=details,
            accept={"register": "등록", "allow": "추가", "forget": "제거"}[mode],
            destructive=mode == "forget",
        )
        approved = self._confirm(dialog)
        dialog.deleteLater()
        if not approved or self.selected_phone() != phone:
            return
        if mode != "forget":
            self.win.toggle(mode)
            return
        from iphonedesk.device import wireless

        try:
            wireless.forget_wifi(phone.digest)
        except profile.NotReady as exc:
            self.show_hint(str(exc))
            return
        self.win.settings.remove("phones/" + phone.digest)
        self.win.settings.sync()
        self.phones.clear()
        self.notice = "이 PC에서 Wi-Fi 등록 정보를 지웠습니다."
        self.show_hint(self.notice)
        self.connection_choices()
        self.rescan_after_change()

    def edit_address(self):
        phone = self.selected_phone()
        if (
            self.win.state != "pause"
            or self.confirming
            or self.win.closing
            or self.win.isMinimized()
            or self.engine.enabled
            or not phone
            or not phone.allowed
            or not phone.wifi
        ):
            return
        from iphonedesk.device import wifi_address

        saved = wifi_address.read(phone.digest)
        paragraphs = [
            "iPhone 설정 → Wi-Fi → ⓘ에서 IPv4 주소를 확인하세요.",
            "등록한 iPhone이 응답하면 주소만 저장합니다.",
        ]
        if saved:
            paragraphs.append("저장한 주소를 지우려면 입력란을 비우세요.")
        dialog = DeskDialog(
            self.win,
            "IP 주소로 찾기",
            paragraphs,
            device=self.phones.selected_name(),
            address=saved or (phone.ip if wifi_address.private_address(phone.ip) else ""),
            saved=bool(saved),
            accept="저장",
        )
        approved = self._confirm(dialog)
        value = dialog.address.text().strip()
        dialog.deleteLater()
        current = self.selected_phone()
        if (
            not approved
            or not current
            or current.digest != phone.digest
            or not current.allowed
            or not current.wifi
            or (not value and not saved)
        ):
            return
        self.win.status("loading", "IP 주소 확인 중…")
        self.engine.change(True, "address", phone.digest, address=value)

    def forget_wifi(self):
        self.confirm_device(
            "forget",
            "Wi-Fi 목록에서 빼기",
            [
                "이 iPhone을 Wi-Fi 목록에서 제거할까요?",
                "이 앱에 저장한 Wi-Fi 키와 이름, 주소를 지웁니다. USB 연결과 iPhone의 페어링은 유지됩니다.",
            ],
            details=[REVOKE_PAIRING],
        )

    def usb_action(self):
        phone = self.selected_phone()
        if self.win.state == "pause" and phone and not phone.allowed:
            self.confirm_device(
                "allow",
                "iPhone 추가",
                [
                    "이 PC에서 이 iPhone에 연결하도록 허용할까요?",
                    "기존 기기는 유지됩니다. Wi-Fi는 따로 등록하세요.",
                ],
            )
        else:
            self.win.toggle("usb")

    def wifi_action(self):
        phone = self.selected_phone()
        if phone and phone.wifi and not phone.needs_pairing:
            self.win.toggle("wifi")
        else:
            self.register_wifi()

    def register_wifi(self):
        self.confirm_device(
            "register",
            "Wi-Fi 등록",
            [
                "USB를 빼도 이 PC의 페어링 권한은 유지됩니다.",
                "같은 네트워크에서 연결하면 iPhone 화면을 보고 조작할 수 있습니다.",
            ],
            details=["Wi-Fi 연결에도 개발자 모드가 필요합니다.", REVOKE_PAIRING],
        )

    def inspect_sessions(self):
        phone = self.selected_phone()
        if self.win.state == "pause" and phone and phone.available:
            self.win.toggle("check_" + self.preferred_mode(phone))

    def add_wifi_menu(self, menu):
        ui = self.win.ui
        phone = self.selected_phone()
        manage = menu.addMenu(ui("Wi-Fi 관리"))
        if phone and phone.allowed and phone.wifi:
            from iphonedesk.device import wifi_address

            if not phone.needs_pairing or wifi_address.read(phone.digest):
                manage.addAction(ui("IP 주소로 찾기…"), self.edit_address)
            if phone.usb:
                manage.addAction(ui("USB로 Wi-Fi 다시 등록"), self.register_wifi)
            manage.addAction(ui("Wi-Fi 목록에서 빼기"), self.forget_wifi)
            manage.addSeparator()
        manage.addAction(ui("케이블 없이 등록…"), self.start_pairing).setEnabled(not self.preparing)
