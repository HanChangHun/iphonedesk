"""Attachments in the chat: the strip above the message box and what a sent message shows."""

import threading
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QImage, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QLabel, QScrollArea, QWidget

from iphonedesk.attachments import MISSING, PICTURES, File, Unusable, load, prepare
from iphonedesk.ui.style import SUBTLE, icon
from iphonedesk.ui.widgets import OneLine, button, column, row

SMALL, LARGE = 22, 56


@dataclass(eq=False)
class Attached:
    """One attachment in the message box, a waiting message or a sent one."""

    name: str
    file: File | None = None  # None while it is read, and for a message from an earlier session
    gone: bool = False  # Removed before it was read
    stop: Callable | None = None  # Ends the process that reads a document.

    def discard(self):
        self.gone = True
        if stop := self.stop:
            stop()

    def reading(self, stop):
        self.stop = stop
        if self.gone:
            stop()

    @property
    def thumb(self):
        return self.file.thumb if self.file else None


class Preparer(QObject):
    """Read files off the UI thread. Decode one at a time, because two large photos can need a gigabyte."""

    done = Signal(object, object)

    def __init__(self, parent):
        super().__init__(parent)
        self.lock = threading.Lock()
        self.closed = False
        self.item = None

    def close(self):
        """Wait for the picture being decoded and start no other. Qt crashes if it goes on after the app."""
        self.closed = True
        if item := self.item:
            item.discard()
        self.lock.acquire(timeout=5)

    def start(self, item, source):
        lock, done = self.lock, self.done

        def run():
            try:
                data = load(source)  # Can wait for a download, so don't hold up the others.
                with lock:
                    if self.closed or item.gone:
                        return
                    self.item = item
                    result = prepare(data, item.reading)
                    item.stop = None
            except Unusable as error:
                result = str(error)
            except Exception:  # noqa: BLE001 - a strange file must never leave the chat waiting
                result = MISSING
            with suppress(RuntimeError):  # The window may have closed in the meantime.
                done.emit(item, result)

        threading.Thread(target=run, name="Chat attachment", daemon=True).start()


def short(name, room=26):
    """A name for a notice. A long one without spaces would widen the window."""
    return name if len(name) <= room else name[: room - 10] + "…" + name[-9:]


def _rounded(image, size):
    """Two pixels for each one, so that the picture stays sharp on a scaled display."""
    canvas = QPixmap(size * 2, size * 2)
    canvas.fill(Qt.GlobalColor.transparent)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    shape = QPainterPath()
    shape.addRoundedRect(QRectF(canvas.rect()), size / 3, size / 3)
    painter.setClipPath(shape)
    painter.drawImage(canvas.rect(), image)
    painter.end()
    canvas.setDevicePixelRatio(2)
    return canvas


def _mark(item):
    """The picture itself, or a symbol for a file."""
    mark = QLabel()
    if isinstance(item.thumb, QImage):
        mark.setPixmap(_rounded(item.thumb, SMALL))
    else:
        symbol = "image" if Path(item.name).suffix.lower() in PICTURES else "file"
        mark.setPixmap(icon(symbol, SUBTLE).pixmap(16, 16))
    return mark


def _chip(item, height):
    chip = QWidget()
    chip.setObjectName("attachment")
    chip.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
    chip.setFixedHeight(height)
    layout = row(chip, (3 if item.thumb else 6, 0, 6, 0), 4)
    layout.addWidget(_mark(item))
    layout.addWidget(OneLine(item.name), 1)
    return chip


class Strip(QScrollArea):
    """What the next message carries. The names share one row, which scrolls only when it is too full."""

    HEIGHT = 28

    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.setWidgetResizable(True)
        self.setFixedHeight(self.HEIGHT)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.hide()

    def display(self, items):
        focus = self.window().focusWidget()
        if focus and self.isAncestorOf(focus):
            # Otherwise Qt picks the hidden box that types on the iPhone.
            self.panel.editor.setFocus()
        if old := self.takeWidget():
            old.hide()
            old.deleteLater()  # A click on one of its buttons may have brought us here.
        self.setVisible(bool(items))
        if not items:
            return
        content = QWidget()
        content.setObjectName("transcript")
        layout = row(content, gap=3)
        for item in items:
            layout.addWidget(self._entry(item), 1000)
        layout.addStretch(1)  # Takes only what is left once every name is complete.
        self.setWidget(content)

    def _entry(self, item):
        ui = self.panel.ui
        chip = _chip(item, self.HEIGHT)
        chip.layout().setContentsMargins(3 if item.thumb else 6, 0, 1, 0)
        chip.layout().setSpacing(2)
        name = chip.findChild(OneLine)
        chip.setMinimumWidth(43)  # Five of them fit the narrowest chat.
        chip.setMaximumWidth(name.fontMetrics().horizontalAdvance(name.source) + 56)
        if not item.file:
            name.setEnabled(False)
            chip.setToolTip(ui("읽는 중…"))
        remove = button("close", "첨부 취소", lambda: self.panel.detach(item), color=SUBTLE)
        remove.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        remove.setFixedSize(17, 22)
        remove.setIconSize(QSize(11, 11))
        remove.setToolTip(ui("첨부 취소"))
        remove.setAccessibleName(ui("첨부 취소") + " · " + item.name)
        chip.layout().addWidget(remove)
        return chip

    def wheelEvent(self, event):
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() - (event.angleDelta().y() or event.angleDelta().x()))
        event.accept()


class Sent(QWidget):
    """Above the user's message. Only the names are saved, so an old message has no pictures."""

    def __init__(self, items, width):
        super().__init__()
        layout = column(self, (0, 5, 0, 1), 4)
        side = Qt.AlignmentFlag.AlignRight
        if pictures := [item for item in items if item.thumb]:
            line = row(None, gap=4)
            for item in pictures:
                line.addWidget(self._picture(item, (width - 4 * (len(pictures) - 1)) // len(pictures)))
            layout.addLayout(line)
            layout.setAlignment(line, side)
        for item in items:
            if not item.thumb:
                chip = _chip(item, 26)
                name = chip.findChild(OneLine)
                name.setFixedWidth(min(name.fontMetrics().horizontalAdvance(name.source) + 4, width - 40))
                layout.addWidget(chip, 0, side)

    @staticmethod
    def _picture(item, room):
        picture = QLabel()
        picture.setPixmap(_rounded(item.thumb, min(LARGE, room)))
        picture.setToolTip(item.name.replace("<", "‹"))
        picture.setAccessibleName(item.name)
        return picture
