"""Windows keyboard, HID key mapping and confirmed IME composition."""

import ctypes
import sys
from collections import deque
from ctypes import wintypes

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QLineEdit, QSizePolicy

EDITOR_LIMIT = 12_000
K = Qt.Key
CTRL = Qt.KeyboardModifier.ControlModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
ALT = Qt.KeyboardModifier.AltModifier

USAGE = {
    K.Key_Return: 40,
    K.Key_Enter: 40,
    K.Key_Escape: 41,
    K.Key_Backspace: 42,
    K.Key_Tab: 43,
    K.Key_Space: 44,
    K.Key_Minus: 45,
    K.Key_Equal: 46,
    K.Key_BracketLeft: 47,
    K.Key_BracketRight: 48,
    K.Key_Backslash: 49,
    K.Key_Semicolon: 51,
    K.Key_Apostrophe: 52,
    K.Key_QuoteLeft: 53,
    K.Key_Comma: 54,
    K.Key_Period: 55,
    K.Key_Slash: 56,
    K.Key_CapsLock: 57,
    K.Key_Home: 74,
    K.Key_PageUp: 75,
    K.Key_Delete: 76,
    K.Key_End: 77,
    K.Key_PageDown: 78,
    K.Key_Right: 79,
    K.Key_Left: 80,
    K.Key_Down: 81,
    K.Key_Up: 82,
}
USAGE.update({ord(c): 4 + i for i, c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ")})
USAGE.update({ord(c): 30 + i for i, c in enumerate("1234567890")})
SHIFTED = dict(
    zip(
        '!@#$%^&*()_+{}|:"~<>?',
        list(range(30, 40)) + [45, 46, 47, 48, 49, 51, 52, 53, 54, 55, 56],
        strict=True,
    )
)


def ascii_usages(char):
    """The keys for one printable ASCII character as a buffer that can be overwritten, or None."""
    if char in SHIFTED:
        return bytearray((225, SHIFTED[char]))
    code = USAGE.get(ord(char.upper())) if char.isascii() and char.isprintable() else None
    if code is None:
        return None
    return bytearray((225, code) if char.isupper() else (code,))


def key_usages(key, mods, text):
    shift = bool(mods & SHIFT)
    code = USAGE.get(key)
    if text in SHIFTED:
        shift = True
        code = SHIFTED[text]
    if code is None:
        return ()
    # Windows Ctrl maps to Command for iOS editing shortcuts.
    return tuple(
        ([227] if mods & CTRL else []) + ([226] if mods & ALT else []) + ([225] if shift else []) + [code]
    )


def tab_usages(modifiers):
    return (225, USAGE[K.Key_Tab]) if modifiers & SHIFT else (USAGE[K.Key_Tab],)


def hangul_syllables(text):
    return bool(text) and all("가" <= character <= "힣" for character in text)


def finish_hangul(hwnd, expected, imm=None):
    """Ask the focused editor's IME to finish. Only Qt's commit event supplies text."""
    if not hwnd or not hangul_syllables(expected) or len(expected) > 64:
        return False
    if imm is None:
        if sys.platform != "win32":
            return False
        imm = ctypes.WinDLL("imm32")
        handle, window, dword = wintypes.HANDLE, wintypes.HWND, wintypes.DWORD
        imm.ImmGetContext.argtypes = [window]
        imm.ImmGetContext.restype = handle
        imm.ImmGetCompositionStringW.argtypes = [handle, dword, ctypes.c_void_p, dword]
        imm.ImmGetCompositionStringW.restype = wintypes.LONG
        imm.ImmNotifyIME.argtypes = [handle, dword, dword, dword]
        imm.ImmNotifyIME.restype = wintypes.BOOL
        imm.ImmReleaseContext.argtypes = [window, handle]
        imm.ImmReleaseContext.restype = wintypes.BOOL
    context = imm.ImmGetContext(hwnd)
    if not context:
        return False
    try:
        # Match the current composition exactly. An old timer cannot complete
        # a new or unrelated composition in the same top-level window.
        GCS_COMPSTR, NI_COMPOSITIONSTR, CPS_COMPLETE = 0x0008, 0x0015, 0x0001
        data = expected.encode("utf-16-le")
        if imm.ImmGetCompositionStringW(context, GCS_COMPSTR, None, 0) != len(data):
            return False
        buf = ctypes.create_string_buffer(len(data))
        size = imm.ImmGetCompositionStringW(context, GCS_COMPSTR, buf, len(data))
        if size != len(data) or buf.raw != data:
            return False
        return bool(imm.ImmNotifyIME(context, NI_COMPOSITIONSTR, CPS_COMPLETE, 0))
    finally:
        imm.ImmReleaseContext(hwnd, context)


class PCKeyboard(QLineEdit):
    """A real Qt editor gives Windows IME ownership of composition, including Hangul."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("PCKeyboard")
        self.waiting_commit = False
        self.composing = True
        self.update_labels()
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(36)
        self.setMaxLength(EDITOR_LIMIT)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.setAcceptDrops(False)
        self.preedit = ""
        self.sent = deque()
        self.paused = False
        self.waiting_release = False
        self.flushing = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.auto_send)
        self.textEdited.connect(self.schedule)

    def set_composing(self, enabled):
        """On the Lock Screen every key is meant for the passcode, which has no Hangul."""
        if self.composing != enabled:
            self.composing = enabled
            if self.hasFocus():
                QGuiApplication.inputMethod().update(Qt.InputMethodQuery.ImEnabled)

    def inputMethodQuery(self, query):
        if query == Qt.InputMethodQuery.ImEnabled and not self.composing:
            return False
        return super().inputMethodQuery(query)

    def update_labels(self):
        ui = self.win.ui
        self.setAccessibleName(ui("PC 키보드"))
        self.setPlaceholderText(ui("PC 한/영"))
        hint = ui("조합 중인 글자는 스페이스로 확정하거나 Esc로 취소하세요.")
        self.setAccessibleDescription(hint if self.waiting_commit else "")
        self.setToolTip(
            hint
            if self.waiting_commit
            else ui(
                "iPhone 입력란을 클릭하고 PC로 입력하세요.\n잠시 멈추면 붙여넣습니다. 긴 글은 Ctrl+K로 작성하세요."
            )
        )

    def reset(self):
        self.timer.stop()
        self.sent.clear()
        self.waiting_commit = False
        self.waiting_release = False
        self.preedit = ""
        self.paused = False
        if self.hasFocus():
            QGuiApplication.inputMethod().reset()
        self.setText("")
        self.update_labels()

    def schedule(self):
        if self.flushing or not self.win.engine.running or self.win.isMinimized():
            return
        self.timer.stop()
        self.waiting_release = False
        if not self.hasFocus() or self.paused:
            self.paused = bool(self.text() or self.preedit)
            return
        if self.preedit:
            # Give Windows time to combine Korean initials, vowels and finals.
            # Do not finalize an isolated jamo in the middle of a syllable.
            if hangul_syllables(self.preedit):
                self.timer.start(420)
            elif not any(0x1100 <= ord(ch) <= 0x11FF or 0x3130 <= ord(ch) <= 0x318F for ch in self.preedit):
                self.timer.start(850)
        elif text := self.text():
            # Batch quick runs of plain keys without shortening IME composition.
            self.timer.start(120 if text.isascii() else 180)

    def inputMethodEvent(self, ev):
        # A commit and the next pre-edit can be part of the same native event.
        waiting = self.waiting_commit
        self.preedit = ev.preeditString()
        if waiting:
            self.waiting_commit = False
            self.update_labels()
        super().inputMethodEvent(ev)
        self.win.update_composition()
        self.schedule()
        if waiting and ev.commitString() and not self.preedit and self.timer.isActive():
            # A native confirmation may arrive after the original flush returned.
            self.timer.start(0)

    def auto_send(self):
        if self.paused or self.win.isMinimized() or not self.hasFocus() or not self.win.engine.running:
            return
        # A tap selects the phone's input field on release. Keep the first
        # character local until that release is queued ahead of the paste.
        view = self.win.view
        if view.pressed and not view.edge_mode and not self.waiting_release:
            self.waiting_release = True
            self.timer.start(120)
            return
        if view.pressed or view.home_timer.isActive():
            # A long press or navigation gesture may change the target.
            self.timer.stop()
            self.paused = True
            self.win.toast("보류한 글이 있습니다. Enter로 입력하거나 Esc로 취소하세요.")
            return
        if self.sent or self.win.transferring:
            self.timer.start(40)
            return
        self.flush()

    def request_hangul_commit(self, syllables):
        if (
            not self.hasFocus()
            or not self.win.isActiveWindow()
            or self.win.isMinimized()
            or self.win.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
            or QApplication.platformName() != "windows"
        ):
            return
        handle = self.win.windowHandle()
        if handle is not None:
            try:
                finish_hangul(int(handle.winId()), syllables)
            except (OSError, AttributeError):
                pass  # Keep the pre-edit available for normal IME confirmation.

    def flush(self):
        if self.win.isMinimized():
            return False
        if not self.win.engine.running or self.paused or self.flushing:
            return True
        self.timer.stop()
        if self.preedit:
            self.flushing = True
            before = self.preedit
            try:
                QGuiApplication.inputMethod().commit()
                if self.preedit == before and hangul_syllables(before):
                    self.request_hangul_commit(before)
            finally:
                self.flushing = False
            if self.preedit:
                # A delayed IME must not cover the phone or send a partial word.
                self.waiting_commit = True
                self.update_labels()
                return False
            if self.paused or not self.hasFocus() or self.win.isMinimized() or not self.win.engine.running:
                return False
        text = self.text()
        if text:
            self.sent.append(text)
            self.setText("")
            self.win.engine.send("typing", text)
        return True

    def result(self, ok, message):
        if not self.sent:
            return
        text = self.sent.popleft()
        self.win.update_composition()
        if not ok and self.win.engine.running:
            # Keep the draft available but never replay ambiguous input.
            if not self.win.field.text() and not self.win.field.isReadOnly():
                self.win.field.setText(text)
                self.win.show_editor()
                self.win.field.selectAll()
            self.win.toast(message)

    def focusOutEvent(self, ev):
        super().focusOutEvent(ev)
        self.timer.stop()
        self.win.view.release()
        # Avoid a delayed paste into a new target after changing windows.
        if self.text() or self.preedit:
            self.paused = True

    def focusInEvent(self, ev):
        super().focusInEvent(ev)
        if self.paused and self.text():
            self.win.toast("보류한 글이 있습니다. Enter로 입력하거나 Esc로 취소하세요.")

    def event(self, ev):
        if ev.type() == QEvent.Type.KeyPress and ev.key() in (K.Key_Tab, K.Key_Backtab):
            if self.flush():
                self.win.engine.send("key", *tab_usages(ev.modifiers()))
            return True
        return super().event(ev)

    def _handle_shortcut(self, ev, k, mods):
        if (k == K.Key_V and mods in (CTRL, CTRL | SHIFT)) or (k == K.Key_Insert and mods == SHIFT):
            if not ev.isAutoRepeat():
                if k == K.Key_V and mods == (CTRL | SHIFT):
                    self.win.copy_only()
                else:
                    self.win.paste()
            return True
        if k in (K.Key_Hangul, K.Key_Hangul_Hanja):
            # Windows handles VK_HANGUL and candidate selection.
            ev.accept()
            return True
        return False

    def _cancel_composition(self):
        self.timer.stop()
        QGuiApplication.inputMethod().reset()
        self.preedit = ""
        self.waiting_commit = False
        self.update_labels()
        self.paused = False
        self.setText("")
        self.win.update_composition()

    def keyPressEvent(self, ev):
        if not self.win.engine.running or self.win.isMinimized():
            return
        k, mods = ev.key(), ev.modifiers()
        if self._handle_shortcut(ev, k, mods) or self.win.passcode.take(ev):
            return
        pending = bool(self.text() or self.preedit)
        if k == K.Key_Escape and pending:
            self._cancel_composition()
            return
        if k in (K.Key_Return, K.Key_Enter) and (pending or self.sent):
            self.paused = False
            self.flush()
            return
        if self.paused and pending:
            # A new target must never receive a draft from the previous one.
            if k not in (K.Key_Shift, K.Key_Control, K.Key_Alt, K.Key_Meta):
                self.win.toast("Enter로 보류한 글을 입력하거나 Esc로 취소하세요.")
            return
        if k == K.Key_Backspace and pending and not mods & (CTRL | ALT):
            super().keyPressEvent(ev)
            return
        if (
            not mods & (CTRL | ALT | Qt.KeyboardModifier.MetaModifier)
            and ev.text()
            and ev.text().isprintable()
        ):
            super().keyPressEvent(ev)
            return
        usages = key_usages(k, mods, ev.text())
        if usages:
            if self.flush():
                self.win.engine.send("key", *usages)
            return
        super().keyPressEvent(ev)
