"""Shared, offline fixtures. Qt windows stay off screen and devices use test doubles."""

import asyncio
import os
import unittest
from functools import cache
from pathlib import Path
from unittest.mock import AsyncMock, patch

import av
from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QWidget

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


class _WindowGuard(QObject):
    """Catch an unexpected top-level widget before Qt maps it to the desktop."""

    def __init__(self):
        super().__init__()
        self.unexpected = []

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow():
            hidden = Qt.WidgetAttribute.WA_DontShowOnScreen
            if not obj.testAttribute(hidden):
                obj.setAttribute(hidden)
                self.unexpected.append(type(obj).__name__)
                if isinstance(obj, (QDialog, QMenu)):
                    QTimer.singleShot(0, obj.close)
        return False


class WindowTestCase(unittest.TestCase):
    """Keep QSettings and discovery mocked until the hidden window is destroyed."""

    def send_to_tray(self):
        """What the × button does when the system tray is available."""
        self.window.stop_for_background()
        self.window.hide()

    @classmethod
    def setUpClass(cls):
        cls.app = desktop_app()

    def setUp(self):
        guard = _WindowGuard()
        self.app.installEventFilter(guard)
        self.addCleanup(self.app.removeEventFilter, guard)
        self.addCleanup(self.assertEqual, guard.unexpected, [], "Unexpected on-screen test windows")
        # Even an unmapped HWND can be activated explicitly.
        activate = self.enterContext(patch.object(QWidget, "activateWindow"))
        self.addCleanup(activate.assert_not_called)
        self.enterContext(patch("iphonedesk.ui.language.windows_language", return_value="ko"))
        self.enterContext(patch("iphonedesk.device.profile.registered", return_value=False))
        self.settings = self.enterContext(patch("iphonedesk.ui.window.QSettings")).return_value
        self.settings.contains.return_value = False
        self.settings.value.return_value = None
        self.engine = Engine()

    def open_window(self, size=None, *, local_stats_port=None):
        self.window = Window(self.engine, local_stats_port=local_stats_port)
        self.window.wts = True  # Simulate the session notification subscription made by run_window.
        self.addCleanup(self._close_window)
        # showFullScreen() can activate even an unmapped HWND. Keep focus local to Qt.
        self.window.setWindowFlag(Qt.WindowType.WindowDoesNotAcceptFocus)
        self.window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        if size:
            self.window.resize(*size)
        self.window.show()
        self.app.processEvents()

    def assert_offscreen(self, window):
        self.assertTrue(window.isWindow() and window.isVisible())
        self.assertTrue(window.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen))
        if self.app.platformName() == "windows":
            import win32gui

            hwnd = int(window.winId())
            self.assertFalse(win32gui.IsWindowVisible(hwnd))
            self.assertNotEqual(win32gui.GetActiveWindow(), hwnd)
            self.assertNotEqual(win32gui.GetFocus(), hwnd)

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
