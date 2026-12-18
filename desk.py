"""Windows desktop client for the paired iPhone. Run with .venv/Scripts/pythonw.exe."""

import ctypes
import html
import logging
import sys
import time
from collections import deque
from contextlib import ExitStack
from ctypes import wintypes
from itertools import pairwise

from av.error import FFmpegError
from PySide6.QtCore import (
    QBuffer,
    QByteArray,
    QEvent,
    QIODevice,
    QPointF,
    QRectF,
    QSettings,
    QSize,
    Qt,
    QTimer,
)
from PySide6.QtGui import (
    QActionGroup,
    QColor,
    QFont,
    QGuiApplication,
    QIcon,
    QImage,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

import phone_clipboard
import taskbar
import updates
import wifi_address
import wireless
from engine import READY, STOP_UNCONFIRMED, Engine
from language import Language
from link import NotReady, hid
from picture import Picture, fit, output_size, scale_rgb
from support import ROOT, STATE, VERSION

C = "#c19afb"
SUBTLE = "#cec5df"
FG = "#e6e9ef"
BG = "#17151f"
K = Qt.Key
CTRL = Qt.KeyboardModifier.ControlModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
ALT = Qt.KeyboardModifier.AltModifier
LEFT = Qt.MouseButton.LeftButton
RIGHT = Qt.MouseButton.RightButton
MIDDLE = Qt.MouseButton.MiddleButton
REDISCOVERY_MS = (2000, 5000, 10000, 20000)


def icon(symbol, color=FG):
    if symbol == "logo":
        return QIcon(str(ROOT / "iPhoneDesk.ico"))
    canvas = QPixmap(80, 80)
    canvas.fill(Qt.GlobalColor.transparent)
    p = QPainter(canvas)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(80 / 24, 80 / 24)
    p.setPen(
        QPen(QColor(color), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    )

    def line(*points):
        for a, b in pairwise(points):
            p.drawLine(QPointF(*a), QPointF(*b))

    def box(x, y, w, h, r=2):
        p.drawRoundedRect(QRectF(x, y, w, h), r, r)

    if symbol == "home":
        line(
            (3, 10.5), (12, 3), (21, 10.5), (21, 20), (15, 20), (15, 14), (9, 14), (9, 20), (3, 20), (3, 10.5)
        )
    elif symbol == "back":
        line((15, 4), (7, 12), (15, 20))
    elif symbol == "apps":
        box(7, 3, 10, 18, 2.4)
        line((3, 6), (3, 18))
        line((21, 6), (21, 18))
    elif symbol == "text":
        box(1.5, 5, 21, 14, 2.6)
        for y in [9, 12.3]:
            for x in [5.8, 10, 14.1, 18.3]:
                p.drawPoint(QPointF(x, y))
        line((8.5, 15.8), (15.5, 15.8))
    elif symbol == "phone":
        box(5.5, 2, 13, 20, 3.5)
        line((10, 5), (14, 5))
        line((10, 19), (14, 19))
    elif symbol == "refresh":
        p.drawArc(QRectF(4, 4, 16, 16), 92 * 16, 304 * 16)
        line((18.5, 3), (18.5, 8), (13.5, 8))
    elif symbol == "wifi":
        for radius in (5, 9, 13):
            p.drawArc(QRectF(12 - radius, 19 - radius, 2 * radius, 2 * radius), 43 * 16, 94 * 16)
        p.drawEllipse(QPointF(12, 19), 0.65, 0.65)
    elif symbol == "usb":
        box(5.5, 9, 13, 9, 2.5)
        line((8, 9), (8, 3), (16, 3), (16, 9))
        line((10.5, 5.5), (10.5, 6.3))
        line((13.5, 5.5), (13.5, 6.3))
        line((12, 18), (12, 22))
    elif symbol == "bell":
        bell = QPainterPath(QPointF(12, 3))
        bell.cubicTo(8.1, 3, 5.6, 5.9, 5.6, 10)
        bell.cubicTo(5.6, 14.4, 3.5, 14.9, 3.5, 16.3)
        bell.quadTo(3.5, 17.4, 5.2, 17.4)
        bell.lineTo(18.8, 17.4)
        bell.quadTo(20.5, 17.4, 20.5, 16.3)
        bell.cubicTo(20.5, 14.9, 18.4, 14.4, 18.4, 10)
        bell.cubicTo(18.4, 5.9, 15.9, 3, 12, 3)
        bell.closeSubpath()
        p.drawPath(bell)
        p.drawArc(QRectF(9.5, 16.4, 5, 5), 213 * 16, 114 * 16)
    elif symbol in ("full", "exitfull"):
        for sx in (-1, 1):
            for sy in (-1, 1):
                d, length = (8, -5.4) if symbol == "full" else (3, 5.4)
                x, y = 12 + sx * d, 12 + sy * d
                line((x + sx * length, y), (x, y), (x, y + sy * length))
    elif symbol == "minimize":
        line((5, 12), (19, 12))
    elif symbol == "maximize":
        box(5, 5, 14, 14, 2.0)
    elif symbol == "restore":
        box(4, 8, 12, 12, 1.6)
        line((8, 7), (8, 5), (9, 4), (19, 4), (20, 5), (20, 15), (19, 16), (17, 16))
    elif symbol == "close":
        line((5.5, 5.5), (18.5, 18.5))
        line((18.5, 5.5), (5.5, 18.5))
    elif symbol == "pin":
        line((8, 4), (20, 4), (17.5, 7), (17.5, 11), (21, 15), (7, 15), (10.5, 11), (10.5, 7), (8, 4))
        line((14, 15), (14, 21))
    elif symbol == "more":
        for x in [5, 12, 19]:
            p.drawEllipse(QPointF(x, 12), 0.65, 0.65)
    elif symbol == "enter":
        line((19, 5), (19, 14), (4, 14))
        line((9, 9), (4, 14), (9, 19))
    p.end()
    return QIcon(canvas)


def button(symbol, tip, fn, wide=False, color=FG):
    b = QPushButton()
    b.setProperty("sourceTip", tip)
    b.setToolTip(tip)
    b.setAccessibleName(tip.split("  ")[0])
    b.setIcon(icon(symbol, color))
    b.setIconSize(QSize(22, 22) if wide else QSize(19, 19))
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.clicked.connect(fn)
    b.setFixedSize(QSize(48, 36) if wide else QSize(34, 32))
    return b


def row(parent, margins=(0, 0, 0, 0), gap=4):
    r = QHBoxLayout(parent)
    r.setContentsMargins(*margins)
    r.setSpacing(gap)
    return r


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
    zip('!@#$%^&*()_+{}|:"~<>?', list(range(30, 40)) + [45, 46, 47, 48, 49, 51, 52, 53, 54, 55, 56])
)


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


def pc_content(mime):
    """Return text or PNG bytes only on an explicit paste or copy command."""
    if mime is None:
        return None
    if mime.hasText() and mime.text():
        return mime.text().replace("\r\n", "\n").replace("\r", "\n")
    if mime.hasImage():
        img = mime.imageData()
        if isinstance(img, QPixmap):
            img = img.toImage()
        if not isinstance(img, QImage) or img.isNull():
            raise ValueError("이미지를 읽을 수 없습니다.")
        if img.width() * img.height() > 24000000:
            raise ValueError("이미지가 너무 큽니다. 화면 일부를 복사해 주세요.")
        data = QByteArray()
        buf = QBuffer(data)
        if not buf.open(QIODevice.OpenModeFlag.WriteOnly) or not img.save(buf, "PNG"):
            raise ValueError("PNG로 변환할 수 없습니다.")
        buf.close()
        if len(data) > 8 * 1024 * 1024:
            raise ValueError("PNG 이미지가 8 MB를 넘습니다.")
        return bytes(data)
    return None


class TitleBar(QWidget):
    """A single compact caption row. Windows handles dragging and snapping."""

    def __init__(self, win):
        super().__init__(win)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setObjectName("caption")
        self.setFixedHeight(44)

    def mousePressEvent(self, ev):
        win = self.window()
        if ev.button() == LEFT and not win.isFullScreen() and win.windowHandle():
            win.windowHandle().startSystemMove()
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseDoubleClickEvent(self, ev):
        if ev.button() == LEFT and hasattr(self.window(), "toggle_maximized"):
            self.window().toggle_maximized()
            ev.accept()
            return
        super().mouseDoubleClickEvent(ev)


class DeskDialog(QDialog):
    """Use the app palette even when Windows' default dialog background is light."""

    def __init__(
        self, parent, title, paragraphs, *, device="", accept="", shortcuts=(), address=None, saved=False
    ):
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        ui = parent.ui
        title = ui(title)
        self.setWindowTitle(title)
        screen = parent.screen().availableGeometry()
        self.setFixedWidth(min(422, max(280, screen.width() - 20)))
        outside = QVBoxLayout(self)
        outside.setContentsMargins(0, 0, 0, 0)
        sheet = QWidget()
        sheet.setObjectName("sheet")
        outside.addWidget(sheet)
        stack = QVBoxLayout(sheet)
        stack.setContentsMargins(1, 1, 1, 1)
        stack.setSpacing(0)
        bar = TitleBar(self)
        bar.setObjectName("sheetBar")
        bar.setFixedHeight(48)
        header = row(bar, (16, 6, 8, 6), 9)
        logo = QLabel()
        logo.setPixmap(icon("logo").pixmap(QSize(24, 24)))
        header.addWidget(logo)
        heading = QLabel(title)
        heading.setObjectName("sheetTitle")
        for label in (heading, logo):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        header.addWidget(heading, 1)
        close = button("close", ui("닫기"), self.reject)
        close.setAutoDefault(False)
        header.addWidget(close)
        stack.addWidget(bar)

        area = QScrollArea(sheet)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setObjectName("sheetScroll")
        contents = QWidget()
        contents.setObjectName("sheetBody")
        contents.setFixedWidth(self.width() - 12)
        body = QVBoxLayout(contents)
        body.setContentsMargins(19, 16, 9, 10)
        body.setSpacing(11)
        if device:
            name = QLabel()
            name.setObjectName("phoneName")
            name.setTextFormat(Qt.TextFormat.PlainText)
            name.setText(device)
            name.setWordWrap(True)
            name.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            body.addWidget(name)
        for command, binding in shortcuts:
            line = QHBoxLayout()
            label = QLabel(ui(command))
            label.setWordWrap(True)
            line.addWidget(label, 1)
            key = QLabel(ui(binding))
            key.setObjectName("binding")
            key.setMinimumWidth(key.sizeHint().width())
            line.addWidget(key)
            body.addLayout(line)
        for text in paragraphs:
            copy = QLabel()
            copy.setTextFormat(Qt.TextFormat.PlainText)
            copy.setText(ui(text))
            copy.setWordWrap(True)
            copy.setObjectName("description")
            body.addWidget(copy)
        if address is not None:
            self.address = QLineEdit(address)
            self.address.setAccessibleName(ui("iPhone의 IPv4 주소"))
            self.address.setPlaceholderText("IPv4" if saved else "192.168.1.25")
            self.address.setClearButtonEnabled(True)
            self.address.setMinimumHeight(38)
            body.addWidget(self.address)
        area.setWidget(contents)
        contents.ensurePolished()
        body.activate()
        # Measure wrapped labels at the final width. Only the viewport has a screen-height limit.
        contents.setFixedHeight(max(body.minimumSize().height(), body.totalHeightForWidth(contents.width())))
        area.setFixedHeight(min(contents.height(), max(88, screen.height() - 150)))
        stack.addWidget(area)

        footer = QHBoxLayout()
        footer.setContentsMargins(17, 8, 17, 16)
        footer.setSpacing(8)
        footer.addStretch()
        cancel = QPushButton(ui("취소" if accept else "확인"))
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        if accept:
            self.approve = QPushButton(ui(accept))
            self.approve.setObjectName("approve")
            self.approve.setAutoDefault(False)
            self.approve.clicked.connect(self.accept)
            footer.addWidget(self.approve)
        if address is None:
            cancel.setDefault(True)
            cancel.setFocus()
        else:

            def update_action(value):
                # Clearing requires an explicit click. Enter must never erase the preference.
                removing = saved and not value.strip()
                self.approve.setText(ui("저장 주소 지우기" if removing else accept))
                self.approve.setEnabled(removing or bool(wifi_address.private_address(value.strip())))

            cancel.setAutoDefault(False)
            self.address.textChanged.connect(update_action)
            update_action(address)
            self.address.setFocus()
            self.address.selectAll()
        stack.addLayout(footer)
        self.adjustSize()


def border_hit(x, y, width, height, edge):
    """WM_NCHITTEST result at the outer resize border, in physical pixels."""
    if not (0 <= x < width and 0 <= y < height):
        return None
    # Extend the diagonal target along both edges, leaving the caption
    # buttons and the rest of the client area available for normal clicks.
    dx, dy = min(x, width - 1 - x), min(y, height - 1 - y)
    reach = 3 * edge
    if min(dx, dy) >= edge and dx + dy >= reach:
        return None
    col = 0 if x < reach else 2 if x >= width - reach else 1
    row_id = 0 if y < reach else 2 if y >= height - reach else 1
    return ((13, 12, 14), (10, None, 11), (16, 15, 17))[row_id][col]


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
        self.update_labels()
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(36)
        self.setMaxLength(12000)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.setAcceptDrops(False)
        self.preedit = ""
        self.sent = deque()
        self.paused = False
        self.flushing = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.auto_send)
        self.textEdited.connect(self.schedule)
        win.engine.typed.connect(self.result)

    def update_labels(self):
        ui = self.win.ui
        self.setAccessibleName(ui("PC 키보드"))
        self.setPlaceholderText(ui("PC 한/영"))
        hint = ui("Windows에서 조합 중입니다. 스페이스로 확정하거나 Esc로 취소하세요.")
        self.setAccessibleDescription(hint if self.waiting_commit else "")
        self.setToolTip(
            hint
            if self.waiting_commit
            else ui(
                "iPhone 입력란을 클릭한 뒤 PC 한/영 키로 입력하세요.\n"
                "글자가 완성되면 자동으로 붙여넣습니다. 길게 작성하려면 Ctrl+K를 누르세요."
            )
        )

    def reset(self):
        self.timer.stop()
        self.sent.clear()
        self.waiting_commit = False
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
        elif self.text():
            self.timer.start(180)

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
        # Keep new text editable while the phone is handling the last paste.
        # Explicit navigation still flushes before the click or cursor key.
        if self.sent or self.win.transferring:
            self.timer.start(100)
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
                self.win.engine.send("key", *([225, 43] if ev.modifiers() & SHIFT else [43]))
            return True
        return super().event(ev)

    def keyPressEvent(self, ev):
        if not self.win.engine.running or self.win.isMinimized():
            return
        k, mods = ev.key(), ev.modifiers()
        if k == K.Key_V and mods in (CTRL, CTRL | SHIFT):
            if not ev.isAutoRepeat():
                if mods == CTRL:
                    self.win.paste()
                else:
                    self.win.copy_only()
            return
        if k == K.Key_Insert and mods == SHIFT:
            if not ev.isAutoRepeat():
                self.win.paste()
            return
        if k in (K.Key_Hangul, K.Key_Hangul_Hanja):
            # Windows handles VK_HANGUL and candidate selection.
            ev.accept()
            return
        pending = bool(self.text() or self.preedit)
        if k == K.Key_Escape and pending:
            self.timer.stop()
            QGuiApplication.inputMethod().reset()
            self.preedit = ""
            self.waiting_commit = False
            self.update_labels()
            self.paused = False
            self.setText("")
            self.win.update_composition()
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


class Screen(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.engine = win.engine
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.history = None
        self.original = None
        self.engine.viewport = ((0, 0), 0)
        self.rect_on_screen = QRectF()
        self.pressed = False
        self.pos = None
        self.edge_origin = None
        self.edge_anchor = None
        self.edge_rest = QTimer(self)
        self.edge_rest.setSingleShot(True)
        self.edge_rest.setInterval(170)
        self.edge_rest.timeout.connect(self.arm_switcher)
        self.edge_mode = ""
        self.turn = 0
        self.setCursor(Qt.CursorShape.ArrowCursor)

    def lost(self):
        self.clear_edge()
        self.pressed = False
        self.history = self.original = None
        self.rect_on_screen = QRectF()
        self.update()

    def frame(self, data):
        video, w, h, rotation = data
        self.original = video.original if isinstance(video, Picture) else None
        self.set_image(video.rgb if isinstance(video, Picture) else video, w, h, rotation)
        self.update()

    def set_image(self, video, w, h, rotation):
        plane = video.planes[0]
        img = QImage(
            memoryview(plane), video.width, video.height, plane.line_size, QImage.Format.Format_RGB32
        )
        self.history = (img, video, w, h, rotation)

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#09090d"))
        dpr = self.devicePixelRatioF()
        box = (round(self.width() * dpr), round(self.height() * dpr))
        self.engine.viewport = box, self.win.offset
        if self.history and min(box) > 0:
            img, _keep, w, h, rotation = self.history
            self.turn = (rotation + self.win.offset) % 360
            tw, th = fit(w, h, box, self.turn)
            if self.original is not None:
                wanted = output_size(w, h, box, self.turn)
                if (img.width(), img.height()) != wanted:
                    # A resize, monitor move or manual rotation can happen with no
                    # new packets. Always refit the native frame, never a thumbnail.
                    try:
                        new_image = scale_rgb(self.original, wanted)
                    except (FFmpegError, ValueError, MemoryError):
                        pass  # Paint the previous image while waiting for the worker.
                    else:
                        self.set_image(new_image, w, h, rotation)
                        img = self.history[0]
            sw, sh = (th, tw) if self.turn % 180 else (tw, th)
            x, y = (box[0] - sw) // 2, (box[1] - sh) // 2
            cx, cy = (x + sw / 2) / dpr, (y + sh / 2) / dpr
            # Keep touch mapping in continuous phone coordinates. Only the
            # raster is rounded to physical pixels, never the aspect ratio.
            aw, ah = (h, w) if self.turn % 180 else (w, h)
            ratio = min(self.width() / aw, self.height() / ah)
            ww, hh = aw * ratio, ah * ratio
            self.rect_on_screen = QRectF(cx - ww / 2, cy - hh / 2, ww, hh)
            # Do not filter a second time when the worker already supplied one
            # image pixel per physical display pixel.
            p.setRenderHint(
                QPainter.RenderHint.SmoothPixmapTransform, (img.width(), img.height()) != (tw, th)
            )
            p.translate(cx, cy)
            p.rotate(self.turn)
            p.drawImage(QRectF(-tw / (2 * dpr), -th / (2 * dpr), tw / dpr, th / dpr), img)
            if self.edge_mode:
                p.resetTransform()
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                label = {"pending": "위로 밀기", "home": "홈", "switcher": "앱 전환기", "cancel": "취소"}[
                    self.edge_mode
                ]
                label = self.win.ui(label)
                width = max(104, p.fontMetrics().horizontalAdvance(label) + 24)
                badge = QRectF(cx - width / 2, self.rect_on_screen.bottom() - 69, width, 35)
                p.setBrush(QColor("#251e36"))
                p.setPen(QPen(QColor(C), 1.3))
                p.drawRoundedRect(badge, 16, 16)
                p.drawText(badge, Qt.AlignmentFlag.AlignCenter, label)
        p.end()

    def norm(self, pos):
        r = self.rect_on_screen
        return (
            max(0.0, min(1.0, (pos.x() - r.x()) / max(1.0, r.width()))),
            max(0.0, min(1.0, (pos.y() - r.y()) / max(1.0, r.height()))),
        )

    def local(self, pos):
        return hid(*self.norm(pos), self.turn)

    def clear_edge(self):
        self.edge_rest.stop()
        self.edge_origin = self.edge_anchor = None
        self.edge_mode = ""
        self.update()

    def arm_switcher(self):
        if self.pressed and self.edge_mode == "home":
            self.edge_mode = "switcher"
            self.update()

    def track_edge(self, pos):
        r = self.rect_on_screen
        dx, dy = pos.x() - self.edge_origin.x(), self.edge_origin.y() - pos.y()
        threshold = min(85.0, max(38.0, r.height() * 0.105))
        if self.edge_mode == "pending" and abs(dx) > 10 and abs(dx) > max(0, dy) * 1.45:
            # Preserve horizontal swipes along the home indicator.
            self.engine.send("down", self.local(self.edge_origin))
            self.clear_edge()
            return
        if dy >= threshold and abs(dx) < max(r.width() * 0.30, dy):
            if self.edge_mode not in ("home", "switcher"):
                self.edge_mode = "home"
                self.edge_anchor = QPointF(pos)
                self.edge_rest.start()
            elif self.edge_mode == "home" and (pos - self.edge_anchor).manhattanLength() > 8:
                self.edge_anchor = QPointF(pos)
                self.edge_rest.start()
        elif self.edge_mode != "pending" and dy < threshold * 0.8:
            self.edge_mode = "cancel"
            self.edge_rest.stop()
        self.update()

    def release(self, commit=False):
        if self.pressed and self.edge_mode:
            if commit:
                if self.edge_mode in ("home", "switcher"):
                    self.engine.send(self.edge_mode)
                elif self.edge_mode == "pending":
                    self.engine.send("down", self.local(self.edge_origin))
                    self.engine.send("up", self.pos)
            self.clear_edge()
        elif self.pressed:
            self.engine.send("up", self.pos)
        self.pressed = False

    def focusOutEvent(self, event):
        self.release()
        super().focusOutEvent(event)

    def mousePressEvent(self, ev):
        if (
            self.engine.view_only
            or not self.engine.running
            or not self.rect_on_screen.contains(ev.position())
        ):
            return
        if self.pressed:
            self.release()
        self.setFocus()
        if not self.win.flush_pc():
            return
        if ev.button() == LEFT:
            self.pressed = True
            self.pos = self.local(ev.position())
            x, _ = self.norm(ev.position())
            rect = self.rect_on_screen
            if 0.19 <= x <= 0.81 and rect.bottom() - ev.position().y() <= min(
                32, max(14, rect.height() * 0.033)
            ):
                self.edge_origin = QPointF(ev.position())
                self.edge_mode = "pending"
                self.update()
            else:
                self.engine.send("down", self.pos)
        elif ev.button() in [RIGHT, Qt.MouseButton.BackButton]:
            self.win.back()
        elif ev.button() == MIDDLE:
            self.win.home()

    def mouseDoubleClickEvent(self, ev):
        self.mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self.pressed:
            if not ev.buttons() & LEFT:
                self.release()
                return
            self.pos = self.local(ev.position())
            if self.edge_mode:
                self.track_edge(ev.position())
            if not self.edge_mode:
                self.engine.send("move", self.pos)

    def mouseReleaseEvent(self, ev):
        if self.pressed and ev.button() == LEFT:
            self.pos = self.local(ev.position())
            if self.edge_mode:
                self.track_edge(ev.position())
            self.release(commit=True)

    def gesture(self, paths, duration=0.23, scroll=False):
        if self.pressed:
            return
        coords = [(*hid(x, y, self.turn), *hid(a, b, self.turn)) for x, y, a, b in paths]
        self.engine.send("scroll" if scroll else "gesture", coords, duration)

    def wheelEvent(self, ev):
        if self.engine.view_only or not self.rect_on_screen.contains(ev.position()):
            return
        delta = ev.angleDelta()
        v = delta.y() or delta.x()
        if not v or not self.win.flush_pc():
            return
        sign = 1 if v > 0 else -1
        x, y = self.norm(ev.position())
        if ev.modifiers() & CTRL:
            x = min(0.74, max(0.26, x))
            y = min(0.89, max(0.11, y))
            a, b = (0.055, 0.235) if sign > 0 else (0.235, 0.055)
            self.gesture([(x - a, y, x - b, y), (x + a, y, x + b, y)], 0.22, True)
        elif ev.modifiers() & SHIFT or abs(delta.x()) > abs(delta.y()):
            self.gesture([(0.5 - sign * 0.31, y, 0.5 + sign * 0.31, y)], 0.21, True)
        else:
            y = min(0.76, max(0.24, y))
            x = min(0.92, max(0.08, x))
            d = min(0.2, 0.105 * abs(v) / 120) * sign
            self.gesture([(x, y - d, x, y + d)], 0.16, True)
        ev.accept()

    def event(self, ev):
        if ev.type() in (QEvent.Type.UngrabMouse, QEvent.Type.WindowDeactivate, QEvent.Type.Hide):
            self.release()
        if (
            ev.type() == QEvent.Type.KeyPress
            and ev.key() in (K.Key_Tab, K.Key_Backtab)
            and self.engine.running
            and not self.win.isMinimized()
            and not self.engine.view_only
        ):
            self.engine.send("key", *([225, 43] if ev.modifiers() & SHIFT else [43]))
            return True
        return super().event(ev)

    def keyPressEvent(self, ev):
        if self.engine.view_only or not self.engine.running or self.win.isMinimized():
            return
        if ev.key() == K.Key_V and ev.modifiers() == CTRL:
            if not ev.isAutoRepeat():
                self.win.paste()
            return
        usages = key_usages(ev.key(), ev.modifiers(), ev.text())
        if usages:
            self.engine.send("key", *usages)
        elif ev.key() in (K.Key_Hangul, K.Key_Hangul_Hanja):
            self.win.compose()
        else:
            super().keyPressEvent(ev)


class ViewOnlyCheck(QCheckBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.isChecked():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(
            QPen(
                QColor("#321952"),
                2.0,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        y = self.height() / 2
        p.drawLine(QPointF(3.5, y), QPointF(6.5, y + 3))
        p.drawLine(QPointF(6.5, y + 3), QPointF(11.6, y - 3))
        p.end()


class PhoneList(QListWidget):
    def sizeHint(self):
        return QSize(280, self.maximumHeight())


class PhoneDelegate(QStyledItemDelegate):
    """Draw untrusted, single-line labels as plain text and retain native list navigation."""

    HEIGHT = 72

    def __init__(self, parent):
        super().__init__(parent)
        self.phone_icon = icon("phone", "#d6b8ff")

    def sizeHint(self, option, index):
        return QSize(0, self.HEIGHT)

    def paint(self, p, option, index):
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        title, _, details = index.data().partition("\n")
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(option.rect).adjusted(1, 3, -1, -3)
        p.setPen(QPen(QColor("#ae83f5" if selected else "#4c405f" if hovered else "#393245"), 1.2))
        p.setBrush(QColor("#302449" if selected else "#292237" if hovered else "#211d2c"))
        p.drawRoundedRect(box, 13, 13)
        x, y = int(box.x()), int(box.center().y())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#4b346d" if selected else "#372b4b"))
        p.drawRoundedRect(QRectF(x + 13, y - 18, 36, 36), 10, 10)
        self.phone_icon.paint(p, x + 19, y - 12, 24, 24)
        font = option.font
        width = max(1, int(box.width()) - 101)
        for text, size, bold, color, top, elide in (
            (title, 14, True, "#faf7ff", y - 22, Qt.TextElideMode.ElideRight),
            (details, 12, False, "#c6bad8", y, Qt.TextElideMode.ElideMiddle),
        ):
            font.setPixelSize(size)
            font.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
            p.setFont(font)
            p.setPen(QColor(color))
            p.drawText(
                x + 60,
                top,
                width,
                22,
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                p.fontMetrics().elidedText(text, elide, width),
            )
        cx = int(box.right()) - 22
        p.setPen(QPen(QColor("#ceadff" if selected else "#716682"), 1.3))
        p.setBrush(QColor("#cca7ff") if selected else Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(cx, y), 8, 8)
        if selected:
            p.setPen(QPen(QColor("#2d1749"), 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(cx - 4, y, cx - 1, y + 3)
            p.drawLine(cx - 1, y + 3, cx + 4, y - 3)
        p.restore()


class Window(QWidget):
    def __init__(self, engine):
        super().__init__()
        self.engine = engine
        self.preferred = "wifi"
        self.chosen = None
        self.scanning = False
        self.keep_selection = False
        self.retry_timer = QTimer(self)
        self.retry_timer.setSingleShot(True)
        self.retry_timer.timeout.connect(self.retry_discovery)
        self.retry_count = 0
        self.confirming = False
        self.notice = ""
        self.scan_delay = QTimer(self)
        self.scan_delay.setSingleShot(True)
        self.scan_delay.timeout.connect(self.rescan_after_change)
        self.refresh_on_complete = False
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.was_maximized = False
        self.connection = ""
        self.setWindowTitle("iPhone Desk")
        self.setWindowIcon(icon("logo"))
        self.setObjectName("Desk")
        self.setMinimumSize(322, 442)
        self.offset = 0
        self.state = "pause"
        self.started = None
        self.last_session = ""
        self.closing = False
        self.transferring = False
        self.pc_mode = True
        self.wts = False
        self.session_change = 0
        self.command_timer = QTimer(self)
        self.command_timer.setInterval(250)
        self.command_timer.timeout.connect(self.update_brand)
        self.last_pairing = None
        self.command_flash_after = 0.0
        self.shortcuts = []
        self.settings = QSettings(str(STATE / "window.ini"), QSettings.Format.IniFormat)
        self.ui = Language(self.settings.value("language", "auto"))
        self.updater = None
        self.hint_source = ""
        self.sharing_hint = ""
        self.toast_source = ""
        self.unfinished = {k.split("/", 1)[1] for k in self.settings.allKeys() if k.startswith("pending/")}
        self.build()
        available = QApplication.primaryScreen().availableGeometry()
        height = min(1100, int(available.height() * 0.87))
        self.resize(max(364, int((height - 108) * 402 / 874) + 12), height)
        saved = self.settings.value("geometry") if self.settings.contains("geometry") else None
        if not isinstance(saved, QByteArray) or not self.restoreGeometry(saved):
            self.move(available.right() - self.width() - 44, available.center().y() - height // 2)
        self.engine.status.connect(self.status)
        self.engine.usb_ready.connect(self.show_usb)
        self.engine.discovered.connect(self.show_phones)
        self.engine.verified_name.connect(self.cache_name)
        self.engine.share_pending.connect(self.mark_sharing)
        self.engine.note.connect(self.toast)
        self.engine.pasted.connect(self.paste_ok)
        self.engine.transfer_done.connect(self.transfer_result)
        self.engine.phone_copy.connect(self.receive_copy)
        self.engine.receiving_error.connect(self.receiving_failed)
        self.engine.finished.connect(self.done)
        self.tick = QTimer(self)
        self.tick.setTimerType(Qt.TimerType.PreciseTimer)
        self.tick.timeout.connect(self.refresh)
        self.tick.start(8)
        self.toast_timer = QTimer(self)
        self.toast_timer.setSingleShot(True)
        self.toast_timer.timeout.connect(self.message.hide)
        for key, cb in [
            ("Ctrl+H", self.home),
            ("Ctrl+K", self.compose),
            ("Ctrl+R", self.rotate),
            ("Ctrl+Up", self.switcher),
            ("Ctrl+Down", self.notifications),
            ("Ctrl+Shift+V", self.copy_only),
            ("F1", self.guide),
            ("F5", self.reset_input),
            ("F11", self.full),
            ("Alt+Left", self.back),
        ]:
            sc = QShortcut(QKeySequence(key), self)
            sc.activated.connect(cb)
            sc.setAutoRepeat(False)
            self.shortcuts.append(sc)
        self.update_labels()
        self.status("pause", READY)

    def set_language(self, choice):
        self.ui = Language(choice)
        self.settings.setValue("language", self.ui.choice)
        self.settings.sync()
        self.update_labels()
        if self.state != "live":
            self.connection_choices()
        if not self.message.isHidden():
            self.toast(self.toast_source)

    def update_labels(self):
        ui = self.ui
        for control in self.findChildren(QPushButton):
            source = control.property("sourceTip")
            if source:
                caption = ui(source)
                control.setToolTip(caption)
                control.setAccessibleName(caption.split("  ")[0])
        self.sync_window_buttons()
        self.pc.update_labels()
        self.view.setAccessibleName(ui("iPhone 화면"))
        # Only the bundled Store URL is a link. All phone-provided text stays plain.
        self.steps[0].setText(
            '<a style="color:#d9bcff" href="https://apps.microsoft.com/detail/9np83lwlpz9k">'
            + ui("Windows용 Apple 기기 설치")
            + "</a>"
        )
        self.steps[1].setText(ui("USB로 연결하고 iPhone에서 이 PC를 신뢰하세요."))
        self.steps[2].setText(ui("설정 → 개인정보 보호 및 보안에서 개발자 모드를 켜세요."))
        self.phones.setAccessibleName(ui("연결할 iPhone"))
        self.check_btn.setText(ui("화면 공유 상태 확인"))
        self.check_btn.setToolTip(
            ui("화면 전송을 시작하지 않고 선택한 iPhone의 활성 미디어 세션 수를 확인합니다.")
        )
        self.view_check.setText(ui("보기 전용"))
        self.view_check.setToolTip(ui("화면만 봅니다. 터치, 키보드, 클립보드 입력 장치를 연결하지 않습니다."))
        self.field.setAccessibleName(ui("iPhone에 입력할 텍스트"))
        self.field.setPlaceholderText(ui("한글·텍스트 입력 후 Enter"))
        self.update_brand()
        self.show_hint(self.hint_source, self.sharing_hint)
        self.update_last_session()
        for index in range(self.phones.count()):
            item = self.phones.item(index)
            self.describe_phone(item, item.text().splitlines()[0], item.data(Qt.ItemDataRole.UserRole))
        self.view.update()

    def update_last_session(self):
        self.session_label.setText(
            self.ui("이 PC의 마지막 연결   ") + self.last_session if self.last_session else ""
        )

    def describe_phone(self, item, name, phone):
        # Translate connection labels only. The name may contain arbitrary user text.
        details = self.ui(phone.details)
        item.setText(name + "\n" + details)
        item.setData(Qt.ItemDataRole.AccessibleTextRole, name + "  ·  " + details)
        item.setToolTip(html.escape(name + "  ·  " + details))

    def build(self):
        self.setStyleSheet("""
            QWidget#Desk, QWidget#bottom {background:#17151f;}
            QWidget#caption {
                background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #2e2242,stop:0.6 #201b2d,stop:1 #1b1824);
                border-bottom:1px solid #393045;
            }
            QWidget#bottom {border-top:1px solid #302a3d;}
            QLabel, QLineEdit, QPushButton, QMenu {
                font-family:'Segoe UI','Malgun Gothic'; font-size:13px; color:#eeeaf7;
            }
            QLabel#brand {font-family:'Segoe UI Variable Display','Segoe UI'; font-weight:620; font-size:14px; color:#f7f5ff;}
            QLabel#divider {background:#443b53;}
            QPushButton {border:0; background:transparent; border-radius:8px; padding:0;}
            QPushButton:hover, QPushButton:checked {background:#393049;}
            QPushButton:pressed {background:#483960;}
            QPushButton#close:hover {background:#c93757;}
            QPushButton#close:pressed {background:#ac2541;}
            QPushButton#pin:checked {background:#51387a;}
            QPushButton#home {background:#352751; border-radius:16px;}
            QPushButton#home:hover {background:#513679;}
            QPushButton#home:pressed {background:#654594;}
            QLineEdit {
                border-radius:9px; background:#262131; border:1px solid #423953; padding:6px 10px;
                selection-background-color:#7251af;
            }
            QLineEdit:focus {border:1px solid #b995f7;}
            QWidget#inputOverlay {
                background:#241e32;border:1px solid #b28bf2;border-radius:11px;
            }
            QLineEdit#PCKeyboard, QLineEdit#draft {
                background:transparent;border:0;color:#f5efff;font-size:14px;padding:4px 10px;
            }
            QMenu {background:#211d2b;border:1px solid #443952;border-radius:9px;padding:5px;}
            QMenu::item {padding:7px 20px;border-radius:5px;}
            QMenu::item:selected {background:#433257;}
            QMenu::item:disabled {color:#a89cb9;}
            QMenu::separator {height:1px;background:#3c334c;margin:4px 8px;}
            QToolTip {background:#292336;color:#f3f4f7;border:1px solid #524565;padding:5px;}
            QWidget#ready {background:qradialgradient(cx:0.5,cy:0.31,radius:0.69,fx:0.5,fy:0.31,stop:0 #241a36,stop:0.68 #15121e,stop:1 #111017);}
            QLabel#hero {font-size:20px;font-weight:650;color:#faf7ff;}
            QListWidget {background:transparent;border:0;outline:none;}
            QListWidget QScrollBar:vertical {background:transparent;width:6px;}
            QListWidget QScrollBar::handle:vertical {background:#5d4c7f;border-radius:3px;min-height:22px;}
            QListWidget QScrollBar::add-line:vertical, QListWidget QScrollBar::sub-line:vertical {height:0;}
            QCheckBox {font-family:'Segoe UI','Malgun Gothic';font-size:13px;color:#ded7ee;spacing:7px;}
            QCheckBox::indicator {width:13px;height:13px;background:#211c2d;border-radius:4px;border:1px solid #837497;}
            QCheckBox::indicator:checked {background:#cfacff;border:1px solid #cfacff;}
            QCheckBox:focus {color:#fefaff;}
            QPushButton#inspect {color:#c4a2fa;padding:6px 8px;font-size:12px;}
            QPushButton:focus {border:1px solid #bd92fa;}
            QLabel#description {color:#ccc5da;font-size:13px;}
            QWidget#intro {background:#251e34;border-radius:14px;}
            QLabel#step {color:#ded7ed;font-size:13px;}
            QLabel#number {color:#e0c3ff;font-weight:bold;font-size:12px;background:#47345f;border-radius:11px;}
            QLabel#details {color:#aba2bc;font-size:12px;}
            QPushButton#connect {
                border-radius:12px;color:#faf7ff;font-weight:bold;padding:0 6px;font-size:14px;
                background:#2a233b;border:1px solid #504065;
            }
            QPushButton#connect:hover {background:#403453;}
            QPushButton#connect:pressed {background:#513b6c;}
            QPushButton#connect[primary="true"] {
                background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #9457ed,stop:1 #7135d6);border:0;
            }
            QPushButton#connect[primary="true"]:hover {background:#9a67e6;}
            QPushButton#connect[primary="true"]:pressed {background:#6632c0;}
            QPushButton#connect:disabled, QPushButton#connect[primary="true"]:disabled {background:#322b42;color:#b7aaca;}
            QPushButton#connect[searching="true"]:disabled {background:#463467;color:#e3d5fa;}
            QWidget#sheet {background:#201b2b;border:1px solid #524267;border-radius:15px;}
            QWidget#sheetBar {background:#2c233d;border-top-left-radius:14px;border-top-right-radius:14px;}
            QLabel#sheetTitle {font-size:15px;font-weight:620;color:#faf6ff;}
            QScrollArea#sheetScroll, QWidget#sheetBody, QWidget#qt_scrollarea_viewport {border:none;background:transparent;}
            QScrollBar:vertical {width:7px;background:transparent;margin:0;}
            QScrollBar::handle:vertical {background:#6d5591;border-radius:3px;min-height:25px;}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {height:0;}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {background:transparent;}
            QWidget#sheet QLabel#phoneName {font-size:15px;font-weight:600;color:#e4d5ff;}
            QWidget#sheet QLabel#binding {color:#d5baff;font-weight:600;}
            QWidget#sheet > QPushButton {min-width:92px;height:34px;background:#393048;border-radius:9px;}
            QWidget#sheet > QPushButton:hover {background:#483a5d;}
            QWidget#sheet > QPushButton#approve {background:#783ad7;font-weight:600;padding:0 12px;}
            QWidget#sheet > QPushButton#approve:disabled {background:#373045;color:#b8aec9;}
            QWidget#sheet > QPushButton#approve:hover {background:#945bec;}
            QLabel#toast {background:rgba(39,32,53,246);border-radius:10px;padding:10px 12px;color:#f2ebff;border:1px solid #54456c;}
        """)
        self.stack = QVBoxLayout(self)
        self.stack.setSpacing(0)
        self.stack.setContentsMargins(0, 0, 0, 0)
        self.head = TitleBar(self)
        bar = row(self.head, (11, 5, 5, 5), 1)
        mark = QLabel()
        mark.setFixedSize(24, 24)
        mark.setPixmap(self.windowIcon().pixmap(QSize(24, 24)))
        self.brand = QLabel("iPhone Desk")
        self.brand.setObjectName("brand")
        for item in (mark, self.brand):
            item.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            bar.addWidget(item)
            bar.addSpacing(5)
        self.dot = QLabel()
        self.dot.setFixedSize(6, 6)
        bar.addWidget(self.dot)
        bar.addStretch(1)
        self.pin = button("pin", "항상 위에 표시", self.toggle_pin, color=SUBTLE)
        self.pin.setObjectName("pin")
        self.pin.setCheckable(True)
        self.more = button("more", "메뉴 및 단축키", self.menu, color=SUBTLE)
        self.min_btn = button("minimize", "최소화  ·  연결 유지", self.showMinimized, color=SUBTLE)
        self.max_btn = button("maximize", "최대화", self.toggle_maximized, color=SUBTLE)
        self.close_btn = button("close", "닫기  ·  Alt+F4", self.close, color=SUBTLE)
        self.close_btn.setObjectName("close")
        for b in (self.pin, self.more, self.min_btn, self.max_btn, self.close_btn):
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
        self.view = Screen(self)
        self.stack.addWidget(self.view, 1)
        self.ready = QWidget()
        self.ready.setObjectName("ready")
        bounds = QVBoxLayout(self.ready)
        bounds.setContentsMargins(18, 8, 18, 8)
        bounds.setSpacing(0)
        bounds.addStretch(5)
        panel = QWidget()
        panel.setMaximumWidth(364)
        panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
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
        layout.addLayout(heading)
        self.phones = PhoneList()
        self.phones.setMouseTracking(True)
        self.phones.setUniformItemSizes(True)
        self.phones.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.phones.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.phones.setCursor(Qt.CursorShape.PointingHandCursor)
        self.phones.setItemDelegate(PhoneDelegate(self.phones))
        self.phones.setMinimumHeight(PhoneDelegate.HEIGHT)
        self.phones.setMaximumHeight(PhoneDelegate.HEIGHT)
        self.phones.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.phones.itemSelectionChanged.connect(self.select_phone)
        self.phones.hide()
        layout.addWidget(self.phones)
        self.intro = QWidget()
        self.intro.setObjectName("intro")
        first = QVBoxLayout(self.intro)
        first.setContentsMargins(14, 14, 14, 14)
        first.setSpacing(12)
        self.steps = []
        for n in range(1, 4):
            step_row = QHBoxLayout()
            step_row.setSpacing(10)
            number = QLabel(str(n))
            number.setObjectName("number")
            number.setAlignment(Qt.AlignmentFlag.AlignCenter)
            number.setFixedSize(22, 22)
            step_row.addWidget(number, 0, Qt.AlignmentFlag.AlignTop)
            label = QLabel()
            label.setObjectName("step")
            label.setWordWrap(True)
            label.setMinimumHeight(22)
            label.setTextFormat(Qt.TextFormat.RichText if n == 1 else Qt.TextFormat.PlainText)
            if n == 1:
                label.setOpenExternalLinks(True)
                label.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
            step_row.addWidget(label, 1)
            first.addLayout(step_row)
            self.steps.append(label)
        layout.addWidget(self.intro)
        self.description = QLabel()
        self.description.setObjectName("description")
        self.description.setTextFormat(Qt.TextFormat.PlainText)
        self.description.setWordWrap(True)
        layout.addWidget(self.description)
        self.connect_btn = QPushButton()
        self.wifi_btn = QPushButton()
        # Retry is a separate action. A discovery result must never turn a
        # mouse press on Retry into a click that begins sharing.
        self.find_btn = QPushButton()
        self.find_btn.setIcon(icon("usb"))
        self.find_btn.clicked.connect(self.scan_phones)
        self.retry_btn = QPushButton()
        self.retry_btn.setIcon(icon("refresh"))
        self.retry_btn.clicked.connect(lambda: self.scan_phones(keep_usb=True))
        choices = QHBoxLayout()
        choices.setSpacing(10)
        for action in (self.connect_btn, self.wifi_btn, self.retry_btn, self.find_btn):
            action.setObjectName("connect")
            action.setFixedHeight(44)
            action.setIconSize(QSize(20, 20))
            action.setCursor(Qt.CursorShape.PointingHandCursor)
            choices.addWidget(action, 1)
        self.wifi_btn.setIcon(icon("wifi"))
        self.connect_btn.clicked.connect(self.usb_action)
        self.wifi_btn.clicked.connect(self.wifi_action)
        layout.addLayout(choices)
        self.sharing_note = QLabel()
        self.sharing_note.setObjectName("details")
        self.sharing_note.setTextFormat(Qt.TextFormat.PlainText)
        self.sharing_note.setWordWrap(True)
        layout.addWidget(self.sharing_note)
        self.check_btn = QPushButton()
        self.check_btn.setObjectName("inspect")
        self.check_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.check_btn.clicked.connect(self.inspect_sessions)
        options = QHBoxLayout()
        self.view_check = ViewOnlyCheck()
        self.view_check.setChecked(self.settings.value("viewOnly", False, type=bool) is True)
        self.view_check.toggled.connect(lambda value: self.settings.setValue("viewOnly", value))
        options.addWidget(self.view_check)
        options.addStretch()
        options.addWidget(self.check_btn)
        layout.addLayout(options)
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
        self.stack.addWidget(self.ready, 1)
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
        inp = row(self.composer, (0, 0, 2, 0))
        self.field = QLineEdit()
        self.field.setObjectName("draft")
        self.field.setClearButtonEnabled(True)
        self.field.setMaxLength(12000)
        self.field.setFixedHeight(36)
        self.field.returnPressed.connect(self.submit)
        self.field.installEventFilter(self)
        self.submit_btn = button("enter", "선택한 iPhone 입력란에 붙여넣기", self.submit, color=C)
        inp.addWidget(self.field, 1)
        inp.addWidget(self.submit_btn)
        editors.addWidget(self.composer, 1)
        self.composer.hide()
        self.view.installEventFilter(self)
        self.bottom = QWidget()
        self.bottom.setObjectName("bottom")
        self.bottom.setFixedHeight(52)
        controls = QWidget()
        controls.setMaximumWidth(516)
        row(self.bottom).addWidget(controls)
        bottom = row(controls, (8, 6, 8, 6), 0)
        self.bell_btn = button("bell", "알림 센터  ·  Ctrl+↓", self.notifications, True)
        self.full_btn = button("full", "전체 화면  ·  F11", self.full, True)
        self.home_btn = button("home", "홈  ·  휠 클릭 / Ctrl+H", self.home, True, "#d6b9ff")
        self.home_btn.setObjectName("home")
        self.switch_btn = button("apps", "앱 전환기  ·  Ctrl+↑", self.switcher, True)
        self.text_btn = button("text", "문장 작성  ·  Ctrl+K", self.compose, True)
        for b in (self.bell_btn, self.full_btn, self.home_btn, self.switch_btn, self.text_btn):
            bottom.addWidget(b, 1, Qt.AlignmentFlag.AlignCenter)
        self.stack.addWidget(self.bottom)
        self.message = QLabel(self)
        self.message.setObjectName("toast")
        self.message.setWordWrap(True)
        self.message.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.hide()

    def eventFilter(self, obj, event):
        if obj is self.view and event.type() in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show):
            self.position_input_bar()
        if obj == self.field and event.type() == QEvent.Type.KeyPress and event.key() == K.Key_Escape:
            self.hide_editor()
            return True
        return super().eventFilter(obj, event)

    def position_input_bar(self):
        view = self.view.geometry()
        width = min(516, max(0, view.width() - 20))
        height = self.input_bar.height()
        x = view.x() + (view.width() - width) // 2
        # Leave a strip below the editor for swipes from the bottom edge.
        gap = max(12, min(28, round(view.height() / 40)))
        y = view.y() + view.height() - height - gap
        self.input_bar.setGeometry(x, y, width, height)

    def update_composition(self):
        live = self.state == "live" and not self.engine.view_only
        manual = live and not self.composer.isHidden()
        automatic = live and self.pc_mode and not manual
        target = self.field if manual else self.pc if automatic else None
        if self.view.focusProxy() is not target:
            self.view.setFocusProxy(target)
        # Keep the IME target focused at zero height so Windows can start the
        # next composition. An empty preview must not obscure the home indicator.
        self.pc.setVisible(automatic)
        pending = automatic and bool(self.pc.text() or self.pc.preedit)
        height = 38 if manual or pending else 0
        if self.input_bar.height() != height:
            self.input_bar.setFixedHeight(height)
            self.position_input_bar()

    def status(self, state, message):
        if self.closing:
            return
        self.state = state
        self.retry_timer.stop()
        self.scan_delay.stop()
        self.retry_count = 0
        self.refresh_on_complete = False
        self.scanning = self.keep_selection = False
        live = state == "live"
        if live and not self.engine.enabled:
            self.engine.change(False)
            return
        preview = live and self.engine.view_only
        self.update_brand()
        if live:
            target = self.engine.target
            self.engine.set_receiving(
                not preview
                and target
                and self.settings.value("receiveClipboard/" + target, False, type=bool) is True
            )
            self.update_composition()
            self.preferred = self.engine.transport
            self.started = time.strftime("%H:%M:%S")
            self.connection = message
            self.dot.setToolTip(message + "  ·  " + self.started)
            if not self.isMinimized():
                self.tick.start(8)
            self.offset = 0
            self.ready.hide()
            self.view.show()
            self.bottom.setVisible(not preview)
            if not self.isMinimized():
                self.view.setFocus()
        else:
            if self.started:
                self.last_session = self.started + " ~ " + time.strftime("%H:%M:%S")
                self.started = None
            self.pc.reset()
            self.view.lost()
            self.view.hide()
            self.message.hide()
            self.bottom.hide()
            self.hide_editor()
            self.field.clear()
            self.field.setReadOnly(False)
            self.transferring = False
            self.tick.stop()
            self.ready.show()
            self.connection = ""
            self.dot.setToolTip("")
            self.notice = message if state == "pause" and message != READY else ""
            self.show_hint(message)
            self.session_label.setVisible(bool(self.last_session) and state == "pause")
            self.update_last_session()
            if state == "pause":
                if self.engine.transport == "wifi":
                    self.preferred = "wifi"
                self.scan_phones()
            self.connection_choices()
        self.update_composition()
        self.dot.setStyleSheet(
            "border-radius:3px;background:"
            + (C if live else "#e9b872" if state == "loading" else "#758291")
            + ";"
        )

    def mark_sharing(self, digest, pending):
        # A crash can leave a stream active. Keep a warning, never a command
        # to reconnect or stop an unknown session after restart.
        if pending:
            self.unfinished.add(digest)
            self.settings.setValue("pending/" + digest, True)
        elif digest in self.unfinished:
            self.unfinished.discard(digest)
            self.settings.remove("pending/" + digest)
        else:
            return
        self.settings.sync()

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
            self.state == "pause"
            and not self.scanning
            and not self.closing
            and not self.isMinimized()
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
        if not self.isVisible() or not self.can_retry():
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
        name = wireless.display_name(name)
        if digest and name and self.settings.value("phones/" + digest) != name:
            self.settings.setValue("phones/" + digest, name)
            self.settings.sync()

    def scan_phones(self, *, automatic=False, keep_usb=False):
        if self.state != "pause" or self.closing or self.isMinimized() or self.scanning or self.confirming:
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
        self.description.setText(self.ui(message))
        self.description.setVisible(bool(message))
        self.sharing_note.setText(self.ui(sharing))
        self.sharing_note.setVisible(bool(sharing))

    def picker_hint(self, hint=""):
        phone = self.selected_phone()
        pending = self.pending_notice()
        if phone and phone.allowed and not phone.available:
            # A pending close is a separate, historical fact. Only current
            # reachability determines which connection buttons are available.
            notice = self.notice if self.engine.transport == "address" else ""
            self.show_hint(notice or phone.wifi_issue or hint or wireless.OFFLINE, pending)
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
        if self.closing or gen != self.engine.generation or self.state != "pause":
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
        self.phones.blockSignals(True)
        self.phones.clear()
        names = [
            p.name or wireless.display_name(self.settings.value("phones/" + p.digest)) or "iPhone"
            for p in phones
        ]
        pick = -1
        for i, phone in enumerate(phones):
            name = names[i]
            if names.count(name) > 1:
                name = phone.digest[:4].upper() + "  ·  " + name
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, phone)
            self.describe_phone(item, name, phone)
            self.phones.addItem(item)
            if phone.digest == previous or (not previous and len(phones) == 1 and phone.allowed):
                pick = i
        self.phones.setCurrentRow(pick)
        self.phones.blockSignals(False)
        self.phones.setMaximumHeight(min(3, max(1, len(phones))) * PhoneDelegate.HEIGHT)
        self.phones.setVisible(bool(phones))
        if pick >= 0:
            self.chosen = phones[pick].digest
        if previous and pick < 0 and phones:
            hint = "선택했던 iPhone이 없습니다. 연결할 기기를 다시 선택하세요."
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
        idle = self.state == "pause"
        phone = self.selected_phone() if idle else None
        allowed = not phone or phone.allowed
        can_usb = bool(phone and phone.usb)
        can_wifi = bool(phone and phone.ip)
        registered = phone.wifi if phone else wireless.registered()
        ui = self.ui
        first = idle and not self.phones.count() and not registered and not self.unfinished
        self.title.setText(ui("첫 연결 준비" if first else "iPhone 선택") if idle else "iPhone Desk")
        self.intro.setVisible(first)
        if first and self.hint_source == "iPhone의 잠금을 풀고 USB로 연결해 주세요.":
            self.description.setText(ui("연결된 iPhone이 없습니다."))
        self.find_btn.setVisible(first)
        self.find_btn.setText(ui("iPhone을 찾고 있습니다…" if self.scanning else "iPhone 찾기"))
        self.find_btn.setToolTip(ui("기기 새로고침  ·  F5"))
        self.find_btn.setEnabled(first and not self.scanning)
        self.scan_btn.setVisible(idle and not first)
        self.scan_btn.setEnabled(not self.scanning)
        self.phones.setVisible(idle and self.phones.count() > 0)
        self.phones.setEnabled(not self.scanning or self.keep_selection)
        self.view_check.setVisible(idle and bool(phone and phone.available))
        self.check_btn.setVisible(idle and bool(phone and phone.available))
        self.check_btn.setEnabled(idle and bool(phone and phone.available))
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
            action_text = "연결 취소" if self.state == "loading" else "종료 중…"
        self.connect_btn.setText(ui(action_text))
        paired = registered and not repair
        self.wifi_btn.setText(ui("Wi-Fi 재등록" if repair else "Wi-Fi 연결" if paired else "Wi-Fi 등록"))
        self.wifi_btn.setToolTip(
            ui("같은 네트워크에서 선택한 iPhone에 연결" if paired else "신뢰한 iPhone을 USB로 등록")
        )
        self.connect_btn.setEnabled(can_usb if idle else self.state == "loading")
        self.wifi_btn.setEnabled(allowed and (can_wifi if paired else can_usb))
        use_wifi = bool(phone and allowed and can_wifi and self.preferred_mode(phone) == "wifi")
        for action, primary in (
            (self.find_btn, True),
            (self.connect_btn, not use_wifi),
            (self.wifi_btn, use_wifi),
            (self.retry_btn, not can_usb),
        ):
            action.setProperty("primary", primary)
            action.style().unpolish(action)
            action.style().polish(action)

    def confirm_device(self, title, message, mode):
        phone = self.selected_phone()
        if self.state != "pause" or not phone or self.confirming or self.closing:
            return
        if not (phone.wifi if mode == "forget" else phone.usb):
            return
        device = self.phones.selectedItems()[0].text().splitlines()[0]
        dialog = DeskDialog(
            self,
            title,
            self.ui(message).split("\n\n"),
            device=device,
            accept={"register": "Wi-Fi 등록", "allow": "기기 추가", "forget": "목록에서 빼기"}[mode],
        )
        self.confirming = True
        try:
            result = dialog.exec()
        finally:
            self.confirming = False
            dialog.deleteLater()
        if (
            result != QDialog.DialogCode.Accepted
            or self.selected_phone() != phone
            or self.closing
            or self.isMinimized()
            or self.state != "pause"
        ):
            return
        if mode != "forget":
            self.toggle(mode)
            return
        try:
            wireless.forget_wifi(phone.digest)
        except NotReady as exc:
            self.show_hint(str(exc))
            return
        self.settings.remove("phones/" + phone.digest)
        self.settings.sync()
        self.phones.clear()
        self.notice = "Wi-Fi 목록에서 뺐습니다. PC의 페어링 권한은 iPhone에 남아 있습니다."
        self.show_hint(self.notice)
        self.connection_choices()
        self.rescan_after_change()

    def edit_address(self):
        phone = self.selected_phone()
        if (
            self.state != "pause"
            or self.confirming
            or self.closing
            or self.isMinimized()
            or self.engine.enabled
            or not phone
            or not phone.allowed
            or not phone.wifi
        ):
            return
        saved = wifi_address.read(phone.digest)
        paragraphs = [
            "iPhone의 설정 → Wi-Fi에서 연결된 네트워크 옆 ⓘ를 누르고 IPv4 주소를 확인하세요.",
            "등록한 iPhone이 응답하면 이 PC에 주소를 저장합니다. 화면 공유는 시작하지 않습니다.",
        ]
        if saved:
            paragraphs.append("저장한 주소를 지우려면 입력란을 비우세요.")
        dialog = DeskDialog(
            self,
            "IP 주소로 찾기",
            paragraphs,
            device=self.phones.selectedItems()[0].text().splitlines()[0],
            address=saved or (phone.ip if wifi_address.private_address(phone.ip) else ""),
            saved=bool(saved),
            accept="확인 후 저장",
        )
        self.confirming = True
        try:
            result = dialog.exec()
            value = dialog.address.text().strip()
        finally:
            self.confirming = False
            dialog.deleteLater()
        current = self.selected_phone()
        if (
            result != QDialog.DialogCode.Accepted
            or self.closing
            or self.isMinimized()
            or self.state != "pause"
            or self.engine.enabled
            or not current
            or current.digest != phone.digest
            or not current.allowed
            or not current.wifi
            or (not value and not saved)
        ):
            return
        self.status("loading", "IP 주소를 확인하고 있습니다.")
        self.engine.change(True, "address", phone.digest, address=value)

    def forget_wifi(self):
        self.confirm_device(
            "Wi-Fi 목록에서 빼기",
            "이 앱에서 선택한 iPhone을 무선으로 찾지 않게 할까요? USB 연결은 계속 사용할 수 있습니다.\n\n"
            "이 PC의 페어링 권한은 남습니다. 권한까지 해제하려면 iPhone의 설정 → 개인정보 보호 및 보안 → 안전 점검을 여세요.",
            "forget",
        )

    def usb_action(self):
        phone = self.selected_phone()
        if self.state == "pause" and phone and not phone.allowed:
            self.confirm_device(
                "iPhone 추가",
                "선택한 iPhone을 이 PC의 허용 목록에 추가할까요?\n\n기존 기기는 그대로 유지됩니다. Wi-Fi는 따로 등록해야 합니다.",
                "allow",
            )
        else:
            self.toggle("usb")

    def wifi_action(self):
        phone = self.selected_phone()
        if phone and phone.wifi and not phone.needs_pairing:
            self.toggle("wifi")
        else:
            self.register_wifi()

    def register_wifi(self):
        self.confirm_device(
            "Wi-Fi 등록",
            "이 iPhone을 Wi-Fi로 연결할 수 있도록 등록할까요?\n\n"
            "케이블을 빼도 이 PC에 무선 페어링 권한이 남습니다. 같은 네트워크에서 "
            "Wi-Fi 연결을 누르면 화면을 보고 조작할 수 있습니다. 개발자 모드가 필요합니다.\n\n"
            "페어링 해제는 iPhone의 설정 → 개인정보 보호 및 보안 → 안전 점검에서 할 수 있습니다.",
            "register",
        )

    def refresh(self):
        if not self.isMinimized() and self.engine.running and self.engine.frames and self.state == "live":
            try:
                frame = self.engine.frames.pop()
            except IndexError:
                return
            self.view.frame(frame)

    def inspect_sessions(self):
        phone = self.selected_phone()
        if self.state == "pause" and phone and phone.available:
            self.toggle("check_" + self.preferred_mode(phone))

    def toggle(self, transport=None):
        if self.closing or self.state == "off" or self.confirming:
            return
        if self.engine.enabled:
            self.status("off", "화면 공유를 종료하는 중입니다.")
            self.engine.change(False)
            return
        phone = self.selected_phone()
        if self.state != "pause" or self.isMinimized() or not phone:
            return
        mode = transport or self.preferred_mode(phone)
        if mode == "allow":
            if phone.allowed or not phone.usb:
                return
        elif not phone.available or (not phone.ip if mode in ("wifi", "check_wifi") else not phone.usb):
            return
        self.status("loading", "iPhone을 확인하고 있습니다.")
        self.engine.change(
            True, mode, phone.digest, view_only=mode in ("wifi", "usb") and self.view_check.isChecked()
        )

    def flush_pc(self):
        return not self.isMinimized() and not self.engine.view_only and (not self.pc_mode or self.pc.flush())

    def set_pc_mode(self, enabled):
        if not self.flush_pc():
            return
        self.pc_mode = enabled
        self.update_composition()
        self.view.setFocus()
        self.toast(
            "Windows 한/영 키로 입력합니다." if enabled else "iPhone 하드웨어 키보드 배열을 사용합니다."
        )

    def reset_input(self):
        if self.state == "pause":
            self.scan_phones()
            return
        if not self.engine.running or self.engine.view_only or self.isMinimized():
            return
        self.view.release()
        self.toast("터치와 키보드를 다시 연결하고 있습니다.")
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
        self.full_btn.setIcon(icon("exitfull" if self.isFullScreen() else "full"))
        text = self.ui("전체 화면 종료" if self.isFullScreen() else "전체 화면")
        self.full_btn.setToolTip(text + "  ·  F11")
        self.full_btn.setAccessibleName(text)

    def rotate(self):
        if not self.engine.running:
            return
        self.view.release()
        self.offset = (self.offset + 90) % 360
        if not self.isMaximized() and not self.isFullScreen():
            available = self.screen().availableGeometry()
            prev = self.geometry()
            self.resize(
                min(available.width() - 48, self.height() - 95),
                min(available.height() - 80, self.width() + 95),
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
        if not self.engine.running or self.engine.view_only:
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
        self.composer.hide()
        self.update_composition()
        self.view.setFocus()

    def paste(self):
        self.transfer_pc("clipboard")

    def copy_only(self):
        self.transfer_pc("copy")

    def transfer_pc(self, action):
        if not self.engine.running or self.transferring or not self.flush_pc():
            return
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

    def update_brand(self):
        control = self.engine.control
        active = self.state == "live" and control is not None and control.enabled
        text = "iPhone Desk"
        style = ""
        if active:
            if not self.command_timer.isActive():
                self.command_timer.start()
            pairing, grant = control.pairing, control.permission
            op, until = control.activity
            prefix = "MCP " if self.width() < 350 else "MCP · "
            text = prefix + self.ui("대기")
            style = "color:#ffcf87;"
            if pairing is not None:
                text = "MCP " + pairing.code
                if self.last_pairing is not pairing:
                    self.toast("입력 설정에서 확인 번호를 대조하고 권한을 선택하세요.")
                    self.last_pairing = pairing
            elif grant is not None:
                text = prefix + self.ui("조작" if grant.control else "열람")
                style = "color:#d4bcff;" if grant.control else "color:#95e4db;"
                now = time.monotonic()
                if op and now < until:
                    label = {"screen": "화면", "tap": "탭", "swipe": "쓸기", "type": "입력", "button": "버튼"}
                    text = prefix + self.ui(label[op])
                    style = "color:#15101c;background:#ffd697;border-radius:4px;padding:1px 2px;"
                    if self.isMinimized() and now >= self.command_flash_after:
                        # Draw attention without activating the window or taking keyboard focus.
                        QApplication.alert(self, 1500)
                        self.command_flash_after = now + 5.0
        else:
            self.last_pairing = None
            self.command_flash_after = 0.0
            if self.command_timer.isActive():
                self.command_timer.stop()
                if self.state == "live" and not self.closing:
                    self.toast("로컬 명령을 껐습니다.")
        if self.state == "live" and self.engine.view_only:
            text = self.ui("보기 전용")
        if self.brand.styleSheet() != style:
            self.brand.setStyleSheet(style)
        self.brand.setText(text)
        self.brand.setAccessibleName(text)
        self.setWindowTitle("iPhone Desk · MCP" if active else "iPhone Desk")

    def set_commands(self, enabled):
        control = self.engine.control
        if self.state != "live" or self.engine.view_only or not control or self.closing:
            return
        if not enabled:
            control.disable()
            self.update_brand()
            return
        if not self.wts:
            self.toast("Windows 잠금 상태를 확인할 수 없어 로컬 명령을 시작할 수 없습니다.")
            return
        session = self.session_change
        dialog = DeskDialog(
            self,
            "로컬 명령 요청을 받을까요?",
            [
                "1분 안에 사용할 도구에서 iphone_status 또는 deskctl status를 실행하세요.",
                "도구와 앱에 표시된 확인 번호가 같을 때만 입력 설정에서 권한을 선택하세요. 승인 전에는 화면과 입력이 차단됩니다.",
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
            self.toast("로컬 명령을 시작하지 못했습니다. 다른 iPhone Desk 창이 있는지 확인하세요.")
        self.update_brand()

    def approve_commands(self, control, pairing, allow_input):
        if self.engine.control is not control or pairing is not control.pairing or not control.enabled:
            return
        detail = (
            "이 도구가 화면을 읽고 터치와 글 입력을 보낼 수 있습니다. 최소화 중에도 작동합니다."
            if allow_input
            else "이 도구는 화면만 읽을 수 있습니다. 터치와 글 입력은 차단됩니다."
        )
        dialog = DeskDialog(
            self,
            "확인 번호가 일치하나요?",
            [
                "직접 요청한 도구에 같은 번호가 표시됐는지 확인하세요. AI 도구로 화면을 읽으면 대화에 이미지가 전달됩니다.",
                detail,
                "5분 동안 도구에서 입력을 보내지 않거나 Windows를 잠그면 권한이 해제됩니다.",
            ],
            device=f"{pairing.peer.mode.upper()}  ·  {pairing.code}",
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
        self.toast(
            "이 iPhone에서 새로 복사한 내용을 최소화 중에도 PC로 가져옵니다."
            if enabled
            else "iPhone에서 PC로 자동 복사를 껐습니다."
        )

    def accepts_copy(self, scope):
        receiver = self.engine.receiver
        return bool(
            self.state == "live"
            and not self.closing
            and self.engine.running
            and not self.engine.view_only
            and self.engine.receive_token is not None
            and receiver
            and receiver.scope() == scope
        )

    def receiving_failed(self, scope):
        if self.accepts_copy(scope) and not self.isMinimized():
            self.toast("iPhone 클립보드에 다시 연결하고 있습니다.")

    def receive_copy(self, item, attempt=0):
        if not self.accepts_copy(item.scope) or time.monotonic() - item.started > 5:
            return
        receiver = self.engine.receiver
        if receiver is None or receiver.latest != item.started:
            return
        try:
            phone_clipboard.publish(item, int(self.winId()))
        except phone_clipboard.winclip.error:
            if attempt < 3:
                QTimer.singleShot(45, lambda: self.receive_copy(item, attempt + 1))
            elif not self.isMinimized():
                self.toast("PC 클립보드가 사용 중입니다. iPhone에서 다시 복사하세요.")

    def send_clip(self, action, payload):
        self.transferring = True
        self.toast("iPhone으로 복사하고 있습니다.")
        self.engine.send(action, payload)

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
        self.message.setFixedWidth(min(420, self.width() - 26))
        self.message.adjustSize()
        self.message.move((self.width() - self.message.width()) // 2, 58)
        self.message.raise_()
        self.message.show()
        self.toast_timer.start(3200)

    def make_menu(self):
        menu = QMenu(self)
        ui = self.ui
        live = self.engine.running and self.state == "live"
        if live:
            menu.addAction(ui("화면 회전\tCtrl+R"), self.rotate)
            if self.engine.view_only:
                menu.addAction(ui("전체 화면\tF11"), self.full)
        if live and not self.engine.view_only:
            controls = menu.addMenu(ui("입력 설정"))
            mode = controls.addAction(ui("PC 키보드로 입력"))
            mode.setCheckable(True)
            mode.setChecked(self.pc_mode)
            mode.triggered.connect(self.set_pc_mode)
            controls.addAction(ui("iPhone 화면 키보드 복원"), lambda: self.engine.send("keyboard"))
            controls.addAction(ui("입력 다시 연결\tF5"), self.reset_input)
            control = self.engine.control
            commands = controls.addAction(ui("로컬 명령 허용 · MCP"))
            commands.setCheckable(True)
            commands.setChecked(bool(control and control.enabled))
            commands.setEnabled(control is not None)
            commands.triggered.connect(self.set_commands)
            if control and control.enabled and (pairing := control.pairing) is not None:
                controls.addAction(ui("확인 번호") + "  " + pairing.code).setEnabled(False)
                controls.addAction(ui("화면만 허용"), lambda: self.approve_commands(control, pairing, False))
                controls.addAction(
                    ui("화면과 조작 허용"), lambda: self.approve_commands(control, pairing, True)
                )
            controls.addSeparator()
            receive = controls.addAction(ui("iPhone → PC 자동 복사"))
            receive.setCheckable(True)
            receive.setChecked(self.engine.receive_token is not None)
            receive.setEnabled(bool(self.engine.target))
            receive.triggered.connect(self.set_receiving)
            controls.addAction(ui("PC에서 붙여넣기\tCtrl+V"), self.paste).setEnabled(not self.transferring)
            controls.addAction(ui("iPhone에 복사만 하기\tCtrl+Shift+V"), self.copy_only).setEnabled(
                not self.transferring
            )
        elif self.state == "pause":
            phone = self.selected_phone()
            if phone and phone.allowed and phone.wifi:
                manage = menu.addMenu(ui("Wi-Fi 관리"))
                if not phone.needs_pairing or wifi_address.read(phone.digest):
                    manage.addAction(ui("IP 주소로 찾기…"), self.edit_address)
                if phone.usb:
                    manage.addAction(ui("USB로 Wi-Fi 다시 등록"), self.register_wifi)
                manage.addAction(ui("Wi-Fi 목록에서 빼기"), self.forget_wifi)
        languages = menu.addMenu(ui("언어 / Language"))
        choices = QActionGroup(languages)
        for code, label in (("auto", ui("Windows 기본값")), ("en", "English"), ("ko", "한국어")):
            entry = languages.addAction(label)
            entry.setCheckable(True)
            entry.setData(code)
            choices.addAction(entry)
            entry.setChecked(code == ui.choice)
        choices.triggered.connect(lambda entry: self.set_language(entry.data()))
        if self.updater is not None:
            self.updater.add_menu(menu)
        menu.addAction(ui("사용법과 단축키\tF1"), self.guide)
        if live:
            menu.addSeparator()
            menu.addAction(ui("화면 공유 종료"), self.toggle)
        return menu

    def menu(self):
        m = self.make_menu()
        anchor = self.more.mapToGlobal(self.more.rect().bottomRight())
        anchor.setX(anchor.x() - m.sizeHint().width() + 1)
        m.exec(anchor)
        m.deleteLater()

    def guide(self):
        dialog = DeskDialog(
            self,
            "사용법과 단축키",
            [
                "iPhone 입력란을 클릭하고 PC로 입력하면 하단에 글자가 보입니다. 잠시 멈추면 iPhone 클립보드를 통해 글이 들어갑니다.",
                "최소화해도 연결은 유지됩니다. 공유를 끝내려면 ⋯ 메뉴에서 화면 공유 종료를 선택하거나 창을 닫으세요.",
                "입력 설정에서 로컬 명령을 켜고 확인 번호를 대조한 뒤 화면 열람이나 조작을 허용하세요. 5분간 입력이 없으면 꺼집니다.",
                "암호 입력과 결제는 iPhone에서 직접 처리하세요.",
                "USB와 Wi-Fi 모두 개발자 모드가 필요합니다. 기기 허브에는 이 PC가 Mac으로 표시될 수 있습니다.",
                "화면만 보려면 연결 전에 보기 전용을 선택하세요. 조작하려면 공유를 끝내고 선택을 해제한 뒤 다시 연결하세요.",
                "iPhone Desk  " + VERSION,
            ],
            shortcuts=[
                ("기기 새로고침 · 입력 다시 연결", "F5"),
                ("홈 · 앱 전환기", "Ctrl + H  /  Ctrl + ↑"),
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

    def showEvent(self, event):
        super().showEvent(event)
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
        self.wts = bool(
            ctypes.windll.wtsapi32.WTSRegisterSessionNotification(ctypes.c_void_p(int(self.winId())), 0)
        )

    def revoke_session(self):
        self.session_change += 1
        control = self.engine.control
        if control is not None:
            control.disable()
        QTimer.singleShot(0, self.deactivate)

    def nativeEvent(self, etype, msg):
        event = wintypes.MSG.from_address(int(msg))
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
        if event.message == 0x219 and event.wParam == 7 and self.state == "pause":  # USB device change
            self.scan_delay.start(750)
        if (event.message == 0x02B1 and event.wParam in (2, 4, 6, 7)) or (
            event.message == 0x218 and event.wParam == 4
        ):
            # Session lock, logoff, console/remote disconnect or system sleep.
            self.revoke_session()
        return super().nativeEvent(etype, msg)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "max_btn"):
            self.sync_window_buttons()
            if self.isMinimized():
                self.retry_timer.stop()
                self.engine.set_minimized(True)
                self.tick.stop()
                self.message.hide()
                self.pc.timer.stop()
                self.pc.paused = bool(self.pc.text() or self.pc.preedit)
                self.view.release()
            elif event.oldState() & Qt.WindowState.WindowMinimized:
                self.engine.set_minimized(False)
                if self.state == "live":
                    self.refresh()
                    self.tick.start(8)
                    if not self.composer.isVisible():
                        self.view.setFocus()
                elif self.state == "pause":
                    self.scan_phones()

    def deactivate(self):
        if self.engine.enabled and not self.closing:
            self.status("off", "화면 공유를 종료하는 중입니다.")
            self.engine.change(False)

    def closeEvent(self, event):
        if self.closing and not self.engine.thread.is_alive():
            event.accept()
            return
        event.ignore()
        if self.closing:
            return
        if not self.isFullScreen() and not self.isMinimized():
            self.settings.setValue("geometry", self.saveGeometry())
            self.settings.sync()
        self.closing = True
        self.retry_timer.stop()
        self.scan_delay.stop()
        if self.wts:
            ctypes.windll.wtsapi32.WTSUnRegisterSessionNotification(ctypes.c_void_p(int(self.winId())))
        self.view.lost()
        self.hide()
        self.engine.closing = True
        self.engine.change(False)
        QTimer.singleShot(12000, QApplication.instance().quit)

    def done(self):
        if self.closing:
            QApplication.instance().quit()
        else:
            self.status("pause", "연결 도구가 종료되었습니다. 창을 다시 열어 주세요.")
            self.ready.setEnabled(False)


def main():
    import os

    with ExitStack() as stack:
        if sys.stdout is None:
            sys.stdout = stack.enter_context(open(os.devnull, "w"))
        if sys.stderr is None:
            sys.stderr = stack.enter_context(open(os.devnull, "w"))
        run_window()


def run_window():
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(taskbar.APP_ID)
    user32 = ctypes.windll.user32
    kernel = ctypes.windll.kernel32
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    kernel.CreateMutexW.restype = ctypes.c_void_p
    mutex = kernel.CreateMutexW(None, False, "Local\\iPhoneDeskLocalUsbWindow")
    if mutex and kernel.GetLastError() == 183:
        user32.FindWindowW.restype = ctypes.c_void_p
        prev = user32.FindWindowW(None, "iPhone Desk") or user32.FindWindowW(None, "iPhone Desk · MCP")
        if prev:
            user32.ShowWindow(ctypes.c_void_p(prev), 9)
            user32.SetForegroundWindow(ctypes.c_void_p(prev))
        return
    app = QApplication(sys.argv)
    app.setApplicationName("iPhone Desk")
    app.setApplicationVersion(VERSION)
    app.setWindowIcon(icon("logo"))
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    logging.disable(logging.CRITICAL)
    engine = Engine()
    w = Window(engine)
    if updates.installed():
        w.updater = updates.Updates(w)
    # Supply the native identity before the first visible frame reaches the shell.
    if app.platformName() == "windows":
        w.shell_identity = taskbar.WindowIdentity(int(w.winId()))
        app.aboutToQuit.connect(w.shell_identity.close)
    w.show()
    w.monitor_session()
    dark = ctypes.c_int(1)
    ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(w.winId())), 20, ctypes.byref(dark), 4)
    # Opt into native rounded corners where DWM supports them.
    corners = ctypes.c_int(2)
    ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(w.winId())), 33, ctypes.byref(corners), 4)
    engine.thread.start()
    app.exec()
    if not engine.closing:
        engine.closing = True
        engine.change(False)
    engine.thread.join(2)
    if w.updater is not None and not engine.thread.is_alive() and w.closing:
        w.updater.apply_on_exit()


if __name__ == "__main__":
    main()
