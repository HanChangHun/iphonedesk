"""Offline checks for the view shown while the iPhone uses its camera or microphone."""

from unittest.mock import Mock, patch

from PySide6.QtCore import QEvent, QRect, Qt
from PySide6.QtGui import QImage, QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton

from iphonedesk.device import wireless
from iphonedesk.device.link import device_hash
from iphonedesk.engine import READY, STOP_UNCONFIRMED, WAIT_RESUMED
from iphonedesk.ui.keyboard import CTRL, SHIFT, K
from iphonedesk.ui.preferences import DEFAULT_BOTTOM, BottomBarEditor
from iphonedesk.ui.screen import LEFT
from tests.fixtures import InputWindowTestCase, video_frame

PHONE = "a" * 64
NETWORK = "잠금을 풀고 PC와 같은 네트워크에 연결하세요. IP로 찾으려면 ⋯ → Wi-Fi 관리를 여세요."
KINDS = ("busy", "stopping", "manual", "unconfirmed", "reconnecting")


class WaitTestCase(InputWindowTestCase):
    def setUp(self):
        super().setUp()
        self.wait = self.window.wait
        self.engine.retry_wait = Mock()
        self.engine.pause_for_media = Mock(side_effect=self.revoke)
        self.engine.request_scan = Mock(return_value=True)
        self.changes = []
        change = self.engine.change

        def record(enabled, *args, **options):
            self.changes.append((enabled, *args, options))
            change(enabled, *args, **options)

        self.engine.change = record

    @property
    def gen(self):
        return self.engine.generation

    def revoke(self, _gen):
        """Stop input at once, as the engine does before its worker closes the video."""
        self.engine.running = False
        self.engine.receive_token = None
        self.engine.frames.clear()
        return True

    def connect(self, transport="usb", *, view_only=False):
        """Start an attempt as the picker would, without a worker."""
        self.window.status("loading", "iPhone 확인 중…")
        self.engine.change(True, transport, PHONE, view_only=view_only)
        self.changes.clear()

    def live(self, transport="usb", *, view_only=False):
        self.connect(transport, view_only=view_only)
        self.first_frame()

    def first_frame(self):
        self.engine.wait_mode = "off"
        self.engine.running = True
        self.engine.status.emit(self.gen, "live", "USB  ·  iOS 27.0")
        self.view.frame(video_frame())
        self.app.processEvents()

    def busy(self):
        self.engine.running = False
        self.engine.wait_mode = "busy"
        self.engine.wait_changed.emit(self.gen, "busy", "")

    def paused(self):
        """The video is closed, but the worker still watches the camera over the same tunnel."""
        self.engine.wait_mode = "manual"
        self.engine.wait_changed.emit(self.gen, "manual", "")

    def reconnecting(self):
        self.engine.wait_mode = "reconnecting"
        self.engine.wait_changed.emit(self.gen, "reconnecting", "")

    def ended(self, message=READY):
        """The worker closed the tunnel and is back at the picker."""
        self.engine.enabled = False
        self.engine.wait_mode = "off"
        self.engine.status.emit(self.gen, "pause", message)

    def assert_waiting(self, kind):
        w = self.window
        self.assertEqual((w.state, w.wait_kind, self.wait.kind), ("wait", kind, kind))
        self.assertTrue(self.wait.isVisible())
        self.assertFalse(w.view.isVisible() or w.picker.isVisible())

    def assert_picker(self, state="pause"):
        w = self.window
        self.assertEqual((w.state, w.wait_path, w.wait_kind), (state, None, ""))
        self.assertTrue(w.picker.isVisible())
        self.assertFalse(self.wait.isVisible() or w.view.isVisible())


class WaitFlowTests(WaitTestCase):
    def test_first_connection_waits_for_a_busy_camera_and_resumes(self):
        self.connect("wifi")
        self.busy()
        self.assert_waiting("busy")
        self.assertEqual(self.window.wait_path, ("wifi", PHONE, False))
        self.assertEqual(self.wait.title.text(), "카메라·마이크 사용 중")
        self.assertEqual(self.wait.status.text(), "Wi-Fi · 자동 재연결 대기")
        # The worker closes the old stream after it announces the wait.
        self.engine.status.emit(self.gen, "off", "연결 종료 중…")
        self.assert_waiting("busy")
        QTest.mouseClick(self.wait.reconnect_btn, LEFT)
        self.engine.retry_wait.assert_called_once_with(self.gen)
        self.assertEqual(self.changes, [])
        self.engine.wait_mode = "reconnecting"
        self.engine.wait_changed.emit(self.gen, "reconnecting", "")
        self.assert_waiting("reconnecting")
        self.assertFalse(self.wait.reconnect_btn.isEnabled())
        self.busy()
        self.assertTrue(self.wait.reconnect_btn.isEnabled())
        self.engine.wait_changed.emit(self.gen, "off", "")
        self.first_frame()
        self.engine.wait_notice.emit(self.gen, WAIT_RESUMED)
        self.assertEqual((self.window.state, self.window.wait_path), ("live", None))
        self.assertTrue(self.view.isVisible() and self.window.navigation.isVisible())
        self.assertFalse(self.wait.isVisible())
        self.assertEqual(self.window.message.text(), WAIT_RESUMED)

    def test_live_share_clears_the_phone_picture_input_and_permissions(self):
        self.live(view_only=False)
        w = self.window
        w.pc.setText("draft")
        w.chat = Mock(docked_width=0, client=Mock(busy=False))
        w.chat.has_focus.return_value = False
        self.addCleanup(setattr, w, "chat", None)
        control = self.engine.control = Mock(enabled=False)
        self.engine.receive_token = object()
        self.busy()
        self.app.processEvents()
        self.assert_waiting("busy")
        w.chat.disconnected.assert_called_once_with()
        control.disable.assert_called_once_with()
        self.assertIsNone(self.engine.receive_token)
        self.assertIsNone(self.view.history)
        self.assertEqual(w.pc.text(), "")
        for item in (
            w.bottom,
            w.capture_btn,
            w.record_btn,
            *w.phone_buttons,
            w.wake_btn,
            w.stop_btn,
            w.stop_divider,
            w.pc,
            w.composer,
        ):
            self.assertFalse(item.isVisible())
        self.assertFalse(w.picker.scan_delay.isActive())
        w.toggle_sidebar()
        self.assertTrue(w.show_sidebar_btn.isVisible())
        self.assertFalse(w.navigation.isVisible())

    def test_choosing_camera_mode_pauses_and_reconnects_over_the_same_tunnel(self):
        for transport, view_only, route in (("usb", False, "USB"), ("wifi", True, "Wi-Fi · 보기 전용")):
            with self.subTest(route=route):
                self.engine.pause_for_media.reset_mock()
                self.engine.retry_wait.reset_mock()
                self.live(transport, view_only=view_only)
                gen = self.gen
                self.window.pause_for_media()
                self.engine.pause_for_media.assert_called_once_with(gen)
                self.assertFalse(self.engine.running)
                self.assert_waiting("stopping")
                self.assertFalse(self.wait.reconnect_btn.isEnabled())
                self.engine.status.emit(gen, "off", "연결 종료 중…")
                self.assert_waiting("stopping")
                self.paused()
                self.assert_waiting("manual")
                self.assertEqual(self.wait.title.text(), "화면 공유 일시 중지")
                self.assertEqual(self.wait.status.text(), route)
                QTest.mouseClick(self.wait.reconnect_btn, LEFT)
                self.engine.retry_wait.assert_called_once_with(gen)
                self.reconnecting()
                self.assert_waiting("reconnecting")
                # A late click belongs to the retry that has just started, not to a new session.
                self.wait.present("manual", self.window.wait_path)
                self.window.wait_kind = "manual"
                self.wait.reconnect_btn.click()
                self.assertEqual((self.gen, self.changes), (gen, []))
                self.engine.wait_changed.emit(gen, "off", "")
                self.first_frame()
                self.assertEqual((self.window.state, self.window.wait_path), ("live", None))
                self.assertEqual(self.engine.view_only, view_only)
                self.engine.request_scan.assert_not_called()

    def test_camera_mode_ends_the_share_when_the_worker_cannot_pause_it(self):
        self.engine.pause_for_media = Mock(return_value=False)
        for transport, view_only, route in (("usb", False, "USB"), ("wifi", True, "Wi-Fi · 보기 전용")):
            with self.subTest(route=route):
                self.live(transport, view_only=view_only)
                self.window.pause_for_media()
                self.assertFalse(self.engine.enabled)
                self.assertEqual([c[0] for c in self.changes], [False])
                self.assert_waiting("stopping")
                self.engine.status.emit(self.gen, "pause", READY)
                self.assert_waiting("manual")
                self.assertEqual(self.wait.status.text(), route)
                self.engine.request_scan.assert_not_called()
                self.changes.clear()
                QTest.mouseClick(self.wait.reconnect_btn, LEFT)
                self.assertEqual(self.changes, [(True, transport, PHONE, {"view_only": view_only})])
                self.engine.retry_wait.assert_not_called()
                self.assert_waiting("reconnecting")
                self.engine.status.emit(self.gen, "loading", "iPhone에 연결 중…")
                self.assertEqual(self.wait.status.text(), "iPhone에 연결 중…")
                self.first_frame()
                self.assertEqual((self.window.state, self.engine.view_only), ("live", view_only))

    def test_camera_use_resumes_by_itself_with_or_without_pausing_first(self):
        for pause in (False, True):
            with self.subTest(pause=pause):
                self.live("wifi", view_only=True)
                gen = self.gen
                if pause:
                    self.window.pause_for_media()
                    self.paused()
                    self.assert_waiting("manual")
                self.busy()
                self.assert_waiting("busy")
                self.assertEqual(self.wait.title.text(), "카메라·마이크 사용 중")
                self.assertEqual(self.wait.status.text(), "Wi-Fi · 자동 재연결 대기 · 보기 전용")
                self.assertEqual(self.window.wait_path, ("wifi", PHONE, True))
                self.reconnecting()
                self.assert_waiting("reconnecting")
                self.engine.wait_changed.emit(gen, "off", "")
                self.first_frame()
                self.engine.wait_notice.emit(gen, WAIT_RESUMED)
                self.assertEqual((self.window.state, self.window.wait_path), ("live", None))
                self.assertTrue(self.view.isVisible())
                self.assertFalse(self.wait.isVisible())
                self.assertEqual(self.window.message.text(), WAIT_RESUMED)
                self.assertEqual((self.gen, self.changes), (gen, []))
                self.engine.retry_wait.assert_not_called()

    def test_pause_whose_tunnel_ended_can_reconnect_or_choose_a_phone(self):
        def timed_out():
            # The worker announces the limit first and closes the tunnel afterward.
            self.engine.wait_mode = "off"
            self.engine.wait_changed.emit(self.gen, "manual", "")
            self.engine.enabled = False

        def dropped():
            # A clean end of the tunnel sends nothing at all.
            self.engine.wait_mode = "off"
            self.engine.enabled = False

        for end in (timed_out, dropped):
            for choose in (False, True):
                with self.subTest(end=end.__name__, choose=choose):
                    self.live("wifi", view_only=True)
                    self.window.pause_for_media()
                    self.paused()
                    end()
                    self.assert_waiting("manual")
                    if choose:
                        self.engine.request_scan.reset_mock()
                        self.wait.choose_btn.click()
                        self.assert_picker()
                        self.engine.request_scan.assert_called_once_with()
                        self.assertEqual(self.changes, [])
                    else:
                        self.wait.reconnect_btn.click()
                        self.assertEqual(self.changes, [(True, "wifi", PHONE, {"view_only": True})])
                        self.assert_waiting("reconnecting")
                        self.first_frame()
                    self.engine.retry_wait.assert_not_called()

    def test_unconfirmed_stop_and_failed_reconnect_offer_another_try(self):
        self.live()
        self.window.pause_for_media()
        self.ended(STOP_UNCONFIRMED)
        self.assert_waiting("unconfirmed")
        self.assertEqual(self.wait.status.text(), STOP_UNCONFIRMED)
        self.wait.reconnect_btn.click()
        self.ended(NETWORK)
        self.assert_waiting("manual")
        self.assertEqual(self.wait.status.text(), NETWORK)
        self.wait.reconnect_btn.click()
        self.assertEqual([c[:3] for c in self.changes], [(True, "usb", PHONE)] * 2)
        self.engine.retry_wait.assert_not_called()

    def test_automatic_wait_that_times_out_can_reconnect_or_choose_a_phone(self):
        for choose in (False, True):
            with self.subTest(choose=choose):
                self.connect("wifi", view_only=True)
                self.busy()
                self.engine.wait_mode = "off"
                self.engine.wait_changed.emit(self.gen, "manual", "")
                self.assert_waiting("manual")
                # The worker sends no pause status after this signal.
                self.engine.enabled = False
                if choose:
                    self.wait.choose_btn.click()
                    self.assert_picker()
                    self.engine.request_scan.assert_called_once_with()
                else:
                    self.wait.reconnect_btn.click()
                    self.assertEqual(self.changes, [(True, "wifi", PHONE, {"view_only": True})])
                    self.window.leave_wait()
                    self.engine.status.emit(self.gen, "pause", READY)
                    self.engine.request_scan.reset_mock()

    def test_choosing_a_phone_cancels_the_wait_and_ignores_late_signals(self):
        self.connect()
        self.busy()
        old = self.gen
        QTest.mouseClick(self.wait.choose_btn, LEFT)
        self.assertFalse(self.engine.enabled)
        self.assert_picker("off")
        for mode in ("busy", "reconnecting", "manual"):
            self.engine.wait_changed.emit(old, mode, "")
            self.engine.wait_changed.emit(self.gen, mode, "")
            self.assert_picker("off")
        self.engine.request_scan.assert_not_called()
        self.engine.status.emit(self.gen, "pause", READY)
        self.assert_picker()
        self.engine.request_scan.assert_called_once_with()
        self.live()
        self.window.pause_for_media()
        self.ended()
        self.wait.choose_btn.click()
        self.assert_picker()

    def test_choosing_a_phone_while_paused_closes_the_tunnel_first(self):
        for settle in (False, True):
            with self.subTest(settle=settle):
                self.engine.request_scan.reset_mock()
                self.live()
                old = self.gen
                self.window.pause_for_media()
                if settle:
                    self.paused()
                QTest.mouseClick(self.wait.choose_btn, LEFT)
                self.assertEqual([c[0] for c in self.changes], [False])
                self.assertFalse(self.engine.enabled)
                self.assert_picker("off")
                self.assertEqual(self.window.picker.description.text(), "화면 공유 종료 중…")
                for mode in ("manual", "busy", "reconnecting"):
                    self.engine.wait_changed.emit(old, mode, "")
                    self.assert_picker("off")
                self.engine.request_scan.assert_not_called()
                self.engine.status.emit(self.gen, "pause", READY)
                self.assert_picker()
                self.engine.request_scan.assert_called_once_with()

    def test_choosing_a_phone_as_the_tunnel_ends_never_waits_for_a_status(self):
        self.live()
        self.window.pause_for_media()
        self.paused()
        self.changes.clear()
        deactivate = self.window.deactivate

        def ends_first():
            # The worker ends the tunnel after the click but before the session is stopped.
            self.engine.wait_mode = "off"
            self.engine.enabled = False
            deactivate()

        with patch.object(self.window, "deactivate", side_effect=ends_first):
            self.wait.choose_btn.click()
        self.assertEqual(self.changes, [])
        self.assert_picker()
        self.engine.request_scan.assert_called_once_with()

    def test_closing_or_locking_ends_the_wait_without_reconnecting(self):
        w = self.window
        for name in ("tray", "lock"):
            for mode in ("busy", "reconnecting", "stopping", "manual"):
                with self.subTest(name=name, mode=mode):
                    self.live("wifi", view_only=True)
                    if mode in ("stopping", "manual"):
                        w.pause_for_media()
                        if mode == "manual":
                            self.paused()
                    else:
                        self.busy()
                        self.engine.wait_changed.emit(self.gen, mode, "")
                    self.assert_waiting(mode)
                    old = self.gen
                    self.background(name)
                    self.assertFalse(self.engine.enabled)
                    self.assertEqual([c[0] for c in self.changes], [False])
                    self.app.processEvents()
                    self.assertEqual((w.state, w.wait_kind), ("wait", "manual"))
                    # The worker still has to close the tunnel. The camera no longer matters.
                    self.assertFalse(w.wait_settled)
                    for late in ("busy", "reconnecting"):
                        self.engine.wait_changed.emit(old, late, "")
                        self.engine.wait_changed.emit(self.gen, late, "")
                        self.assertEqual((w.state, w.wait_kind), ("wait", "manual"))
                    self.engine.status.emit(self.gen, "pause", READY)
                    if name != "lock":
                        self.assertTrue(self.engine.minimized)
                        self.wait.reconnect_btn.click()
                        self.assertFalse(self.engine.enabled)
                        w.restore_window()
                    self.app.processEvents()
                    self.assertFalse(self.engine.enabled or self.engine.minimized)
                    self.assertEqual(w.wait_path, ("wifi", PHONE, True))
                    self.assert_waiting("manual")
                    self.engine.request_scan.assert_not_called()
                    self.assertFalse(any(c[0] for c in self.changes))
                    w.leave_wait()
                    self.assert_picker()
                    self.engine.request_scan.reset_mock()

    def background(self, name):
        if name == "minimize":
            self.window.showMinimized()
        elif name == "tray":
            self.send_to_tray()
        else:
            self.window.revoke_session()

    def test_minimizing_or_locking_after_the_share_ended_keeps_every_choice(self):
        w = self.window
        for name in ("minimize", "tray", "lock"):
            for kind, message in (("manual", NETWORK), ("unconfirmed", STOP_UNCONFIRMED)):
                with self.subTest(name=name, kind=kind):
                    self.live()
                    w.pause_for_media()
                    self.ended(message)
                    self.background(name)
                    self.app.processEvents()
                    if name != "lock":
                        w.restore_window() if name == "tray" else w.showNormal()
                    self.app.processEvents()
                    self.assert_waiting(kind)
                    self.assertEqual(self.wait.status.text(), message)
                    self.assertEqual(self.changes, [])
                    # No further status is due, so the picker must not wait for one.
                    self.wait.choose_btn.click()
                    self.assert_picker()

    def test_a_minimized_window_still_waits_for_the_camera_and_resumes(self):
        w = self.window
        self.live("wifi")
        w.showMinimized()
        self.app.processEvents()
        self.busy()
        self.assertEqual((w.state, w.wait_kind), ("wait", "busy"))
        self.reconnecting()
        self.assertEqual(w.wait_kind, "reconnecting")
        self.engine.wait_mode, self.engine.running = "off", True
        self.engine.status.emit(self.gen, "live", "Wi-Fi")
        self.assertEqual((w.state, self.changes), ("live", []))
        self.assertTrue(self.engine.enabled and not self.engine.minimized)
        w.showNormal()
        self.app.processEvents()
        self.assertTrue(w.view.isVisible() and w.tick.isActive())
        self.assertFalse(self.wait.isVisible() or w.picker.isVisible())

    def test_unconfirmed_stop_after_minimizing_is_still_reported(self):
        self.live()
        self.window.pause_for_media()
        self.background("minimize")
        self.engine.status.emit(self.gen, "pause", STOP_UNCONFIRMED)
        self.window.showNormal()
        self.app.processEvents()
        self.assert_waiting("unconfirmed")

    def test_reconnect_requires_windows_lock_notifications(self):
        self.live()
        self.window.pause_for_media()
        self.ended()
        self.window.wts = False
        self.changes.clear()
        with patch.object(self.window, "monitor_session"):
            self.wait.reconnect_btn.click()
        self.assertEqual(self.changes, [])
        self.assert_waiting("manual")
        self.assertIn("Windows 잠금", self.window.message.text())

    def test_stopped_worker_returns_to_the_disabled_picker(self):
        self.connect()
        self.busy()
        self.window.done()
        self.assert_picker()
        self.assertFalse(self.window.picker.isEnabled())


class WaitControlTests(WaitTestCase):
    def press_shortcut(self, target):
        # Qt only delivers shortcuts to an active window. Check that the focused editor leaves it alone.
        event = QKeyEvent(QEvent.Type.ShortcutOverride, K.Key_C, CTRL | SHIFT)
        event.ignore()
        self.app.sendEvent(target, event)
        self.assertFalse(event.isAccepted())
        shortcut = next(s for s in self.window.shortcuts if s.key().toString() == "Ctrl+Shift+C")
        self.assertFalse(shortcut.autoRepeat())
        shortcut.activated.emit()
        self.app.processEvents()

    def test_shortcut_only_pauses_and_never_starts_sharing(self):
        self.press_shortcut(self.window)
        self.assertEqual((self.window.state, self.changes), ("pause", []))
        self.live()
        self.press_shortcut(self.window.pc)
        self.assert_waiting("stopping")
        self.press_shortcut(self.wait)
        self.paused()
        self.press_shortcut(self.wait)
        self.assert_waiting("manual")
        self.engine.pause_for_media.assert_called_once_with(self.gen)
        self.engine.retry_wait.assert_not_called()
        self.assertEqual((self.changes, self.events), ([], []))

    def test_menu_item_needs_live_video_from_an_awake_phone(self):
        def entry():
            menu = self.window.make_menu()
            self.addCleanup(menu.deleteLater)
            found = [a for a in menu.actions() if a.text() == "카메라·마이크 사용\tCtrl+Shift+C"]
            return found[0] if found else None

        self.assertIsNone(entry())
        self.live()
        self.assertTrue(entry().isEnabled())
        self.engine.paused = True
        self.assertFalse(entry().isEnabled())
        self.window.pause_for_media()
        self.engine.paused = False
        with patch.object(self.engine, "can_wake", return_value=True):
            self.assertFalse(entry().isEnabled())
            self.window.pause_for_media()
        self.assertEqual((self.window.state, self.changes), ("live", []))
        entry().trigger()
        self.assert_waiting("stopping")
        self.assertIsNone(entry())

    def test_optional_bottom_button_uses_the_same_action(self):
        self.assertNotIn("camera_wait", DEFAULT_BOTTOM)
        self.live()
        editor = BottomBarEditor(self.window)
        self.addCleanup(editor.deleteLater)
        combo = editor.choices[0]
        index = combo.findData("camera_wait")
        self.assertEqual(combo.itemText(index), "카메라·마이크 사용")
        combo.activated.emit(index)
        self.app.processEvents()
        self.assertEqual(self.window.bottom_order[0], "camera_wait")
        self.assertEqual(self.changes, [])
        button = self.window.bottom_buttons["camera_wait"]
        self.assertTrue(button.isVisible())
        QTest.mouseClick(button, LEFT)
        self.assert_waiting("stopping")

    def test_settings_follow_the_wait_and_help_lists_the_shortcut(self):
        self.live()
        self.window.show_preferences()
        self.busy()
        self.app.processEvents()
        prefs = self.window.preferences
        self.assertEqual(prefs.snapshot, prefs.state())
        self.assertIn("wait", prefs.snapshot)
        with patch("iphonedesk.ui.window.DeskDialog") as dialog:
            self.window.guide()
        self.assertIn(("카메라·마이크 사용", "Ctrl + Shift + C"), dialog.call_args.kwargs["shortcuts"])
        camera = [line for line in dialog.call_args.kwargs["details"] if "카메라를 열면" in line]
        self.assertEqual(len(camera), 1)
        self.assertTrue(camera[0].startswith("iOS 27.2 이상에서는 "))

    def test_space_in_flight_never_reconnects_and_tab_reaches_both_buttons(self):
        self.live()
        self.busy()
        self.assertIs(self.window.focusWidget(), self.wait)
        QTest.keyClick(self.wait, K.Key_Space)
        self.engine.retry_wait.assert_not_called()
        for button in (self.wait.reconnect_btn, self.wait.choose_btn):
            self.assertTrue(button.focusPolicy() & Qt.FocusPolicy.TabFocus)
            self.window.focusNextChild()
            self.assertIs(self.window.focusWidget(), button)
        self.wait.reconnect_btn.setFocus()
        QTest.keyClick(self.wait.reconnect_btn, K.Key_Space)
        self.engine.retry_wait.assert_called_once()
        self.engine.wait_changed.emit(self.gen, "reconnecting", "")
        # Disabling the focused button must not hand the next Space to the other one.
        self.assertIs(self.window.focusWidget(), self.wait)

    def test_wait_never_takes_focus_from_ai_chat(self):
        self.live()
        self.window.chat = Mock(docked_width=0, client=Mock(busy=False))
        self.window.chat.has_focus.return_value = True
        self.addCleanup(setattr, self.window, "chat", None)
        with patch.object(self.wait, "setFocus") as focus:
            self.busy()
        focus.assert_not_called()

    def test_update_banner_and_device_scans_stay_out_of_the_wait(self):
        updater = self.window.updater = Mock()
        self.addCleanup(setattr, self.window, "updater", None)
        self.live()
        updater.refresh.side_effect = lambda: self.assertEqual(self.window.state, "wait")
        self.busy()
        updater.refresh.assert_called()
        updater.refresh.side_effect = None
        self.window.reset_input()
        self.window.picker.scan_phones()
        self.window.picker.show_phones(self.gen, [wireless.Phone(device_hash("x"), "x", True, True, "")], "")
        self.engine.request_scan.assert_not_called()
        self.assert_waiting("busy")


class WaitLayoutTests(WaitTestCase):
    def test_every_state_fits_the_smallest_window_in_both_languages(self):
        w = self.window
        w.resize(260, 442)
        self.live("wifi", view_only=True)
        self.busy()
        for code in ("ko", "en"):
            w.set_language(code)
            for hidden in (False, True):
                if w.sidebar.isHidden() != hidden:
                    w.toggle_sidebar()
                for kind in KINDS:
                    for detail in ("", NETWORK):
                        w._show_wait(kind, detail)
                        self.app.processEvents()
                        with self.subTest(code=code, hidden=hidden, kind=kind, detail=bool(detail)):
                            self.assertEqual((w.width(), w.height()), (260, 442))
                            self.assert_fits()

    def assert_fits(self):
        wait = self.wait
        area = wait.contentsRect()
        bottom = -1
        for label in (wait.title, wait.status):
            self.assertTrue(area.contains(label.geometry()), label.text())
            self.assertGreater(label.y(), bottom)
            bottom = label.geometry().bottom()
        self.assertGreaterEqual(wait.title.width(), wait.title.sizeHint().width())
        self.assertGreaterEqual(wait.title.height(), wait.title.heightForWidth(wait.title.width()))
        self.assertGreaterEqual(wait.status.height(), wait.status.heightForWidth(wait.status.width()))
        buttons = wait.findChildren(QPushButton)
        self.assertEqual(len(buttons), 2)
        for button in buttons:
            self.assertTrue(area.contains(button.geometry()), button.text())
            self.assertGreater(button.y(), bottom)
            self.assertGreaterEqual(button.width(), button.sizeHint().width())
        self.assertFalse(buttons[0].geometry().intersects(buttons[1].geometry()))
        group = buttons[0].geometry().united(buttons[1].geometry())
        self.assertLessEqual(abs(group.center().x() - area.center().x()), 2)

    def test_wait_uses_the_sleeping_screen_background_and_stays_short(self):
        self.live()
        self.busy()
        self.app.processEvents()
        image = self.wait.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
        self.assertEqual(image.pixelColor(4, 4).name(), "#09090d")
        for code in ("ko", "en"):
            self.window.set_language(code)
            for kind in KINDS:
                self.window._show_wait(kind)
                self.assertNotIn("\n", self.wait.title.text())
                self.assertEqual(self.wait.accessibleName(), self.wait.title.text())
                self.assertEqual(self.wait.accessibleDescription(), self.wait.status.text())

    def test_toast_follows_the_wait_view(self):
        w = self.window
        self.live()
        self.busy()
        w.toast("저장 위치를 열지 못했습니다.")
        for size in ((322, 442), (900, 700)):
            w.resize(*size)
            self.app.processEvents()
            self.assertTrue(QRect(self.wait.geometry()).contains(w.message.geometry()))
            offset = w.message.geometry().center().x() - self.wait.geometry().center().x()
            self.assertLessEqual(abs(offset), 1)


del WaitTestCase
