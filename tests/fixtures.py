"""Shared, offline fixtures. Qt windows stay off screen and devices use test doubles."""

import asyncio
import os
import unittest
from functools import cache
from pathlib import Path
from unittest.mock import AsyncMock, patch

import av
from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication

from iphonedesk.device.link import CoverState
from iphonedesk.engine import Engine
from iphonedesk.ui.window import Window


@cache
def desktop_app():
    """Use the same widget style and installed UI fonts in each offline suite."""
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    if os.name == "nt" and app.platformName() == "offscreen" and not QFontDatabase.families():
        # The Windows offscreen plugin can expose zero system fonts. Without
        # these faces Qt measures every character as a square missing glyph.
        fonts = Path(os.environ["SystemRoot"]) / "Fonts"
        for face in ("segoeui.ttf", "seguisb.ttf", "segoeuib.ttf", "malgun.ttf", "malgunbd.ttf"):
            QFontDatabase.addApplicationFont(str(fonts / face))
        if not QFontDatabase.families():
            raise RuntimeError("The Qt offscreen plugin could not load Windows UI fonts")
    return app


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
        cls.app = desktop_app()

    def setUp(self):
        self.enterContext(patch("iphonedesk.ui.language.windows_language", return_value="ko"))
        self.enterContext(patch("iphonedesk.device.wireless.registered", return_value=False))
        self.settings = self.enterContext(patch("iphonedesk.ui.window.QSettings")).return_value
        self.settings.contains.return_value = False
        self.settings.value.return_value = None
        self.engine = Engine()

    def open_window(self, size=None, *, local_stats_port=None):
        self.window = Window(self.engine, local_stats_port=local_stats_port)
        self.window.wts = True  # Simulate the session notification subscription made by run_window.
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
