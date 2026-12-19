"""Ordering and timing of PC text relative to touch and IME events."""

import warnings

from PySide6.QtCore import QEvent
from PySide6.QtGui import QInputMethodEvent, QKeyEvent
from PySide6.QtTest import QTest

from iphonedesk.ui.keyboard import SHIFT, K
from iphonedesk.ui.screen import LEFT
from tests.fixtures import InputWindowTestCase, video_frame


class KeyboardTests(InputWindowTestCase):
    def setUp(self):
        super().setUp()
        self.engine.enabled = self.engine.running = True
        self.window.status("live", "USB")
        self.view.frame(video_frame())
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            self.app.setActiveWindow(self.window)
        self.view.setFocus()
        self.app.processEvents()
        self.view.grab()
        self.point = self.view.rect_on_screen.center().toPoint()
        self.kb = self.window.pc
        self.assertTrue(self.kb.hasFocus())

    def test_first_shifted_character_waits_for_touch_release(self):
        QTest.mousePress(self.view, LEFT, pos=self.point)
        self.app.sendEvent(self.kb, QKeyEvent(QEvent.Type.KeyPress, K.Key_S, SHIFT, "S"))
        self.kb.timer.timeout.emit()
        self.assertEqual([e[0] for e in self.events], ["down"])
        self.assertEqual(self.kb.text(), "S")
        self.assertTrue(self.kb.timer.isActive())
        QTest.mouseRelease(self.view, LEFT, pos=self.point)
        self.kb.timer.timeout.emit()
        self.assertEqual([e[0] for e in self.events], ["down", "up", "typing"])
        self.assertEqual(self.events[-1], ("typing", "S"))
        self.assertFalse(self.kb.timer.isActive())

    def test_focus_loss_while_waiting_for_release_keeps_text_local(self):
        QTest.mousePress(self.view, LEFT, pos=self.point)
        QTest.keyClicks(self.kb, "search")
        self.kb.timer.timeout.emit()
        self.window.show_editor()
        self.window.hide_editor()
        self.kb.auto_send()
        self.assertTrue(self.kb.paused)
        self.assertFalse(self.kb.timer.isActive())
        self.assertEqual(self.kb.text(), "search")
        self.assertEqual([e[0] for e in self.events], ["down", "up"])

    def test_long_press_does_not_send_into_a_changed_target(self):
        QTest.mousePress(self.view, LEFT, pos=self.point)
        QTest.keyClicks(self.kb, "draft")
        self.kb.timer.timeout.emit()
        self.kb.timer.timeout.emit()
        QTest.mouseRelease(self.view, LEFT, pos=self.point)
        self.kb.auto_send()
        self.assertTrue(self.kb.paused)
        self.assertFalse(self.kb.timer.isActive())
        self.assertEqual(self.kb.text(), "draft")
        self.assertEqual([e[0] for e in self.events], ["down", "up"])
        QTest.keyClick(self.kb, K.Key_Return)
        self.assertEqual(self.events[-1], ("typing", "draft"))

    def test_quicker_ascii_batch_does_not_commit_the_next_ime_initial(self):
        QTest.keyClicks(self.kb, "Seoul3!")
        self.assertTrue(self.kb.timer.isActive())
        self.assertLess(self.kb.timer.interval(), 180)
        self.app.sendEvent(self.kb, QInputMethodEvent("ㅅ", []))
        self.assertFalse(self.kb.timer.isActive())
        self.app.sendEvent(self.kb, QInputMethodEvent("서", []))
        self.assertEqual(self.kb.timer.interval(), 420)
        confirmed = QInputMethodEvent("", [])
        confirmed.setCommitString("서")
        self.app.sendEvent(self.kb, confirmed)
        self.kb.timer.timeout.emit()
        self.assertEqual(self.events, [("typing", "Seoul3!서")])
