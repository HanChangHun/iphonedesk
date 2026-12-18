"""Shared, offline fixtures. Qt windows stay off screen and devices use test doubles."""

import asyncio
import unittest
from unittest.mock import AsyncMock, patch

import av
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from iphonedesk.device.link import CoverState
from iphonedesk.engine import Engine
from iphonedesk.ui.window import Window


def app_screen():
    cover = CoverState()
    cover.update({"lockScreenVisible": False, "standByVisible": False})
    return cover


def video_frame():
    frame = av.VideoFrame(402, 874, "bgra")
    plane = frame.planes[0]
    plane.update(b"\x18\x30\x72\xff" * (plane.buffer_size // 4))
    return (frame, 402, 874, 0)


def service_context():
    context = AsyncMock()
    return context, context.__aenter__.return_value


async def stop_task(task):
    task.cancel()
    await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 2)


class WindowTestCase(unittest.TestCase):
    """Keep QSettings and discovery mocked until the hidden window is destroyed."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")

    def setUp(self):
        self.enterContext(patch("iphonedesk.ui.language.windows_language", return_value="ko"))
        self.enterContext(patch("iphonedesk.device.wireless.registered", return_value=False))
        self.settings = self.enterContext(patch("iphonedesk.ui.window.QSettings")).return_value
        self.settings.contains.return_value = False
        self.settings.value.return_value = None
        self.engine = Engine()

    def open_window(self, size=None):
        self.window = Window(self.engine)
        self.addCleanup(self._close_window)
        self.window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        if size:
            self.window.resize(*size)
        self.window.show()
        self.app.processEvents()

    def _close_window(self):
        self.window.hide()
        self.window.deleteLater()
        self.app.processEvents()


class InputWindowTestCase(WindowTestCase):
    """Capture actions submitted by the Qt controls without sending them to a phone."""

    def setUp(self):
        super().setUp()
        self.events = []
        self.engine.send = lambda *action: self.events.append(action)
        self.open_window((446, 969))
        self.view = self.window.view
