"""The draft can move without changing the phone's layout or sending any input."""

from PySide6.QtTest import QTest

from iphonedesk.media.session import State
from iphonedesk.ui.keyboard import K
from iphonedesk.ui.screen import LEFT
from tests.fixtures import InputWindowTestCase, video_frame


class ComposerTests(InputWindowTestCase):
    def setUp(self):
        super().setUp()
        self.engine.enabled = self.engine.running = True
        self.window.status("live", "Wi-Fi  ·  iOS 27")
        self.view.frame(video_frame())
        self.app.processEvents()

    def test_move_keeps_selection_and_touch_mapping_and_clears_the_previous_area(self):
        w = self.window
        w.compose()
        w.field.setText("서울 Seoul")
        w.field.setSelection(3, 5)
        for width, height in ((322, 442), (446, 969), (850, 520)):
            w.resize(width, height)
            self.app.processEvents()
            self.view.grab()
            before = self.view.geometry(), self.view.rect_on_screen
            lower = w.input_bar.geometry()
            self.assertIs(w.childAt(lower.center()), w.field)
            QTest.mouseClick(w.move_btn, LEFT)
            self.app.processEvents()
            self.view.grab()
            upper = w.input_bar.geometry()
            self.assertLess(upper.bottom(), self.view.geometry().center().y())
            self.assertTrue(self.view.geometry().contains(upper))
            self.assertIs(w.childAt(lower.center()), self.view)
            self.assertIs(w.childAt(upper.center()), w.field)
            self.assertEqual((self.view.geometry(), self.view.rect_on_screen), before)
            self.assertEqual(w.field.selectedText(), "Seoul")
            self.assertIs(w.focusWidget(), w.field)
            self.assertEqual(w.move_btn.accessibleName(), "작성창을 아래로 이동")
            QTest.mouseClick(w.move_btn, LEFT)
            self.assertEqual(w.input_bar.geometry(), lower)
        self.assertFalse(self.events)

    def test_keyboard_move_does_not_submit_and_auto_preview_stays_below(self):
        w = self.window
        w.set_language("en")
        self.assertIn("Enter", w.text_btn.toolTip())
        menu = w.make_menu()
        self.addCleanup(menu.deleteLater)
        controls = next(a.menu() for a in menu.actions() if a.text() == "Input and control")
        next(a for a in controls.actions() if a.text() == "Compose\tCtrl+K").trigger()
        w.field.setText("draft")
        QTest.keyClick(w.field, K.Key_Tab)
        self.assertIs(w.focusWidget(), w.move_btn)
        for key in (K.Key_Return, K.Key_Enter, K.Key_Space):
            QTest.keyClick(w.move_btn, key)
            self.assertIs(w.focusWidget(), w.move_btn)
        self.assertEqual(w.move_btn.toolTip(), "Move composer to bottom")
        QTest.keyClick(w.move_btn, K.Key_Escape)
        self.assertTrue(w.composer.isHidden())
        self.assertEqual(w.field.text(), "draft")
        w.pc.setText("automatic")
        self.assertGreater(w.input_bar.y(), self.view.geometry().center().y())
        self.assertFalse(self.events)

    def test_top_position_leaves_recording_notice_and_toast_visible(self):
        w = self.window
        w.resize(322, 442)
        w.compose()
        w.toast("Test")
        w.move_btn.click()
        w.media_ui.changed(self.engine.generation, State(True, "on"))
        self.app.processEvents()
        badge = w.media_ui.badge
        self.assertLess(badge.mapTo(w, badge.rect().bottomLeft()).y(), w.input_bar.y())
        self.assertLess(w.input_bar.geometry().bottom(), w.message.y())
        w.move_btn.click()
        self.assertLess(w.message.geometry().bottom(), w.input_bar.y())

    def test_connection_tooltip_escapes_text_without_changing_accessible_label(self):
        w = self.window
        status = "Wi-Fi  ·  iOS <em>sample</em> & test"
        w.status("live", status)
        self.assertNotIn("<", w.dot.toolTip())
        self.assertIn("&lt;em&gt;sample&lt;/em&gt; &amp; test", w.dot.toolTip())
        self.assertIn(status, w.dot.accessibleName())

    def test_route_and_exit_hint_follow_language_width_and_session(self):
        w = self.window
        for code, stop in (("en", "Stop sharing"), ("ko", "화면 공유 종료")):
            w.set_language(code)
            for width in (364, 322, 446):
                w.resize(width, 580)
                self.app.processEvents()
                self.assertEqual(w.width(), width)
                self.assertIn("Wi-Fi", w.dot.accessibleName())
                self.assertIn(stop, w.more.toolTip())
                self.assertEqual(w.dot.text(), "" if width == 322 else "Wi-Fi")
                self.assertLess(w.dot.geometry().right(), w.pin.x())
        w.status("live", "USB  ·  iOS 27")
        self.assertEqual(w.dot.text(), "USB")
        w.status("off", "")
        self.assertFalse(w.dot.text())
        self.assertNotIn("USB", w.dot.toolTip())
        self.assertNotIn("화면 공유 종료", w.more.toolTip())
