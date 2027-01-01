"""Offline checks for the unlock offer, its permission and the passcode sheet."""

import ctypes
import warnings
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from PySide6.QtCore import QPoint, QPointF, QRect, QSettings, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QInputMethodQueryEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLineEdit, QPlainTextEdit, QPushButton, QWidget

from iphonedesk.device.link import CoverState
from iphonedesk.ui import passcode as ui
from iphonedesk.ui.keyboard import K
from iphonedesk.ui.preferences import Switch
from iphonedesk.ui.widgets import DeskDialog
from iphonedesk.unlock import FACE_ID
from tests.fixtures import WindowTestCase, video_frame

PHONE, OTHER = "a" * 64, "b" * 64
LEFT = Qt.MouseButton.LeftButton


class UnlockUITests(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.stored = {}
        self.settings.value.side_effect = lambda key, default=None, **_: self.stored.get(key, default)
        self.settings.setValue.side_effect = self.stored.__setitem__
        self.settings.remove.side_effect = lambda key: self.stored.pop(key, None)
        self.settings.status.return_value = QSettings.Status.NoError
        self.open_window((446, 940))
        self.offer = self.window.passcode
        self.sent = []
        self.engine.unlock = self.sent.append
        self.share()

    def share(self, target=PHONE, *, view_only=False):
        self.engine.change(True, "usb", target, view_only=view_only)
        self.engine.running = True
        self.cover = CoverState()
        self.engine.inputs = NS(
            active=lambda: self.engine.running and not self.engine.view_only, mirror=NS(cover=self.cover)
        )
        self.screen("app")
        self.engine.status.emit(self.engine.generation, "live", "USB  ·  iOS 27.0")
        self.window.view.frame(video_frame())
        self.follow()

    def screen(self, kind):
        self.cover.update({"lockScreenVisible": kind != "app", "standByVisible": False})
        self.cover.display({"backlightState": "inactiveOn"})
        if kind != "asleep":
            self.cover.display({"backlightState": "activeOn"})
            self.cover.update({"lockScreenVisible": kind != "app", "standByVisible": False})
        self.engine.paused = kind == "asleep"

    def on_screen(self, widget):
        return QRect(widget.mapTo(self.window, QPoint()), widget.size())

    def follow(self):
        self.window.refresh()
        self.app.processEvents()

    def lock(self, kind="locked"):
        self.screen(kind)
        self.follow()

    def answer(self, accept):
        questions = []

        def ask(dialog):
            questions.append(dialog)
            return accept() if callable(accept) else accept

        with patch.object(DeskDialog, "ask", ask):
            QTest.mouseClick(self.offer.unlock_btn, LEFT)
        return questions

    def open_sheet(self):
        self.stored["passcodeUnlock/" + PHONE] = True
        self.lock()
        QTest.mouseClick(self.offer.unlock_btn, LEFT)
        self.app.processEvents()
        return self.offer.sheet

    def submit(self, text="123456"):
        sheet = self.offer.sheet
        sheet.field.setText(text)
        QTest.keyClick(sheet.field, K.Key_Return)
        return self.sent[-1]

    def end_try(self, stage="refused", *, sent=True):
        attempt = self.submit()
        attempt.sent = sent
        self.engine.unlock_changed.emit(attempt, stage)

    def test_offer_appears_only_while_asleep_or_locked_without_moving_anything(self):
        for size in ((446, 940), (322, 442), (260, 442), (275, 595)):
            self.window.resize(*size)
            self.lock("app")
            before = self.window.geometry(), self.window.view.geometry()
            self.assertFalse(self.offer.unlock_btn.isVisible())
            self.assertTrue(self.window.navigation.isVisible())
            home = self.on_screen(self.window.home_btn)
            for kind in ("locked", "asleep"):
                self.lock(kind)
                self.assertTrue(self.offer.unlock_btn.isVisible() and self.offer.unlock_btn.isEnabled())
                self.assertEqual(self.window.home_btn.isEnabled(), kind == "locked")
                self.assertEqual((self.window.geometry(), self.window.view.geometry()), before)
                # A click meant for Home must never hit the button that replaced its neighbours.
                self.assertTrue(self.window.home_btn.isVisible())
                self.assertEqual(self.on_screen(self.window.home_btn), home)
                self.assertGreater(self.on_screen(self.offer.unlock_btn).left(), home.right() + 4)
                self.assertFalse(self.window.switch_btn.isVisible())
        self.lock("app")
        self.assertTrue(self.window.switch_btn.isVisible())
        self.assertFalse(self.offer.unlock_btn.isVisible())
        self.assertTrue(self.window.navigation.isVisible())

    def test_dragging_up_the_lock_screen_is_always_the_unlock_swipe(self):
        view, actions = self.window.view, []
        self.engine.send = lambda *action: actions.append(action[0])
        for size in ((446, 940), (401, 503)):
            self.window.resize(*size)
            self.lock()
            view.grab()
            rect = view.rect_on_screen
            for x, y, hold, expected in (
                (0.5, 0.995, False, ["home"]),
                # Holding still at the end opens the app switcher elsewhere.
                (0.5, 0.995, True, ["home"]),
                # Between the flashlight and the camera, where nothing else can be meant.
                (0.45, 0.9, False, ["home"]),
                (0.5, 0.6, False, ["down", "move", "up"]),
                (0.19, 0.9, False, ["down", "move", "up"]),
            ):
                with self.subTest(size=size, x=x, y=y, hold=hold):
                    actions.clear()
                    start = QPoint(round(rect.x() + x * rect.width()), int(rect.y() + y * rect.height()))
                    end = start - QPoint(0, round(rect.height() / 3))
                    QTest.mousePress(view, LEFT, pos=start)
                    QTest.mouseMove(view, end)
                    if hold:
                        QTest.qWait(view.edge_rest.interval() + 80)
                        view.grab()
                    QTest.mouseRelease(view, LEFT, pos=end)
                    self.assertEqual(actions, expected)
            # A tap there is still a tap.
            actions.clear()
            QTest.mouseClick(
                view,
                LEFT,
                pos=(rect.topLeft() + QPointF(0.5, 0.9 * rect.height())).toPoint()
                + QPoint(round(rect.width() / 2), 0),
            )
            self.assertEqual(actions, ["down", "up"])
        self.lock("app")
        actions.clear()
        start = QPoint(round(rect.center().x()), int(rect.y() + 0.9 * rect.height()))
        QTest.mousePress(view, LEFT, pos=start)
        QTest.mouseRelease(view, LEFT, pos=start)
        self.assertEqual(actions, ["down", "up"])
        self.assertEqual(view.edge_mode, "")

    def test_offer_is_no_larger_than_its_text(self):
        for width in (322, 401, 446, 900):
            self.window.resize(width, 503)
            self.lock()
            button = self.offer.unlock_btn
            self.assertEqual((button.width(), button.height()), (button.sizeHint().width(), 30))
            self.assertEqual(button.text() == ui.SHORT[ui.UNLOCK], width < 900)
            self.assertEqual(button.accessibleName(), ui.UNLOCK)
            self.assertFalse(self.window.switch_btn.isVisible() or self.window.text_btn.isVisible())

    def test_offer_fits_beside_home_in_every_layout_language_and_width(self):
        w, button = self.window, self.offer.unlock_btn
        layouts = (
            ("notifications", "control_center", "home", "switcher", "compose"),
            ("home", "back", "rotate", "capture", "chat"),
            ("notifications", "control_center", "switcher", "compose", "home"),
            ("hidden", "hidden", "home", "hidden", "hidden"),
            ("back", "hidden", "hidden", "hidden", "hidden"),
        )
        self.lock()
        for width in (260, 270, 322, 446, 900):
            for language in ("ko", "en"):
                w.set_language(language)
                for order in layouts:
                    for failures in (0, 3):
                        self.offer.set_failures(PHONE, failures)
                        w.set_bottom_order(order)
                        w.resize(width, 700)
                        self.follow()
                        with self.subTest(width=width, language=language, order=order, failures=failures):
                            self.assertGreaterEqual(button.width(), button.sizeHint().width())
                            self.assertTrue(button.parentWidget().rect().contains(button.geometry()))
                            for control in w.bottom_buttons.values():
                                if control.isVisible():
                                    self.assertFalse(
                                        self.on_screen(control).intersects(self.on_screen(button))
                                    )
                            self.assertEqual(w.home_btn.isVisible(), "home" in order)

    def test_notification_center_and_view_only_get_no_offer(self):
        self.cover.update({"lockScreenVisible": True, "standByVisible": False})
        self.follow()
        self.assertFalse(self.offer.unlock_btn.isVisible())
        self.assertTrue(self.window.navigation.isVisible())
        self.share(view_only=True)
        self.lock()
        self.assertFalse(self.offer.unlock_btn.isVisible())
        menu = self.window.settings_actions()
        self.addCleanup(menu.deleteLater)
        self.assertNotIn(ui.UNLOCK, [a.text() for a in menu.actions()])

    def test_hidden_buttons_still_leave_a_way_to_unlock(self):
        self.window.set_bottom_order(("hidden",) * 5)
        self.follow()
        before = self.window.view.geometry()
        self.lock()
        self.assertTrue(self.offer.side_btn.isVisible())
        self.assertFalse(self.window.record_btn.isVisible() or self.offer.unlock_btn.isVisible())
        self.assertEqual(self.window.view.geometry(), before)
        self.window.toggle_sidebar()
        self.assertTrue(self.offer.unlock_btn.isVisible())
        self.assertFalse(self.window.home_btn.isVisible())
        self.lock("app")
        self.assertFalse(self.offer.unlock_btn.isVisible() or self.offer.side_btn.isVisible())
        self.assertFalse(self.window.record_btn.isHidden())

    def test_permission_is_asked_once_and_belongs_to_one_phone(self):
        self.lock()
        self.assertEqual(len(self.answer(False)), 1)
        self.assertIsNone(self.offer.sheet)
        self.assertNotIn("passcodeUnlock/" + PHONE, self.stored)
        self.assertEqual(len(self.answer(True)), 1)
        self.assertIs(self.stored["passcodeUnlock/" + PHONE], True)
        self.assertTrue(self.offer.sheet.isVisible())
        self.offer.close()
        self.assertEqual(self.answer(True), [])
        self.offer.close()
        self.share(OTHER)
        self.lock()
        self.assertEqual(len(self.answer(False)), 1)

    def test_late_answer_never_applies_to_another_phone_or_after_windows_locks(self):
        def other_phone():
            self.engine.target = OTHER
            return True

        def windows_lock():
            self.window.revoke_session()
            return True

        for change in (other_phone, windows_lock):
            self.share()
            self.lock()
            self.assertEqual(len(self.answer(change)), 1)
            self.assertIsNone(self.offer.sheet)
            self.assertFalse([key for key in self.stored if key.startswith("passcodeUnlock/")])
            self.app.processEvents()

    def swipe(self, generation=None):
        """The engine saw the passcode screen open after a swipe up."""
        self.engine.passcode_shown.emit(self.engine.generation if generation is None else generation)
        self.app.processEvents()

    def test_sheet_takes_the_place_of_the_missing_keypad_after_a_swipe(self):
        w = self.window
        self.lock()
        self.enterContext(patch.object(w, "isActiveWindow", return_value=True))
        self.swipe()
        # Without the permission it only says where to click.
        self.assertIsNone(self.offer.sheet)
        self.assertEqual(w.toast_source, ui.HINT)
        self.stored["passcodeUnlock/" + PHONE] = True

        def no_sheet(**options):
            self.swipe(**options)
            self.assertIsNone(self.offer.sheet)

        with patch.object(w, "isActiveWindow", return_value=False):
            no_sheet()
        with patch.object(ui.QApplication, "activePopupWidget", return_value=w):
            no_sheet()
        no_sheet(generation=self.engine.generation - 1)
        self.stored["passcodeFailures/" + PHONE] = 3
        no_sheet()
        self.stored.pop("passcodeFailures/" + PHONE)
        self.lock("app")
        no_sheet()
        self.lock()
        self.swipe()
        sheet = self.offer.sheet
        self.assertTrue(sheet.isVisible())
        QTest.keyClicks(sheet.field, "12")
        self.swipe()
        self.assertIs(self.offer.sheet, sheet)
        self.assertEqual(sheet.field.text(), "12")
        # The report of the same swipe can still be on its way when the user closes the sheet.
        sheet.reject()
        no_sheet()
        self.offer.closed_at -= FACE_ID
        self.swipe()
        self.assertIsNotNone(self.offer.sheet)
        self.offer.sheet.reject()
        self.lock("app")

    def test_sheet_never_interrupts_another_text(self):
        w = self.window
        self.stored["passcodeUnlock/" + PHONE] = True
        self.lock()
        self.enterContext(patch.object(w, "isActiveWindow", return_value=True))
        message, search = QPlainTextEdit(w), QLineEdit(w)
        w.chat = NS(editor=message, has_focus=message.hasFocus)
        self.addCleanup(setattr, w, "chat", None)
        for editor, write in ((message, message.setPlainText), (search, search.setText)):
            editor.show()
            editor.setFocus()
            write("draft")
            w.message.hide()
            self.swipe()
            self.assertIsNone(self.offer.sheet)
            self.assertEqual((w.message.isHidden(), w.toast_source), (False, ui.HINT))
            # The cursor often stays in an empty box after the last message.
            write("")
            self.swipe()
            self.offer.sheet.reject()
            self.offer.closed_at = 0.0

    def test_keys_typed_on_the_lock_screen_go_to_the_sheet_and_nowhere_else(self):
        w, actions = self.window, []
        self.engine.send = lambda *action: actions.append(action)
        for pc_mode in (True, False):
            w.pc_mode = pc_mode
            for kind in ("locked", "asleep"):
                with self.subTest(pc_mode=pc_mode, kind=kind):
                    self.stored.clear()
                    self.lock(kind)
                    w.update_composition()
                    w.view.setFocus()
                    # Even with the keyboard focus that an offscreen window never gets.
                    with patch.object(w.pc, "hasFocus", return_value=True):
                        QTest.keyClicks(w.focusWidget(), " 12")
                        QTest.keyClick(w.focusWidget(), K.Key_Hangul)
                        QTest.qWait(200)
                    self.assertIsNone(self.offer.sheet)
                    self.assertTrue(w.composer.isHidden())
                    self.assertEqual(w.toast_source, ui.HINT)
                    self.stored["passcodeFailures/" + PHONE] = 3
                    self.follow()
                    QTest.keyClicks(w.focusWidget(), "1")
                    self.assertEqual(w.toast_source, ui.BLOCKED)
                    self.stored.clear()
                    self.stored["passcodeUnlock/" + PHONE] = True
                    self.follow()
                    for first, text in (("1", "1"), (" ", ""), ("A", "A")):
                        QTest.keyClicks(w.focusWidget(), first)
                        sheet = self.offer.sheet
                        self.assertEqual(sheet.field.text(), text)
                        self.assertEqual((w.pc.text(), w.field.text(), actions), ("", "", []))
                        sheet.reject()
                    # Shortcuts and other keys keep their meaning.
                    QTest.keyClick(w.focusWidget(), K.Key_Left)
                    QTest.keyClick(w.focusWidget(), K.Key_A, Qt.KeyboardModifier.ControlModifier)
                    self.assertIsNone(self.offer.sheet)
                    actions.clear()
                    self.lock("app")
        QTest.keyClicks(w.focusWidget(), "a")
        self.assertIsNone(self.offer.sheet)

    def test_sleep_does_not_move_the_focus_into_the_docked_chat(self):
        w = self.window
        chat = QWidget(w)
        chat.disconnected = chat.suspend = chat.shutdown = chat.update_labels = lambda *_: None
        chat.editor, button = QPlainTextEdit(chat), QPushButton(chat)
        chat.has_focus = lambda: chat.isAncestorOf(w.focusWidget()) if w.focusWidget() else False
        w.chat = chat
        chat.client = NS(busy=False)
        self.addCleanup(setattr, w, "chat", None)
        chat.show()
        self.stored["passcodeUnlock/" + PHONE] = True

        w.view.setFocus()
        self.assertIs(w.focusWidget(), w.pc)
        with patch.object(w, "update_composition", side_effect=button.setFocus):
            w.hide_editor()
        self.assertFalse(chat.has_focus())
        # The same with text that is still waiting in the line. In an active window Qt goes on to the next
        # control when the focused one is hidden.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            self.app.setActiveWindow(w)
        w.setTabOrder(w.pc, button)
        for text in ("", "안녕"):
            w.update_composition()
            w.view.setFocus()
            w.pc.setText(text)
            self.engine.paused = True
            w.media_ui.interrupted(self.engine.generation, True)
            self.assertFalse(chat.has_focus())
            self.engine.paused = False
            w.media_ui.interrupted(self.engine.generation, False)
            self.assertIs(w.focusWidget(), w.pc)
        chat.editor.setFocus()
        w.hide_editor()
        self.assertTrue(chat.has_focus())

    def test_pc_keyboard_has_no_input_method_while_the_iphone_is_locked(self):
        def enabled():
            event = QInputMethodQueryEvent(Qt.InputMethodQuery.ImEnabled)
            self.app.sendEvent(self.window.pc, event)
            return event.value(Qt.InputMethodQuery.ImEnabled)

        self.assertTrue(enabled())
        self.lock()
        self.assertFalse(enabled())
        self.lock("app")
        self.assertTrue(enabled())
        self.lock()
        self.window._end_session()
        self.assertTrue(enabled())

    def test_real_question_does_not_accept_enter(self):
        self.lock()
        seen = []

        def look():
            dialog = self.app.activeModalWidget()
            seen.append(dialog.windowTitle())
            QTest.keyClick(dialog, K.Key_Return)

        QTimer.singleShot(0, look)
        self.offer.start()
        self.assertEqual(seen, ["이 iPhone의 암호를 PC에서 입력할까요?"])
        self.assertIsNone(self.offer.sheet)

    def test_settings_grant_and_withdraw_the_permission(self):
        self.lock("asleep")
        self.window.show_preferences()
        preferences = self.window.preferences

        def switch():
            self.app.processEvents()
            return next(s for s in preferences.findChildren(Switch) if s.text() == ui.UNLOCK)

        self.assertFalse(switch().isChecked())
        with patch.object(DeskDialog, "ask", return_value=True) as ask:
            switch().click()
        ask.assert_called_once_with()
        self.assertTrue(self.offer.allowed)
        self.assertTrue(switch().isChecked())
        self.offer.start()
        self.assertIsNotNone(self.offer.sheet)
        switch().click()
        self.assertFalse(self.offer.allowed)
        self.assertIsNone(self.offer.sheet)
        preferences.close()

    def test_submit_hands_the_keys_over_once_and_clears_the_field(self):
        sheet = self.open_sheet()
        self.assertEqual(sheet.field.echoMode(), QLineEdit.EchoMode.Password)
        clipboard = QGuiApplication.clipboard().text()
        attempt = self.submit("1234")
        self.assertEqual([bytes(key) for key in attempt.keys], [b"\x1e", b"\x1f", b"\x20", b"\x21"])
        self.assertFalse(attempt.enter)
        self.assertEqual((sheet.field.text(), sheet.field.isUndoAvailable()), ("", False))
        self.assertFalse(sheet.field.isEnabled() or sheet.send.isEnabled())
        QTest.keyClick(sheet.focusWidget() or sheet, K.Key_Space)
        sheet.submit()
        self.assertIs(self.offer.sheet, sheet)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(QGuiApplication.clipboard().text(), clipboard)
        self.assertFalse([value for value in self.stored.values() if "1234" in str(value)])
        for stage, text in ui.STAGES.items():
            self.engine.unlock_changed.emit(attempt, stage)
            self.assertEqual(sheet.status.text(), text)
        # The display switches off and on during a try. Neither the row nor the sheet may react.
        self.lock("asleep")
        self.lock()
        self.assertIs(self.offer.sheet, sheet)
        self.engine.unlock_changed.emit(attempt, "unlocked")
        self.assertIsNone(self.offer.sheet)

    def test_return_is_needed_except_for_four_or_six_digits(self):
        self.open_sheet()
        for text, enter in (("1234", False), ("123456", False), ("12345", True), ("abcd", True)):
            attempt = self.submit(text)
            self.assertIs(attempt.enter, enter)
            self.engine.unlock_changed.emit(attempt, "stopped")

    def test_unusable_text_is_refused_without_a_try(self):
        sheet = self.open_sheet()
        for text, message in (
            ("ㅂ123", ui.NOT_ASCII),
            ("１２３４", ui.NOT_ASCII),
            ("1" * 65, ui.TOO_LONG),
        ):
            sheet.field.setText(text)
            sheet.submit()
            self.assertEqual((sheet.status.text(), sheet.field.text()), (message, ""))
            self.assertTrue(sheet.field.isEnabled())
        sheet.submit()
        self.assertEqual(self.sent, [])

    def test_failure_keeps_an_empty_focused_field(self):
        sheet = self.open_sheet()
        for stage, sent, message in (
            ("refused", True, ui.REFUSED),
            ("stopped", True, ui.INTERRUPTED),
            ("stopped", False, ui.NOT_SENT),
        ):
            self.end_try(stage, sent=sent)
            self.assertEqual((sheet.status.text(), sheet.field.text()), (message, ""))
            self.assertTrue(sheet.field.isEnabled())
            self.assertIs(sheet.focusWidget(), sheet.field)
        self.assertEqual(self.offer.failures(PHONE), 2)

    def test_three_failures_end_the_offer_until_the_iphone_is_unlocked(self):
        sheet = self.open_sheet()
        for _ in range(3):
            self.end_try()
        self.assertEqual(sheet.status.text(), ui.EXHAUSTED)
        self.assertFalse(sheet.field.isEnabled() or sheet.send.isEnabled())
        self.follow()
        QTest.keyClick(sheet.focusWidget(), K.Key_Return)
        self.assertIsNone(self.offer.sheet)
        self.assertFalse(self.offer.unlock_btn.isEnabled())
        self.assertEqual(self.offer.unlock_btn.accessibleName(), ui.BLOCKED)
        self.offer.start()
        self.assertIsNone(self.offer.sheet)
        # Another iPhone has its own count, and reconnecting does not reset this one.
        self.stored["passcodeUnlock/" + OTHER] = True
        self.share(OTHER)
        self.lock()
        self.assertTrue(self.offer.unlock_btn.isEnabled())
        self.engine.target = PHONE
        self.lock()
        self.assertFalse(self.offer.unlock_btn.isEnabled())
        self.lock("app")
        self.lock()
        self.assertTrue(self.offer.unlock_btn.isEnabled())
        self.assertEqual(self.offer.failures(PHONE), 0)

    def test_canceled_try_still_counts_and_cannot_touch_a_new_sheet(self):
        self.open_sheet()
        old = self.submit()
        old.sent = True
        QTest.keyClick(self.offer.sheet, K.Key_Escape)
        self.assertIsNone(self.offer.sheet)
        self.assertTrue(old.cancelled)
        self.assertEqual(old.keys, [])
        sheet = self.open_sheet()
        self.engine.unlock_changed.emit(old, "stopped")
        self.assertEqual(self.offer.failures(PHONE), 1)
        self.assertEqual(sheet.status.text(), ui.PRIVATE)

    def test_everything_that_ends_the_share_clears_and_closes_the_sheet(self):
        w = self.window
        for end in (
            lambda: self.lock("app"),
            w.revoke_session,
            w.stop_for_background,
            w.deactivate,
            lambda: self.share(OTHER),
            lambda: self.engine.status.emit(self.engine.generation, "off", "연결 종료 중…"),
        ):
            for working in (False, True):
                self.engine.minimized = False
                self.share()
                sheet = self.open_sheet()
                attempt = self.submit() if working else None
                sheet.field.setText("123456")
                end()
                self.assertIsNone(self.offer.sheet)
                self.assertEqual(sheet.field.text(), "")
                if working:
                    self.assertTrue(attempt.cancelled)
                self.app.processEvents()

    def test_iphone_unlocked_in_another_way_closes_the_sheet(self):
        self.open_sheet()
        self.lock("app")
        self.assertIsNone(self.offer.sheet)
        self.assertFalse(self.offer.unlock_btn.isVisible())

    def type_on(self):
        """The user has not noticed yet that the sheet is gone."""
        actions = []
        self.engine.send = lambda *action: actions.append(action)
        self.assertIsNone(self.offer.sheet)
        target = self.window.focusWidget()
        QTest.keyClicks(target, "456")
        QTest.keyClick(target, K.Key_Return)
        QTest.qWait(200)
        return actions

    def test_rest_of_a_passcode_goes_nowhere_when_the_sheet_closes_by_itself(self):
        w = self.window
        for pc_mode in (True, False):
            w.pc_mode = pc_mode
            for typed in ("", "123"):
                self.lock("app")
                w.view.setFocus()
                sheet = self.open_sheet()
                QTest.keyClicks(sheet.field, typed)
                self.lock("app")
                self.assertEqual(self.type_on(), [])
                self.assertEqual((w.field.text(), w.pc.text()), ("", ""))
                self.assertEqual(w.toast_source, "iPhone 화면을 클릭하면 다시 입력할 수 있습니다.")
                # A picture that comes back must not take the focus along.
                w.media_ui.interrupted(self.engine.generation, False)
                self.assertEqual(self.type_on(), [])
                # Without a click in between, the next Lock Screen takes the passcode again.
                self.lock()
                QTest.keyClicks(w.focusWidget(), "12")
                self.assertEqual(self.offer.sheet.field.text(), "12")
                self.offer.sheet.reject()
        QTest.mouseClick(w.view, LEFT, pos=w.view.rect().center())
        self.assertIsNot(w.focusWidget(), w)

    def test_lost_link_while_typing_leaves_nothing_in_the_chat(self):
        w = self.window
        w.chat = chat = QLineEdit(w)
        chat.client = NS(busy=False)
        chat.disconnected = chat.suspend = chat.shutdown = lambda *_: None
        chat.update_labels = lambda: None
        chat.has_focus, chat.editor = chat.hasFocus, chat
        self.addCleanup(setattr, w, "chat", None)
        chat.show()
        for end in ("loading", "wait"):
            self.share()
            chat.setFocus()
            QTest.keyClicks(self.open_sheet().field, "123")
            if end == "wait":
                self.engine.wait_changed.emit(self.engine.generation, "reconnecting", "")
            else:
                self.engine.status.emit(self.engine.generation, end, "")
            self.app.processEvents()
            self.assertEqual(self.type_on(), [])
            self.assertEqual(chat.text(), "")

    def test_focus_returns_to_the_chat_after_cancel_and_after_unlocking(self):
        w = self.window
        editor = QLineEdit(w)
        w.chat = NS(editor=editor)
        self.addCleanup(setattr, w, "chat", None)
        editor.show()
        for unlocked in (False, True):
            editor.setFocus()
            sheet = self.open_sheet()
            if unlocked:
                self.engine.unlock_changed.emit(self.submit(), "unlocked")
            else:
                QTest.keyClick(sheet, K.Key_Escape)
            self.assertIsNone(self.offer.sheet)
            self.assertIs(w.focusWidget(), editor)
        w.view.setFocus()
        self.open_sheet().reject()
        self.assertIsNot(w.focusWidget(), editor)

    def test_reconnecting_lock_monitor_keeps_the_sheet(self):
        sheet = self.open_sheet()
        QTest.keyClicks(sheet.field, "123")
        self.cover.update({})
        self.follow()
        self.assertIs(self.offer.sheet, sheet)
        self.assertEqual(sheet.field.text(), "123")

    def test_space_never_starts_a_passcode(self):
        field = self.open_sheet().field
        QTest.keyClicks(field, "  12 3")
        self.assertEqual(field.text(), "12 3")

    def test_field_works_without_an_input_method(self):
        field = self.open_sheet().field
        QTest.keyClicks(field, "aB1!")
        self.assertEqual(field.text(), "aB1!")
        queries = Qt.InputMethodQuery
        event = QInputMethodQueryEvent(
            queries.ImEnabled | queries.ImSurroundingText | queries.ImTextBeforeCursor
        )
        self.app.sendEvent(field, event)
        self.assertIs(event.value(queries.ImEnabled), False)
        self.assertEqual(
            (event.value(queries.ImSurroundingText), event.value(queries.ImTextBeforeCursor)), ("", "")
        )

    def test_sheet_stays_out_of_screen_captures(self):
        user32 = Mock()
        with (
            patch.object(ctypes, "windll", NS(user32=user32)),
            patch.object(ui.QApplication, "platformName", return_value="windows"),
        ):
            sheet = ui.PasscodeSheet(self.offer)
            self.addCleanup(sheet.deleteLater)
            sheet.show()
            expected = int(sheet.winId()), 0x11
            sheet.close()
        handle, affinity = user32.SetWindowDisplayAffinity.call_args.args
        self.assertEqual((handle.value, affinity), expected)

    def test_labels_exist_in_both_languages(self):
        texts = [ui.UNLOCK, ui.BLOCKED, ui.HINT, ui.PRIVATE, ui.REFUSED, ui.INTERRUPTED, ui.NOT_SENT]
        texts += [*ui.SHORT.values(), ui.EXHAUSTED, ui.NOT_ASCII, ui.TOO_LONG, *ui.STAGES.values()]
        self.window.set_language("en")
        for text in texts:
            self.assertNotEqual(self.window.ui(text), text)
        self.lock()
        self.assertEqual(self.offer.unlock_btn.accessibleName(), "Unlock with passcode")
