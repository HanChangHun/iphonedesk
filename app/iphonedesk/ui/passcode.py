"""Offer to unlock the shared iPhone and take its passcode for one try at a time."""

import ctypes
import time

from PySide6.QtCore import QEvent, QObject, QRect, QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton

from iphonedesk.ui.keyboard import ALT, CTRL, K, ascii_usages
from iphonedesk.ui.style import icon
from iphonedesk.ui.widgets import DeskDialog, Sheet, button
from iphonedesk.unlock import FACE_ID, Passcode

UNLOCK = "암호로 잠금 해제"
BLOCKED = "iPhone에서 잠금을 푸세요"
HINT = "잠금 해제를 누르면 PC에서 암호를 입력할 수 있습니다."
# For a narrow bottom row. The tooltip and screen readers always get the full text.
SHORT = {UNLOCK: "잠금 해제", BLOCKED: "iPhone에서\n잠금 해제"}
UNLOCK_WIDTH, UNLOCK_HEIGHT = 236, 30
MAX_LENGTH = 64
MAX_FAILURES = 3
STAGES = {
    "wake": "화면을 켜는 중…",
    "open": "암호 화면을 여는 중…",
    "type": "암호를 입력하는 중…",
    "check": "잠금 해제를 확인하는 중…",
}
PRIVATE = "암호는 저장하지 않습니다."
REFUSED = "잠금이 풀리지 않았습니다. 암호를 확인하고 다시 입력하세요."
INTERRUPTED = "입력이 중간에 끊겼습니다. 처음부터 다시 입력하세요."
NOT_SENT = "암호를 보내지 못했습니다. 다시 시도하세요."
EXHAUSTED = "세 번 실패했습니다. iPhone에서 잠금을 푸세요."
NOT_ASCII = "영문, 숫자, 기호만 입력할 수 있습니다. 한/영 키를 확인하세요."
TOO_LONG = "암호는 64자까지 입력할 수 있습니다."
EXCLUDE_FROM_CAPTURE = 0x11


class PasscodeField(QLineEdit):
    """Without an input method, which could read or learn the text. Windows' own password fields do the same."""

    def keyPressEvent(self, event):
        # A second Space to wake the screen would be an invisible first character.
        if event.key() != K.Key_Space or self.text():
            super().keyPressEvent(event)

    def inputMethodQuery(self, query):
        queries = Qt.InputMethodQuery
        if query == queries.ImEnabled:
            return False
        if query in (queries.ImSurroundingText, queries.ImTextBeforeCursor, queries.ImTextAfterCursor):
            return ""
        return super().inputMethodQuery(query)


class PasscodeSheet(Sheet):
    """One masked field. It never holds a passcode longer than it takes to submit it."""

    def __init__(self, owner):
        win = owner.win
        self.ui = win.ui
        super().__init__(win, self.ui(UNLOCK))
        self.owner = owner
        self.passcode = None
        self.setWindowTitle(self.ui(UNLOCK))
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setFixedWidth(300)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.field = PasscodeField()
        self.field.setObjectName("passcode")
        self.field.setEchoMode(QLineEdit.EchoMode.Password)
        self.field.setInputMethodHints(
            Qt.InputMethodHint.ImhHiddenText
            | Qt.InputMethodHint.ImhSensitiveData
            | Qt.InputMethodHint.ImhNoPredictiveText
        )
        self.field.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        # One more than allowed, so that a longer one is refused instead of being cut and sent.
        self.field.setMaxLength(MAX_LENGTH + 1)
        self.field.setFixedHeight(42)
        self.field.setPlaceholderText(self.ui("iPhone 암호"))
        self.field.setAccessibleName(self.ui("iPhone 암호"))
        self.field.returnPressed.connect(self.submit)
        self.status = QLabel()
        self.status.setObjectName("passcodeStatus")
        self.status.setWordWrap(True)
        self.status.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.stack.addSpacing(16)
        for item, gap in ((self.field, 8), (self.status, 8)):
            line = QHBoxLayout()
            line.setContentsMargins(18, 0, 18, 0)
            line.addWidget(item)
            self.stack.addLayout(line)
            self.stack.addSpacing(gap)
        footer = QHBoxLayout()
        footer.setContentsMargins(18, 0, 18, 16)
        footer.setSpacing(8)
        footer.addStretch()
        self.cancel = QPushButton(self.ui("취소"))
        self.cancel.clicked.connect(self.reject)
        self.send = QPushButton(self.ui("잠금 해제"))
        self.send.setObjectName("approve")
        self.send.clicked.connect(self.submit)
        for control in (self.cancel, self.send):
            control.setAutoDefault(False)
            control.setCursor(Qt.CursorShape.PointingHandCursor)
            footer.addWidget(control)
        self.stack.addLayout(footer)
        self.field.setFocus()
        self.show_status(PRIVATE)

    @property
    def working(self):
        return self.passcode is not None

    def submit(self):
        text = self.field.text()
        self.clear()
        if not text or self.working or not self.send.isEnabled():
            return
        if len(text) > MAX_LENGTH:
            self.show_status(TOO_LONG, failed=True)
            return
        keys = [ascii_usages(char) for char in text]
        # iOS submits 4 and 6 digits by itself. Return would then reach the unlocked iPhone.
        enter = not (text.isdigit() and len(text) in (4, 6))
        del text
        if None in keys:
            Passcode("", [key for key in keys if key], enter=enter).wipe()
            self.show_status(NOT_ASCII, failed=True)
            return
        self.passcode = Passcode(self.owner.target, keys, enter=enter)
        # Otherwise Qt hands the focus, and a stray Space, to the Cancel button.
        self.setFocus()
        self.set_editable(False)
        self.show_status(STAGES["wake"])
        self.owner.engine.unlock(self.passcode)

    def settle(self, message, *, retry):
        """Show how a failed try ended and get ready for the next one."""
        self.passcode = None
        self.set_editable(retry)
        self.show_status(message, failed=True)
        if retry:
            self.field.setFocus()
        else:
            self.cancel.setText(self.ui("닫기"))
            self.cancel.setDefault(True)
            self.cancel.setFocus()

    def set_editable(self, enabled):
        self.field.setEnabled(enabled)
        self.send.setEnabled(enabled)

    def show_status(self, message, *, failed=False):
        text = self.ui(message)
        self.status.setText(text)
        self.status.setAccessibleName(text)
        self.status.setProperty("failed", failed)
        self.status.style().polish(self.status)
        self.status.ensurePolished()
        # Two lines at most. Keep the field and buttons still while the text changes.
        self.status.setFixedHeight(2 * self.status.fontMetrics().lineSpacing() + 2)

    def clear(self):
        # setText also drops the undo history, unlike clear().
        self.field.setText("")

    def done(self, result):
        self.clear()
        if self.passcode is not None:
            self.passcode.cancel()
            self.passcode = None
        super().done(result)

    def showEvent(self, event):
        super().showEvent(event)
        if QApplication.platformName() == "windows":
            hide_from_capture(int(self.winId()))


def hide_from_capture(hwnd):
    """Keep the sheet out of screenshots and screen recordings, even its number of dots."""
    ctypes.windll.user32.SetWindowDisplayAffinity(ctypes.c_void_p(hwnd), EXCLUDE_FROM_CAPTURE)


class PasscodeUnlock(QObject):
    """The offer in the window, the permission of each iPhone and its failed tries."""

    def __init__(self, win):
        super().__init__(win)
        self.win, self.engine = win, win.engine
        self.sheet = None
        self.closed_at = 0.0
        self.offer = ""
        self._build()
        self.engine.unlock_changed.connect(self.changed)
        self.engine.passcode_shown.connect(self.shown)

    def _build(self):
        """Take the place of the buttons beside Home, which do nothing on the Lock Screen."""
        w = self.win
        area = w.navigation.parentWidget()
        self.unlock_btn = QPushButton(area)
        self.unlock_btn.setObjectName("unlock")
        self.icon = icon("unlock", "#d6b9ff")
        self.unlock_btn.setIconSize(QSize(15, 15))
        self.unlock_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.unlock_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.unlock_btn.clicked.connect(self.start)
        self.unlock_btn.hide()
        for widget in (area, w.navigation):
            widget.installEventFilter(self)
        # With no navigation row, take the place of the record button. The Lock Screen can't be recorded.
        self.side_btn = button("unlock", UNLOCK, self.start, color="#d6b9ff")
        self.side_btn.setObjectName("sideUnlock")
        self.side_btn.setFixedSize(38, 38)
        self.side_btn.setIconSize(QSize(22, 22))
        self.side_btn.hide()
        tools = w.sidebar.layout()
        tools.insertWidget(tools.indexOf(w.record_btn) + 1, self.side_btn, 0, Qt.AlignmentFlag.AlignHCenter)

    def update_labels(self):
        ready = self.offer != "blocked"
        text = self.win.ui(UNLOCK if ready else BLOCKED)
        for control in (self.unlock_btn, self.side_btn):
            control.setToolTip(text)
            control.setAccessibleName(text)
            control.setEnabled(ready)
        self.place()

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.LayoutRequest):
            self.place()
        return super().eventFilter(obj, event)

    def show_row(self, shown):
        self.unlock_btn.setVisible(shown)
        self.place()

    def place(self):
        """Leave Home and the shorter side of the row still, and cover the other side."""
        w, area = self.win, self.unlock_btn.parentWidget()
        shown = not self.unlock_btn.isHidden()
        for box in (area, w.navigation):
            # This runs before the layout has followed a resize.
            box.layout().setGeometry(box.rect())
        spots = {
            w.bottom_buttons[key]: w.bottom_buttons[key].geometry().translated(w.navigation.pos())
            for key in w.bottom_order
            if key != "hidden"
        }
        left, right = 8, area.width() - 8
        width = min(UNLOCK_WIDTH, right - left)
        home = spots.pop(w.home_btn, None)
        if home is None:
            left = (area.width() - width) // 2
        elif right - home.right() >= home.left() - left:
            left = home.right() + 9
            width = min(width, right - left)
        else:
            width = min(width, home.left() - 8 - left)
            left = home.left() - 8 - width
        # The buttons in this space do nothing on the Lock Screen, so none may show beside the smaller one.
        space = QRect(left, 0, width, area.height())
        for control, place in spots.items():
            free = w.navigation.isEnabled() and not place.intersects(space.adjusted(-4, 0, 4, 0))
            control.setVisible(not shown or free)
        text = UNLOCK if self.offer != "blocked" else BLOCKED
        compact = width < 92
        padding = "padding:0 2px;font-size:11px;" if compact else ""
        if self.unlock_btn.styleSheet() != padding:
            self.unlock_btn.setStyleSheet(padding)
        self.unlock_btn.setIcon(self.icon)
        self.unlock_btn.setText(" " + w.ui(text))
        # The full text only with room to spare, or the button looks bigger than Home.
        if self.unlock_btn.sizeHint().width() + 40 > width:
            self.unlock_btn.setText(w.ui(SHORT[text]))
            if text == BLOCKED or self.unlock_btn.sizeHint().width() > width:
                self.unlock_btn.setIcon(QIcon())
        height = UNLOCK_HEIGHT + 6 * self.unlock_btn.text().count("\n")
        spot = QRect(0, 0, min(width, self.unlock_btn.sizeHint().width()), height)
        spot.moveCenter(space.center())
        self.unlock_btn.setGeometry(spot)
        self.unlock_btn.raise_()

    @property
    def target(self):
        return self.engine.target or ""

    @property
    def allowed(self):
        key = "passcodeUnlock/" + self.target
        return bool(self.target) and self.win.settings.value(key, False, type=bool) is True

    def failures(self, target):
        return self.win.settings.value("passcodeFailures/" + target, 0, type=int) or 0

    def set_failures(self, target, count):
        # Kept across restarts, because the iPhone counts them too and may even erase itself.
        key, settings = "passcodeFailures/" + target, self.win.settings
        if count:
            settings.setValue(key, count)
        else:
            settings.remove(key)
        settings.sync()

    def state(self):
        w = self.win
        if w.state != "live" or w.closing or not self.target or not self.engine.can_unlock():
            return ""
        return "blocked" if self.failures(self.target) >= MAX_FAILURES else "ready"

    def sync(self):
        """Follow the Lock Screen on each tick of the window."""
        queue = self.engine.inputs
        if queue is not None and self.target and queue.mirror.cover.unlocked:
            if self.failures(self.target):
                self.set_failures(self.target, 0)
            self.close()
        if self.sheet is not None and self.sheet.working:
            # The display goes off and on during a try. Keep the row still.
            return
        offer = self.state()
        if offer != self.offer:
            self.set_offer(offer)
            self.update_labels()
            self.win.update_controls()
        # The lock monitor may be reconnecting, which says nothing about the iPhone.
        if not offer and not (queue is not None and queue.mirror.cover.visible is None):
            self.close()

    def set_offer(self, offer):
        self.offer = offer
        self.win.pc.set_composing(not offer)

    def start(self):
        if self.sheet is not None or self.state() != "ready":
            return
        if not self.allowed and not self.ask():
            return
        # The iPhone may have been unlocked while the question was open.
        if self.sheet is not None or self.state() != "ready":
            return
        self.win.close_menu()
        self.sheet = PasscodeSheet(self)
        self.sheet.finished.connect(self.closed)
        self.sheet.open()

    @property
    def writing(self):
        """Whether the user is in the middle of another text. An empty chat box often keeps the cursor."""
        focus = self.win.focusWidget()
        if isinstance(focus, QPlainTextEdit):
            return bool(focus.toPlainText())
        return isinstance(focus, QLineEdit) and focus is not self.win.pc and bool(focus.text())

    def shown(self, generation):
        """The iPhone shows its passcode screen, but its keypad is not part of the shared picture."""
        if generation != self.engine.generation or self.state() != "ready" or self.sheet is not None:
            return
        # The swipe came before the sheet that the user has just closed.
        if time.monotonic() - self.closed_at < FACE_ID:
            return
        if not self.allowed or self.writing:
            self.win.toast(HINT)
        elif self.win.isActiveWindow() and QApplication.activePopupWidget() is None:
            self.start()

    def take(self, event):
        """Keys typed on the Lock Screen are the passcode. Keep them out of the visible PC keyboard line."""
        text, state = event.text(), self.state()
        if state and event.key() in (K.Key_Hangul, K.Key_Hangul_Hanja):
            return True
        other = CTRL | ALT | Qt.KeyboardModifier.MetaModifier
        if not state or event.modifiers() & other or not text or not text.isprintable():
            return False
        if state == "ready" and self.allowed:
            self.start()
            if self.sheet.field.isEnabled():
                # Space only asks for the sheet, as on other lock screens.
                self.sheet.field.insert(text.strip())
        else:
            self.win.toast(BLOCKED if state == "blocked" else HINT)
        return True

    def ask(self):
        w = self.win
        session, target = w.session_change, self.target
        accepted = DeskDialog(
            w,
            "이 iPhone의 암호를 PC에서 입력할까요?",
            [
                "허용하면 이 PC를 쓰는 사람이 여기에 암호를 입력해 iPhone의 잠금을 풀 수 있습니다.",
                "암호는 저장하지 않습니다. 설정에서 끌 수 있습니다.",
            ],
            accept="허용",
        ).ask()
        if (
            not accepted
            or w.closing
            or w.isMinimized()
            or w.state != "live"
            or self.engine.view_only
            or session != w.session_change
            or not target
            or target != self.target
        ):
            return False
        self._save(True)
        return True

    def set_allowed(self, enabled):
        if enabled:
            self.ask()
        else:
            self._save(False)
            self.close()

    def _save(self, enabled):
        self.win.settings.setValue("passcodeUnlock/" + self.target, enabled)
        self.win.settings.sync()

    def changed(self, passcode, stage):
        """Count the try even if its sheet is gone, but show it only in the sheet that sent it."""
        if stage == "unlocked":
            self.set_failures(passcode.target, 0)
        elif stage not in STAGES and passcode.sent:
            self.set_failures(passcode.target, self.failures(passcode.target) + 1)
        sheet = self.sheet
        if sheet is None or sheet.passcode is not passcode:
            return
        if stage in STAGES:
            sheet.show_status(STAGES[stage])
        elif stage == "unlocked":
            self.close()
        elif self.failures(self.target) >= MAX_FAILURES:
            sheet.settle(EXHAUSTED, retry=False)
        else:
            message = REFUSED if stage == "refused" else INTERRUPTED if passcode.sent else NOT_SENT
            sheet.settle(message, retry=True)

    def close(self):
        """Close the sheet for the user, who may be in the middle of typing."""
        sheet = self.sheet
        if sheet is None:
            return
        typing = sheet.field.isEnabled()
        sheet.reject()
        if typing:
            # The rest of the passcode must not reach an app, the chat or an editor. The window itself
            # takes no text until the next click.
            self.win.setFocus()

    def closed(self):
        sheet, self.sheet = self.sheet, None
        self.closed_at = time.monotonic()
        if sheet is not None:
            sheet.deleteLater()
        w = self.win
        # Only the message box. Qt moves the focus to some other chat control when the iPhone sleeps.
        chatting = w.chat is not None and w.focusWidget() is w.chat.editor
        if w.state == "live" and not w.closing and not chatting:
            w.view.setFocus()
