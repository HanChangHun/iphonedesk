"""Late device replies must not start work for a superseded desktop session."""

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from iphonedesk import connection as attempts
from iphonedesk.device import wireless
from iphonedesk.device.link import DisplayService, Mirror, NotReady, device_hash
from iphonedesk.engine import Engine
from iphonedesk.ui import window as desk
from tests.fixtures import WindowTestCase, service_context, stop_task, video_frame

FIRST = device_hash("first")
SECOND = device_hash("second")
SERVICES = {"Services": {DisplayService.SERVICE_NAME: {}}}


class ConnectionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.worker = Engine()
        self.share = self.enterContext(patch.object(self.worker, "stream"))
        self.names = []
        self.worker.verified_name.connect(lambda key, name: self.names.append((key, name)))

    @staticmethod
    def after(action, result=None):
        def reply(*args, **kwargs):
            action()
            return result

        return reply

    def stop(self):
        self.worker.change(False)

    def switch(self):
        self.worker.change(True, "usb", SECOND, view_only=True)

    def start(self, mode):
        self.worker.change(True, mode, FIRST)
        return self.worker.generation

    async def test_obsolete_start_cannot_connect_the_new_selection(self):
        gen = self.start("wifi")
        self.switch()
        with patch.object(attempts, "find_phone", side_effect=AssertionError("unexpected lookup")) as find:
            await self.worker.session(gen)
        find.assert_not_awaited()

    async def test_stopped_wifi_resolution_does_not_fetch_name_or_start_video(self):
        gen = self.start("wifi")
        with patch.object(wireless, "connect") as connection:
            rsd = AsyncMock(product_version="27")
            connection.return_value.__aenter__.side_effect = self.after(self.stop, rsd)
            await self.worker.session(gen)
            connection.return_value.__aexit__.assert_awaited_once()
            rsd.get_value.assert_not_awaited()
        self.share.assert_not_awaited()

    async def test_switch_while_reading_name_does_not_start_video_for_old_peer(self):
        gen = self.start("wifi")
        with patch.object(wireless, "connect") as connection:
            rsd = connection.return_value.__aenter__.return_value
            rsd.product_version = "27"
            rsd.get_value.side_effect = self.after(self.switch, "Old phone")
            await self.worker.session(gen)
            connection.return_value.__aexit__.assert_awaited_once()
        self.assertFalse(self.names)
        self.assertEqual(self.worker.target, SECOND)
        self.share.assert_not_awaited()

    async def test_stop_during_usb_lookup_prevents_trust_check(self):
        gen = self.start("usb")
        with (
            patch.object(attempts, "find_phone", side_effect=self.after(self.stop, "first")),
            patch.object(
                attempts, "check_phone", side_effect=AssertionError("unexpected device check")
            ) as check,
        ):
            await self.worker.session(gen)
        check.assert_not_awaited()

    async def test_switched_usb_tunnel_is_closed_without_stream_or_developer_image(self):
        for info in (SERVICES, {"Services": {}}):
            with self.subTest(services=bool(info["Services"])):
                gen = self.start("usb")
                rsd = SimpleNamespace(peer_info=info)
                connection = AsyncMock()
                connection.aopen.side_effect = self.after(self.switch, rsd)
                with (
                    patch.object(attempts, "find_phone", return_value="first"),
                    patch.object(attempts, "check_phone", return_value="27"),
                    patch.object(attempts, "tunnel", return_value=connection),
                    patch.object(
                        attempts, "CryptexdService", side_effect=AssertionError("unexpected image check")
                    ) as ddi,
                ):
                    await self.worker.session(gen)
                connection.aclose.assert_awaited_once()
                ddi.assert_not_called()
                self.share.assert_not_awaited()

    async def test_usb_add_cancel_during_name_lookup_does_not_expand_pins(self):
        gen = self.start("allow")
        with (
            patch.object(wireless, "allowed_phones", return_value={SECOND}),
            patch.object(wireless, "usb_devices", return_value={FIRST: "first"}),
            patch.object(wireless, "usb_name", side_effect=self.after(self.stop)),
            patch.object(wireless, "remember") as save,
        ):
            await self.worker.session(gen)
        save.assert_not_called()

    async def test_wifi_registration_cancel_after_pairing_does_not_restore_old_selection(self):
        gen = self.start("register")
        with (
            patch.object(wireless, "find_phone", return_value="first"),
            patch.object(wireless, "check_phone", return_value="27"),
            patch.object(wireless, "create_using_usbmux") as client,
            patch.object(wireless.wifi_trust.USBPairing, "create") as make,
            patch.object(wireless.wifi_trust, "save_usb") as key,
            patch.object(wireless, "record_key", return_value=b"test"),
            patch.object(wireless, "remember") as save,
        ):
            phone = client.return_value.__aenter__.return_value
            phone.udid, phone.paired, phone.product_type = "first", True, "iPhone17,1"
            phone.all_values = {"DeviceName": "First"}
            make.return_value.close.side_effect = self.switch
            await self.worker.session(gen)
            make.return_value.close.assert_awaited_once()
            client.return_value.__aexit__.assert_awaited_once()
        key.assert_not_called()
        save.assert_not_called()
        self.assertEqual(self.worker.target, SECOND)
        self.assertEqual(self.worker.transport, "usb")
        self.assertFalse(self.names)
        self.assertFalse(self.worker.reason)

    async def test_cancelled_wifi_tunnel_cannot_change_saved_address(self):
        gen = self.start("wifi")

        async def addresses(serial):
            yield "192.0.2.8", 4444

        with (
            patch.object(wireless, "selected_phone", return_value="first"),
            patch.object(wireless, "addresses", addresses),
            patch(
                "pymobiledevice3.remote.userspace_tunnel.UserspaceRsdTunnel", return_value=AsyncMock()
            ) as make,
            patch.object(wireless, "update_saved_address") as save,
        ):
            rsd = make.return_value.aopen.return_value
            rsd.udid, rsd.product_type, rsd.product_version = "first", "iPhone17,1", "27"
            rsd.peer_info = SERVICES
            rsd.get_developer_mode_status.side_effect = self.after(self.stop, True)
            await self.worker.session(gen)
            make.return_value.aclose.assert_awaited_once()
        save.assert_not_called()
        self.share.assert_not_awaited()

    async def test_worker_waits_for_a_cancelled_tunnel_before_starting_the_next_request(self):
        opened, closing, drained = asyncio.Event(), asyncio.Event(), asyncio.Event()
        next_session = asyncio.Event()
        rsd = AsyncMock(product_version="27")

        async def delayed_open():
            opened.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                # A library can finish its handshake while cancellation is in flight.
                return rsd

        async def close(*args):
            closing.set()
            await drained.wait()

        async def lookup(digest):
            self.assertEqual(digest, SECOND)
            next_session.set()
            raise NotReady("Offline")

        with patch.object(wireless, "connect") as wifi, patch.object(attempts, "find_phone", lookup):
            wifi.return_value.__aenter__.side_effect = delayed_open
            wifi.return_value.__aexit__.side_effect = close
            self.start("wifi")
            loop = asyncio.create_task(self.worker.main())
            try:
                async with asyncio.timeout(2):
                    await opened.wait()
                    self.switch()
                    await closing.wait()
                    self.assertFalse(next_session.is_set())
                    drained.set()
                    await next_session.wait()
                    self.worker.closing = True
                    self.stop()
                    await loop
            finally:
                drained.set()
                await stop_task(loop)
        self.share.assert_not_awaited()
        rsd.get_value.assert_not_awaited()
        wifi.return_value.__aexit__.assert_awaited_once()

    async def test_cancellation_during_tunnel_close_waits_for_cleanup_on_both_routes(self):
        for route in ("usb", "wifi"):
            with self.subTest(route=route):
                await self.check_tunnel_shutdown(route)

    async def check_tunnel_shutdown(self, route):
        async def addresses(serial):
            yield "192.0.2.8", 4444

        started, finish, closed = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def close():
            started.set()
            await finish.wait()
            closed.set()

        tunnel = AsyncMock()
        tunnel.aclose.side_effect = close
        rsd = tunnel.aopen.return_value
        rsd.udid, rsd.product_type, rsd.product_version = "first", "iPhone17,1", "27"
        rsd.peer_info = SERVICES
        rsd.get_developer_mode_status.return_value = True
        rsd.get_value.return_value = "First"
        gen = self.start(route)
        with (
            patch.object(attempts, "find_phone", return_value="first"),
            patch.object(attempts, "check_phone", return_value="27"),
            patch.object(attempts, "tunnel", return_value=tunnel),
            patch.object(wireless, "selected_phone", return_value="first"),
            patch.object(wireless, "addresses", addresses),
            patch("pymobiledevice3.remote.userspace_tunnel.UserspaceRsdTunnel", return_value=tunnel),
            patch.object(wireless, "update_saved_address"),
        ):
            task = asyncio.create_task(self.worker.session(gen))
            try:
                async with asyncio.timeout(2):
                    await started.wait()
                    self.stop()
                    task.cancel()
                    await asyncio.sleep(0)
                    finish.set()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                self.assertTrue(closed.is_set())
                tunnel.aclose.assert_awaited_once()
            finally:
                finish.set()
                await stop_task(task)

    async def test_delayed_stop_wakeup_does_not_restart_a_new_connection(self):
        started = asyncio.Event()
        restarted = asyncio.Event()
        ended = asyncio.Event()
        calls = []

        async def stream(gen):
            calls.append(gen)
            started.set()
            if len(calls) > 1:
                restarted.set()
            try:
                await asyncio.Event().wait()
            finally:
                ended.set()

        gen = self.start("wifi")
        with patch.object(self.worker, "session", stream):
            loop = asyncio.create_task(self.worker.main())
            try:
                await asyncio.wait_for(started.wait(), 1)
                # The Qt thread already updated the generation, but its queued
                # wakeup can arrive after the worker has entered that generation.
                self.worker.wakeup.set()
                async with asyncio.timeout(1):
                    while self.worker.wakeup.is_set():
                        await asyncio.sleep(0)
                self.assertFalse(ended.is_set() or restarted.is_set())
                self.worker.closing = True
                self.stop()
                await asyncio.wait_for(loop, 1)
                self.assertEqual(calls, [gen])
                self.assertTrue(ended.is_set())
            finally:
                self.worker.closing = True
                self.stop()
                await stop_task(loop)

    async def test_cancelling_the_worker_drains_an_inflight_connection(self):
        started, ended = asyncio.Event(), asyncio.Event()

        async def stream(gen):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                await asyncio.sleep(0)
                ended.set()

        self.start("usb")
        with patch.object(self.worker, "session", stream):
            loop = asyncio.create_task(self.worker.main())
            await asyncio.wait_for(started.wait(), 1)
            await stop_task(loop)
        self.assertTrue(ended.is_set())

    async def test_cancelling_the_worker_drains_discovery(self):
        started, ended = asyncio.Event(), asyncio.Event()

        async def discover(on_usb):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                await asyncio.sleep(0)
                ended.set()

        with patch.object(wireless, "discover", discover):
            loop = asyncio.create_task(self.worker.main())
            await asyncio.sleep(0)
            self.assertTrue(self.worker.request_scan())
            await asyncio.wait_for(started.wait(), 1)
            await stop_task(loop)
        self.assertTrue(ended.is_set())
        self.assertIsNone(self.worker.scan_task)

    async def test_replaced_registration_closes_service_before_it_can_pair(self):
        gen = self.start("register")
        service = AsyncMock()
        with (
            patch.object(wireless, "find_phone", return_value="first"),
            patch.object(wireless, "check_phone", return_value="27"),
            patch.object(wireless, "create_using_usbmux") as client,
            patch.object(
                wireless.wifi_trust.USBPairing, "create", side_effect=self.after(self.switch, service)
            ),
            patch.object(wireless.wifi_trust, "save_usb") as key,
            patch.object(wireless, "remember") as save,
        ):
            phone = client.return_value.__aenter__.return_value
            phone.udid, phone.paired, phone.product_type = "first", True, "iPhone17,1"
            phone.all_values = {"DeviceName": "First"}
            await self.worker.session(gen)
        service.close.assert_awaited_once()
        service.connect.assert_not_awaited()
        key.assert_not_called()
        save.assert_not_called()

    async def test_cancel_during_display_lookup_never_negotiates_a_stream(self):
        gen = self.start("usb")
        mirror = object.__new__(Mirror)
        mirror.s = SimpleNamespace(
            _rsd=None,
            _resolve_display=AsyncMock(side_effect=self.stop),
            _ensure_fresh_stream=AsyncMock(),
            _subscribers={},
        )
        mirror.q = asyncio.Queue()
        mirror.owned = False
        mirror.session_valid = lambda: self.worker.current(gen)
        mirror.on_open = Mock()
        ctx, ds = service_context()
        ds.get_media_stream_server_status.return_value = {"sessions": []}
        with patch("iphonedesk.device.link.DisplayService", return_value=ctx), self.assertRaises(NotReady):
            await mirror.start()
        ctx.__aexit__.assert_awaited_once()
        mirror.on_open.assert_not_called()
        mirror.s._ensure_fresh_stream.assert_not_awaited()
        self.assertFalse(mirror.owned)


class WindowSessionTests(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.open_window()

    def install_tray(self):
        # Use the real Qt actions and signals without adding an icon to the user's desktop.
        tray = desk.QSystemTrayIcon
        available = self.enterContext(patch.object(tray, "isSystemTrayAvailable", return_value=True))
        self.enterContext(patch.object(tray, "isVisible", return_value=True))
        with patch.object(tray, "show") as show:
            self.window.install_tray()
            self.window.install_tray()
            show.assert_called_once()
        return available

    def test_close_to_tray_stops_sharing_and_reopening_only_refreshes_devices(self):
        self.install_tray()
        win, engine = self.window, self.engine
        engine.change(True, "usb", FIRST)
        engine.running = True
        win.status("live", "USB")
        win.view.frame(video_frame())
        previous = engine.generation
        with patch.object(engine, "request_scan", return_value=True) as scan:
            win.close_btn.click()
            self.assertFalse(win.isVisible() or win.closing or engine.closing)
            self.assertTrue(win.wts and engine.minimized)
            self.assertFalse(engine.enabled or engine.running)
            self.assertIsNone(win.view.history)
            engine.status.emit(previous, "live", "USB")
            engine.status.emit(engine.generation, "pause", "Stopped")
            win.picker.rescan_after_change()
            scan.assert_not_called()
            reason = desk.QSystemTrayIcon.ActivationReason
            win.tray.activated.emit(reason.Context)
            self.assertFalse(win.isVisible())
            win.tray.activated.emit(reason.Trigger)
            self.app.processEvents()
            scan.assert_called_once()
        self.assertTrue(win.isVisible() and win.picker.isVisible())
        self.assertFalse(engine.enabled or engine.minimized)
        self.assertEqual(win.state, "pause")

    def test_tray_menu_restores_a_minimized_window_and_quits_through_save_cleanup(self):
        self.install_tray()
        win = self.window
        menu = win.tray.contextMenu()
        self.assertEqual([a.text() for a in menu.actions() if not a.isSeparator()], ["열기", "종료"])
        win.set_language("en")
        self.assertEqual([a.text() for a in menu.actions() if not a.isSeparator()], ["Open", "Quit"])
        self.assertEqual(win.close_btn.accessibleName(), "Hide in system tray")
        win.showMinimized()
        self.app.processEvents()
        win.tray_open.trigger()
        self.app.processEvents()
        self.assertTrue(win.isVisible() and not win.isMinimized())
        self.assertFalse(self.engine.minimized)
        win.close()
        with (
            patch.object(win.tray, "hide") as hide,
            patch.object(win.activity, "close") as cleanup,
            patch.object(desk.QTimer, "singleShot") as later,
        ):
            win.tray_quit.trigger()
            win.quit_app()
            self.assertTrue(win.closing and self.engine.closing)
            hide.assert_called_once()
            cleanup.assert_called_once()
            later.assert_any_call(12000, win.quit_when_saved)
            win.restore_window()
            self.assertFalse(win.isVisible())

    def test_relaunch_message_restores_hidden_qt_window_without_reconnecting(self):
        self.install_tray()
        win = self.window
        win.close()
        event = desk.wintypes.MSG()
        event.message = desk.taskbar.RESTORE_MESSAGE
        self.assertTrue(event.message)
        self.assertEqual(win.nativeEvent(b"windows_generic_MSG", desk.ctypes.addressof(event)), (True, 1))
        self.assertTrue(win.isVisible() and win.picker.isVisible())
        self.assertFalse(self.engine.minimized or self.engine.enabled)

    def test_missing_tray_at_close_falls_back_to_quit(self):
        self.install_tray().return_value = False
        with patch.object(desk.QTimer, "singleShot") as later:
            self.window.close()
            self.assertTrue(self.window.closing and self.engine.closing)
            later.assert_any_call(12000, self.window.quit_when_saved)

    def test_windows_shutdown_bypasses_tray_and_accepts_close(self):
        self.install_tray()
        event = Mock()
        with (
            patch.object(self.app, "isSavingSession", return_value=True),
            patch.object(desk.QTimer, "singleShot"),
        ):
            self.window.closeEvent(event)
        self.assertTrue(self.window.closing and self.engine.closing)
        event.accept.assert_called_once()
        event.ignore.assert_not_called()

    def test_missing_lock_notifications_block_pairing_and_connections_until_retry(self):
        win = self.window
        picker = win.picker
        picker.show_phones(0, [wireless.Phone(FIRST, "Example", usb=True, wifi=True, ip="192.168.1.2")], "")
        win.wts = False
        with (
            patch.object(desk.ctypes.windll.wtsapi32, "WTSRegisterSessionNotification") as register,
            patch("iphonedesk.device.pairing.sources", return_value=["192.168.1.20"]) as sources,
            patch.object(desk.DeskDialog, "exec", return_value=desk.QDialog.DialogCode.Accepted) as prompt,
        ):
            register.return_value = 0
            win.monitor_session()
            picker.start_pairing()
            sources.assert_not_called()
            picker.register_wifi()
            picker.edit_address()
            prompt.assert_not_called()
            win.toggle("wifi")
            register.side_effect = OSError("Session service still starting")
            win.toggle("usb")
            self.assertIn("Windows 잠금", win.message.text())
            self.assertFalse(self.engine.enabled or win.wts)
            self.assertEqual(self.engine.generation, 0)
            register.side_effect = None
            register.return_value = 1
            win.toggle("wifi")
            self.assertTrue(self.engine.enabled and win.wts)
            self.assertEqual(self.engine.transport, "wifi")
            subscribed = register.call_count
            win.monitor_session()
            self.assertEqual(register.call_count, subscribed)
            win.toggle()
            self.assertFalse(self.engine.enabled)

    def test_resume_without_suspend_revokes_the_session_and_a_pending_code(self):
        win = self.window
        for transport in ("usb", "pair"):
            self.engine.change(True, transport, FIRST)
            gen = self.engine.generation
            win.status("loading", "Test")
            if transport == "pair":
                self.engine.pairing_step.emit(gen, "code", "001234")
                self.assertTrue(win.picker.pair_value.text())
            event = desk.wintypes.MSG()
            event.message, event.wParam = 0x218, 0x12  # WM_POWERBROADCAST, PBT_APMRESUMEAUTOMATIC
            with patch.object(desk.QWidget, "nativeEvent", return_value=(False, 0)):
                win.nativeEvent(b"windows_generic_MSG", desk.ctypes.addressof(event))
            self.assertFalse(self.engine.current(gen))
            self.assertFalse(self.engine.enabled)
            self.assertFalse(win.picker.pair_value.text())
            self.assertEqual(self.engine.retry, 0)

    def test_close_revokes_before_preferences_and_finishes_when_session_service_is_gone(self):
        win = self.window
        self.engine.change(True, "pair")
        win.status("loading", "Test")
        self.engine.pairing_step.emit(self.engine.generation, "code", "001234")
        self.assertTrue(win.picker.pair_value.text())

        def check_revoked():
            self.assertTrue(win.closing and self.engine.closing)
            self.assertFalse(self.engine.enabled)
            self.assertFalse(win.picker.pair_value.text())

        event = Mock()
        with (
            patch.object(
                desk.ctypes.windll.wtsapi32, "WTSUnRegisterSessionNotification", side_effect=OSError
            ),
            patch.object(desk.QTimer, "singleShot") as later,
            patch.object(win.settings, "sync", side_effect=check_revoked) as sync,
        ):
            win.closeEvent(event)
            sync.assert_called()
            later.assert_any_call(12000, win.quit_when_saved)
        self.assertFalse(win.isVisible() or win.wts)

    def test_slow_shutdown_reports_progress_once_and_finishes_only_after_saves(self):
        win = self.window
        win.closing = True
        win.hide()
        with (
            patch.object(desk.QTimer, "singleShot") as later,
            patch.object(desk.QApplication, "instance") as app,
            patch.object(self.engine.saves, "pending", return_value=True) as pending,
        ):
            win.quit_when_saved()
            self.assertTrue(any(d.isVisible() for d in win.findChildren(desk.QDialog)))
            dialog = win.save_notice
            self.assertTrue(dialog.isVisible())
            self.assertIn("저장", dialog.findChild(desk.QLabel).text())
            dialog.reject()
            self.assertTrue(dialog.isVisible())
            later.call_args.args[1]()
            self.assertIs(win.save_notice, dialog)
            self.engine.media = object()
            pending.return_value = False
            later.call_args.args[1]()
            app.return_value.quit.assert_not_called()
            self.engine.media = None
            later.call_args.args[1]()
            self.assertFalse(dialog.isVisible())
            app.return_value.quit.assert_called_once_with()

    def test_queued_status_from_previous_connection_cannot_replace_new_state(self):
        self.engine.change(True, "wifi", FIRST)
        old = self.engine.generation
        self.engine.change(True, "usb", SECOND)
        self.window.status("loading", "USB")
        for state in ("off", "pause", "live"):
            self.engine.status.emit(old, state, "Wi-Fi")
            self.assertEqual(self.window.state, "loading")
            self.assertFalse(self.window.tick.isActive())
        self.engine.running = True
        self.engine.say("live", "USB")
        self.assertEqual(self.window.connection, "USB")

    def test_revocation_stops_work_immediately_and_deferred_ui_cannot_stop_replacement(self):
        self.engine.change(True, "usb", FIRST)
        self.engine.running = True
        self.window.status("live", "USB")
        self.engine.set_receiving(True)
        previous = self.engine.generation
        with patch.object(desk.QTimer, "singleShot") as later:
            self.window.revoke_session()
        self.assertFalse(self.engine.enabled or self.engine.running)
        self.assertIsNone(self.engine.receive_token)
        self.assertFalse(self.engine.current(previous))
        self.engine.change(True, "wifi", SECOND)
        self.window.status("loading", "Wi-Fi")
        later.call_args.args[1]()
        self.assertTrue(self.engine.enabled)
        self.assertEqual(self.engine.target, SECOND)
        self.assertEqual(self.window.state, "loading")

    def test_lock_during_confirmation_cancels_registration_and_removal(self):
        phone = wireless.Phone(FIRST, "Example", usb=True, wifi=True, ip="192.168.1.2")
        picker = self.window.picker
        picker.show_phones(0, [phone], "")

        def lock():
            self.window.revoke_session()
            return desk.QDialog.DialogCode.Accepted

        with (
            patch.object(desk.DeskDialog, "exec", side_effect=lock) as dialog,
            patch.object(wireless, "forget_wifi") as forget,
            patch.object(self.window, "toggle") as start,
        ):
            picker.register_wifi()
            picker.forget_wifi()
        self.assertEqual(dialog.call_count, 2)
        start.assert_not_called()
        forget.assert_not_called()
        self.assertFalse(picker.confirming)
