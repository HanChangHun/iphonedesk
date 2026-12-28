"""Offline failures of video, device ownership and transport have distinct recovery rules."""

import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from iphonedesk import connection, recovery
from iphonedesk.commands.control import Commands
from iphonedesk.device.link import DisplayService, LinkLost, Mirror, NotReady, device_hash
from iphonedesk.engine import Engine
from iphonedesk.inputs import INPUT_TTL, InputQueue
from iphonedesk.media.diagnostics import Options, clock_ms
from iphonedesk.media.session import MediaSession
from iphonedesk.video import StreamInterrupted
from tests.fixtures import app_screen, service_context, stop_task, video_frame
from tests.test_capture import png

TARGET = device_hash("original")
OTHER = device_hash("another")


def setup_engine(route="wifi", view_only=False):
    e = Engine()
    e.change(True, route, TARGET, view_only=view_only)
    e.loop = asyncio.get_running_loop()
    e.pool = None
    e.wakeup = asyncio.Event()
    e.auto_reconnect = True
    return e


def share(e):
    e.running = True
    e.live_path = e.transport, e.target, e.view_only
    m = object.__new__(Mirror)
    m.cover = app_screen()
    m.s = NS(
        _rsd=object(),
        _shared_session_id=uuid4(),
        _ensure_fresh_stream=AsyncMock(),
        _stream_ready=AsyncMock(),
        _device_silent=True,
    )
    m.session_valid = lambda: e.current(gen)
    gen = e.generation
    e.media = MediaSession(e, m, gen)
    e.media.observe(video_frame(), m.cover.revision, clock_ms(), False)
    return m


class ReconnectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_full_worker_drains_a_lost_share_before_retry_and_finishes_its_recording(self):
        from selfcheck import SAMPLE

        e = setup_engine()
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        peers = []
        events = []
        first_live, second_live = asyncio.Event(), asyncio.Event()

        def make_peer(rsd):
            peer = object.__new__(Mirror)
            peer.q = asyncio.Queue()
            peer.cover = app_screen()
            peer.s = NS(
                _device_disconnected=asyncio.Event(),
                _device_silent=False,
                _shared_session_id=uuid4(),
                _active_recv_task=NS(done=lambda: False),
                _last_packet_t=e.loop.time(),
                _stream_started_t=e.loop.time(),
                _request_recovery_idr=Mock(),
                _subscribers={peer.q: NS(needs_key=False)},
                _display_size=(128, 96),
                _display_rotation=0,
            )
            peer.start = AsyncMock()
            peer.need_refresh = True
            peer.reset_input = AsyncMock()
            peer.owned = True
            peer.q.put_nowait(b"\0\0\0\0\2" + SAMPLE)
            index = len(peers)

            async def close():
                await asyncio.sleep(0)
                events.append(("closed", index))
                return index > 0

            peer.close = close
            peers.append(peer)
            events.append(("open", index))
            return peer

        async def connect(request):
            await e.stream(None, request.generation, "27")

        async def wait(*args):
            await asyncio.Event().wait()

        def state(gen, status, message):
            if status == "live":
                (first_live if len(peers) == 1 else second_live).set()

        e.awake = wait
        e.status.connect(state)
        self.enterContext(patch.object(connection.ConnectionAttempt, "run", connect))
        self.enterContext(patch("iphonedesk.device.link.Mirror", side_effect=make_peer))
        self.enterContext(patch("iphonedesk.recovery.RETRY_DELAYS", (0.01,) * 5))
        worker = asyncio.create_task(e.main())
        try:
            await asyncio.wait_for(first_live.wait(), 3)
            gen = e.generation
            old = e.control
            old.permission = object()
            old.gate = object()
            old_media = e.media
            old_media.request("record", True, folder, Options(), peers[0].cover.revision)
            self.assertIsNotNone(old_media.capture)
            old_inputs = e.inputs
            e.receive_token = object()
            peers[0].s._device_disconnected.set()
            peers[0].q.put_nowait(b"")
            await asyncio.wait_for(second_live.wait(), 3)
            self.assertEqual(events, [("open", 0), ("closed", 0), ("open", 1)])
            self.assertEqual(e.generation, gen + 1)
            self.assertEqual(peers[1].previous_stream, (peers[0].s._shared_session_id, False))
            self.assertIsNot(e.inputs, old_inputs)
            for peer in peers:
                peer.reset_input.assert_awaited_once()
            self.assertIsNot(e.control, old)
            self.assertIsNot(e.media, old_media)
            old_inputs.enqueue("home", (), time.monotonic())
            self.assertFalse(old_inputs.pending or e.inputs.pending)
            self.assertFalse(e.receive_token or e.media.capture or e.control.permission or old.permission)
            self.assertTrue(old_media.closed)
            self.assertIsNone(old_media.capture)
            self.assertEqual(e.target, TARGET)
            self.assertEqual(e.transport, "wifi")
            async with asyncio.timeout(3):
                while e.saves.pending("record"):
                    await asyncio.sleep(0.005)
            e.media.request("record", True, folder, Options(), peers[1].cover.revision)
        finally:
            e.closing = True
            e.change(False)
            await asyncio.wait_for(worker, 4)
            e.saves.close()
        self.assertEqual(events[-1], ("closed", 1))
        self.assertFalse(e.running or e.frames or e.media)
        self.assertEqual(len(list(folder.glob("*.mp4"))), 2)
        self.assertFalse(list(folder.glob("*.partial.*")))

    async def test_only_previously_live_and_explicitly_chosen_transport_retries(self):
        for route in ("usb", "wifi"):
            for read_only in (False, True):
                e = setup_engine(route, read_only)
                gen = e.generation
                self.assertFalse(recovery.next_attempt(e, LinkLost()))
                e.live_path = (route, TARGET, read_only)
                e.session = AsyncMock(side_effect=LinkLost())
                e.frames.append(video_frame())
                e.receive_token = object()
                e.allow_stills = True
                await e._run_session(gen)
                self.assertTrue(e.current(gen + 1))
                self.assertEqual((e.transport, e.target, e.view_only), (route, TARGET, read_only))
                self.assertEqual(e.retry, 1)
                self.assertFalse(e.frames or e.receive_token or e.allow_stills or e.running)
                self.assertFalse(e.current(gen))

    async def test_no_reconnect_after_denial_mismatch_shutdown_or_initial_failure(self):
        e = setup_engine()
        for exc in (NotReady("locked"), StreamInterrupted("busy"), ValueError(), ConnectionResetError()):
            e.live_path = ("wifi", TARGET, False)
            self.assertFalse(recovery.next_attempt(e, exc))
        for path in (("usb", TARGET, False), ("wifi", OTHER, False), ("wifi", TARGET, True), None):
            e.live_path = path
            self.assertFalse(recovery.next_attempt(e, LinkLost()))
        e.live_path = ("wifi", TARGET, False)
        e.auto_reconnect = False
        self.assertFalse(recovery.next_attempt(e, LinkLost()))
        e.auto_reconnect = e.closing = True
        self.assertFalse(recovery.next_attempt(e, LinkLost()))
        for route in ("register", "allow", "check_wifi", "check_usb", "address"):
            e = setup_engine(route)
            e.live_path = route, TARGET, False
            self.assertFalse(recovery.next_attempt(e, LinkLost()))

    async def test_bounded_retries_stop_at_picker_without_replaying_old_generation(self):
        e = setup_engine()
        e.live_path = e.transport, TARGET, False
        e.session = AsyncMock(side_effect=LinkLost("lost"))
        for i in range(1, len(recovery.RETRY_DELAYS) + 1):
            await e._run_session(e.generation)
            self.assertTrue(e.enabled)
            self.assertEqual(e.retry, i)
        await e._run_session(e.generation)
        self.assertFalse(e.enabled)
        self.assertEqual(e.reason, "lost")
        self.assertEqual(e.session.await_count, 1 + len(recovery.RETRY_DELAYS))

    async def test_cancel_or_device_change_interrupts_backoff_before_device_io(self):
        for disable in (True, False):
            e = setup_engine()
            e.live_path = ("wifi", TARGET, False)
            e.retry = 1
            entered = asyncio.Event()
            e.say = lambda *args, event=entered: event.set()
            with patch.object(connection.ConnectionAttempt, "run", new_callable=AsyncMock) as start:
                task = asyncio.create_task(e._run_session(e.generation))
                await asyncio.wait_for(entered.wait(), 0.5)
                if disable:
                    e.change(False)
                else:
                    e.change(True, "usb", OTHER, view_only=True)
                await asyncio.wait_for(task, 0.5)
                start.assert_not_awaited()
                self.assertEqual(e.enabled, not disable)
                self.assertEqual(e.retry, 0)
                self.assertIsNone(e.live_path)

    async def test_late_loss_after_user_stop_cannot_arm_reconnect(self):
        e = setup_engine()
        e.live_path = ("wifi", TARGET, False)

        async def replaced(_):
            e.change(False)
            raise LinkLost()

        e.session = replaced
        await e._run_session(e.generation)
        self.assertFalse(e.enabled)
        self.assertEqual(e.retry, 0)

    async def test_usb_retry_checks_both_identities_and_never_prepares_a_new_developer_image(self):
        for serial, peer, services in (
            ("another", "original", True),
            ("original", "another", True),
            ("original", "original", False),
            ("original", "original", True),
        ):
            e = setup_engine("usb", True)
            e.retry = 1
            e.stream = AsyncMock()
            conn = AsyncMock()
            rsd = conn.aopen.return_value
            rsd.udid, rsd.product_type = peer, "iPhone17,1"
            rsd.peer_info = {"Services": {DisplayService.SERVICE_NAME: {}} if services else {}}
            with (
                patch.object(connection, "find_phone", return_value=serial) as find,
                patch.object(connection, "check_phone", return_value="27"),
                patch.object(connection, "tunnel", return_value=conn),
                patch.object(connection, "auto_mount") as mount,
            ):
                request = connection.ConnectionAttempt(e, e.generation)
                if serial == peer == "original" and services:
                    await request.run()
                    e.stream.assert_awaited_once_with(rsd, e.generation, "27")
                else:
                    with self.assertRaises(NotReady):
                        await request.run()
                    e.stream.assert_not_awaited()
                find.assert_awaited_once_with(TARGET)
                mount.assert_not_awaited()

    async def test_does_not_stop_another_clients_stream_while_waiting_for_ours(self):
        e = setup_engine()
        m = share(e)
        m.previous_stream = (uuid4(), False)
        ctx, service = service_context()
        with patch("iphonedesk.device.link.DisplayService", return_value=ctx):
            for identity in (m.previous_stream[0], uuid4()):
                row = {"connection": {"options": {"avcMediaStreamOptionClientSessionID": {"uuid": identity}}}}
                service.get_media_stream_server_status.return_value = {"sessions": [row]}
                with self.assertRaises(NotReady) as caught:
                    await m.start()
                self.assertEqual(isinstance(caught.exception, LinkLost), identity == m.previous_stream[0])
        service.stop_media_stream.assert_not_awaited()
        m.s._ensure_fresh_stream.assert_not_awaited()


class ManualWakeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.e = e = setup_engine()
        self.m = m = share(e)
        self.addAsyncCleanup(e.media.close)
        self.addCleanup(e.saves.close)
        e.inputs = InputQueue(e, m, e.generation)
        m.cover.update({"lockScreenVisible": True})
        m.cover.display({"backlightState": "off"})
        m.s._display_id = 1
        m.s._ensure_hid = AsyncMock()
        self.button = AsyncMock()
        m.s._indigo = NS(send_button=self.button)
        m.prepare_input = AsyncMock()
        m.reset_input = AsyncMock()
        ctx, info = service_context()
        self.enterContext(patch("iphonedesk.device.link.DeviceInfoService", return_value=ctx))
        self.display = info.get_display_info
        self.display.return_value = {"displays": [{"displayId": 1, "backlightState": "off"}]}

    async def send(self, *actions):
        for action in actions:
            self.e.send(action)
        await asyncio.sleep(0)  # Run the engine's call_soon_threadsafe callbacks.
        queue = self.e.inputs
        while queue.pending:
            await queue._manual(*queue.pending.popleft())

    async def test_paused_share_allows_only_one_explicit_wake_until_cooldown(self):
        e = self.e
        e.pause_video(e.generation)
        self.assertTrue(e.can_wake())
        await self.send("home", "lock", "wake", "wake")
        self.display.assert_awaited_once_with()
        self.assertEqual([a.args for a in self.button.await_args_list], [(12, 0x30, 1), (12, 0x30, 2)])
        self.m.prepare_input.assert_not_awaited()
        self.assertTrue(e.paused)
        self.assertFalse(e.can_control(e.generation))
        self.assertIsNone(self.m.input_valid)
        self.assertIsNone(self.m.input_revision)

    async def test_stale_picture_allows_waking_an_always_on_display(self):
        self.e.frame_time = time.monotonic() - INPUT_TTL - 1
        self.m.cover.update({"lockScreenVisible": False})
        self.m.cover.display({"backlightState": "alwaysOn"})
        self.display.return_value = {"displays": [{"displayId": 1, "backlightState": "alwaysOn"}]}
        self.assertFalse(self.e.can_control(self.e.generation))
        await self.send("lock", "wake")
        self.m.prepare_input.assert_not_awaited()
        self.assertEqual(self.button.await_count, 2)

    async def test_wake_requires_confirmed_sleep_and_a_current_interactive_share(self):
        e, cover = self.e, self.m.cover
        for state in (None, "activeOn", "inactive", "unknown"):
            cover.display({"backlightState": state})
            self.assertFalse(e.can_wake())
            self.display.return_value = {"displays": [{"displayId": 1, "backlightState": state}]}
            e.inputs.last_power = float("-inf")
            await self.send("wake")
        self.assertEqual(self.display.await_count, 4)
        self.button.assert_not_awaited()
        self.m.s._ensure_hid.reset_mock()
        e.inputs.last_power = float("-inf")
        self.display.return_value = {"displays": [{"displayId": 1, "backlightState": "off"}]}
        cover.display({"backlightState": "off"})
        for state in ({}, {"lockScreenVisible": True, "standByVisible": True}):
            cover.update(state)
            self.assertFalse(e.can_wake())
            await self.send("wake")
        cover.update({"lockScreenVisible": True})
        for attr, value in (("minimized", True), ("view_only", True), ("running", False)):
            with patch.object(e, attr, value):
                self.assertFalse(e.can_wake())
                await self.send("wake")
        e.change(True, "usb", OTHER)
        self.assertFalse(e.can_wake())
        await self.send("wake")
        self.m.s._ensure_hid.assert_not_awaited()
        self.button.assert_not_awaited()

    async def test_inactive_on_can_wake_only_on_the_lock_screen(self):
        cover = self.m.cover
        panel = {"displayId": 1, "external": False, "primary": True, "backlightState": "inactiveOn"}
        external = {"displayId": 2, "external": True, "backlightState": "activeOn"}
        self.display.return_value = {"displays": [panel, external]}
        cover.update({"lockScreenVisible": False})
        cover.display(panel)
        self.assertFalse(self.e.can_wake())
        self.assertFalse(await self.m.sleeping_display())
        cover.update({"standByVisible": True, "lockScreenVisible": True})
        self.assertFalse(self.e.can_wake())
        cover.update({"standByVisible": False, "lockScreenVisible": True})
        self.assertTrue(self.e.can_wake())
        self.e.pause_video(self.e.generation)
        await recovery.VideoRecovery(self.e, self.m, self.e.generation).check_sleep()
        await self.send("wake", "wake")
        self.assertEqual([a.args for a in self.button.await_args_list], [(12, 0x30, 1), (12, 0x30, 2)])

    async def test_shortcut_can_recheck_missed_sleep_without_toggling_an_awake_screen(self):
        self.m.cover.display({"backlightState": "activeOn"})
        self.assertFalse(self.e.can_wake())
        panel = {"displayId": 1, "backlightState": "activeOn"}
        self.display.return_value = {"displays": [panel]}
        await self.send("wake")
        self.button.assert_not_awaited()
        self.e.inputs.last_power = float("-inf")
        panel["backlightState"] = "inactiveOn"
        await self.send("wake")
        self.assertEqual(self.display.await_count, 2)
        self.assertEqual(self.button.await_count, 2)

    async def test_wake_rechecks_the_target_and_all_builtin_panels(self):
        off = {"displayId": 1, "backlightState": "off"}
        on = {"displayId": 2, "backlightState": "activeOn"}
        for panels in ([], [{"displayId": 2, "backlightState": "off"}], [{"displayId": 1}], [off, on]):
            self.display.return_value = {"displays": panels}
            with self.assertRaises(NotReady):
                await self.m.wake()
        self.button.assert_not_awaited()

    async def test_wake_expires_before_hid_or_if_the_display_cycles_during_attachment(self):
        stamp = time.monotonic()
        with patch("iphonedesk.inputs.time", monotonic=lambda: stamp + INPUT_TTL + 1):
            await self.e.inputs._manual("wake", (), stamp)
        self.m.s._ensure_hid.assert_not_awaited()

        def cycle():
            self.m.cover.display({"backlightState": "activeOn"})
            self.m.cover.display({"backlightState": "off"})

        self.m.s._ensure_hid.side_effect = cycle
        await self.send("wake")
        self.m.s._ensure_hid.assert_awaited_once()
        self.button.assert_not_awaited()

    async def test_wake_cancels_if_phone_wakes_during_display_query(self):
        def stale_reply():
            self.m.cover.display({"backlightState": "activeOn"})
            return self.display.return_value

        self.display.side_effect = stale_reply
        await self.send("wake")
        self.display.assert_awaited_once_with()
        self.button.assert_not_awaited()

    async def test_sleep_probe_survives_a_concurrent_cover_event(self):
        def change():
            self.m.cover.update({"lockScreenVisible": False})
            return self.display.return_value

        self.display.side_effect = change
        await recovery.VideoRecovery(self.e, self.m, self.e.generation).check_sleep()
        self.assertTrue(self.e.can_wake())

    async def test_new_lock_button_cannot_consume_second_half_of_double_click(self):
        await self.send("wake")
        self.m.cover.display({"backlightState": "activeOn"})
        self.m.cover.update({"lockScreenVisible": False})
        await self.send("lock")
        self.m.prepare_input.assert_not_awaited()
        self.assertEqual(self.button.await_count, 2)

    async def test_failed_wake_still_releases_the_button_without_replay_or_hid_reset(self):
        self.button.side_effect = [ConnectionResetError(), None]
        await self.send("wake", "wake")
        self.assertEqual([a.args for a in self.button.await_args_list], [(12, 0x30, 1), (12, 0x30, 2)])
        self.m.reset_input.assert_not_awaited()
        self.assertIsNone(self.m.input_valid)
        self.assertIsNone(self.m.input_revision)


class VideoRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.e = e = setup_engine()
        self.m = m = share(e)
        self.gen = e.generation
        self.restore = recovery.VideoRecovery(e, m, self.gen)
        e.inputs = InputQueue(e, m, self.gen)
        e.control = Commands(e, m, self.gen)
        self.addAsyncCleanup(e.media.close)
        self.addCleanup(e.saves.close)

    async def test_stale_pause_and_new_frame_revoke_commands_cancel_input_and_end_recording(self):
        e, m = self.e, self.m
        e.inputs.enqueue("typing", ("sensitive draft",), time.monotonic())
        job = Mock()
        e.inputs.pending.append(("command", (job,), time.monotonic()))
        control = e.control
        control.gate, control.pairing, control.permission = object(), object(), object()
        control.listener = Mock()
        control.listener.stop.is_set.return_value = False
        control.deadline = time.monotonic() + 90
        previous = time.monotonic()
        e.receive_token = object()
        e.frames.append(video_frame())
        capture = Mock()
        e.media.capture = capture
        e.pause_video(self.gen)
        self.assertTrue(e.paused)
        self.assertFalse(e.can_control(self.gen))
        self.assertFalse(control.enabled or control.gate or control.pairing or control.permission)
        self.assertFalse(e.frames or e.receive_token or e.media.latest)
        self.assertEqual([item[0] for item in e.inputs.pending], ["release"])
        job.cancel.assert_called_once()
        capture.stop.assert_called_once()
        e.send("home")
        await asyncio.sleep(0)
        self.assertEqual(len(e.inputs.pending), 1)
        e._publish_frame(self.gen, "27", Mock(), video_frame(), m.cover.revision, clock_ms())
        self.assertTrue(e.can_control(self.gen))
        self.assertFalse(e.can_control(self.gen, previous))
        self.assertFalse(e.paused or e.media.capture or control.enabled)
        self.assertEqual(len(e.frames), 1)

    async def test_delayed_hid_preparation_never_sends_after_pause_and_resume(self):
        e, m = self.e, self.m
        started, ready = asyncio.Event(), asyncio.Event()

        async def wait(action):
            started.set()
            await ready.wait()

        m.prepare_input = wait
        m.home = AsyncMock()
        e.inputs.enqueue("home", (), time.monotonic())
        task = asyncio.create_task(e.inputs.run())
        try:
            await asyncio.wait_for(started.wait(), 1)
            e.pause_video(self.gen)
            e._publish_frame(self.gen, "27", Mock(), video_frame(), m.cover.revision, clock_ms())
            ready.set()
            await asyncio.sleep(0.02)
            m.home.assert_not_awaited()
        finally:
            await stop_task(task)

    async def test_media_busy_waits_for_hd_and_does_not_attach_a_new_phone(self):
        m = self.m
        busy = RuntimeError("busy")
        m.s._ensure_fresh_stream.side_effect = [busy, None]
        self.restore.check_owner = AsyncMock()
        self.restore.wait_for_media = AsyncMock()
        self.e.pause_video(self.gen)
        with patch.object(recovery, "is_media_in_use_error", side_effect=lambda error: error is busy):
            await self.restore.restart()
        self.assertEqual(self.restore.check_owner.await_count, 2)
        self.restore.wait_for_media.assert_awaited_once()
        self.assertTrue(m.need_refresh)
        self.assertTrue(self.e.paused)
        self.assertFalse(self.e.can_control(self.gen))
        m.s._stream_ready.wait.assert_awaited_once()
        self.assertEqual(self.e.generation, self.gen)

    async def test_third_timeout_reports_a_lost_connection(self):
        self.restore.check_owner = AsyncMock(side_effect=TimeoutError)
        with patch.object(recovery.asyncio, "sleep", AsyncMock()) as pause, self.assertRaises(LinkLost):
            await self.restore.restart()
        self.assertEqual(self.restore.check_owner.await_count, 3)
        self.assertEqual(pause.await_count, 2)

    async def test_lost_tunnel_and_competing_media_session_are_distinct(self):
        for disconnected in (True, False):
            ctx, service = service_context()
            if disconnected:
                service.get_media_stream_server_status.side_effect = ConnectionResetError
            else:
                service.get_media_stream_server_status.return_value = {"sessions": [{}]}
            with (
                patch.object(recovery, "DisplayService", return_value=ctx),
                self.assertRaises(NotReady) as error,
            ):
                await self.restore.restart()
            self.assertEqual(isinstance(error.exception, LinkLost), disconnected)
            self.m.s._ensure_fresh_stream.assert_not_awaited()
            service.stop_media_stream.assert_not_awaited()

    async def test_real_hevc_pump_restarts_and_waits_for_a_decoded_hd_frame(self):
        from selfcheck import SAMPLE

        e, m = self.e, self.m
        m.q = asyncio.Queue()
        m.s._display_size = (128, 96)
        m.s._display_rotation = 0
        m.s._device_disconnected = asyncio.Event()
        m.s._active_recv_task = NS(done=lambda: False)
        m.s._subscribers = {m.q: NS(needs_key=False)}
        m.s._request_recovery_idr = Mock()
        m.s._last_packet_t = m.s._stream_started_t = e.loop.time()
        ctx, service = service_context()
        service.get_media_stream_server_status.return_value = {"sessions": []}
        self.enterContext(patch.object(recovery, "DisplayService", return_value=ctx))
        signal = []
        e.video_changed.connect(lambda gen, paused: signal.append(paused))
        task = asyncio.create_task(e.pump(m, self.gen, "27"))
        try:
            async with asyncio.timeout(2):
                while m.s._device_silent:
                    await asyncio.sleep(0.005)
                self.assertFalse(e.can_control(self.gen))
                self.assertTrue(e.paused)
                m.q.put_nowait(b"\0\0\0\0\2" + SAMPLE)
                while e.paused:
                    await asyncio.sleep(0.005)
                self.assertEqual(signal, [True, False])
                self.assertEqual(e.received, 1)
                self.assertTrue(e.can_control(self.gen))
                self.assertEqual(e.frames[-1][1:3], (128, 96))
                m.s._ensure_fresh_stream.assert_awaited_once_with(force=True)
        finally:
            await stop_task(task)

    async def test_temporary_picture_never_authorizes_input_recording_or_remote_access(self):
        e = self.e
        e.pause_video(self.gen)
        with patch.object(recovery, "native_png", return_value=png()) as screenshot:
            await self.restore.still()
            screenshot.assert_not_awaited()
            e.allow_stills = True
            await self.restore.still()
            self.assertEqual(e.preview[2][1:3], (812, 1756))
            self.assertFalse(e.frames or e.media.latest or e.control.latest or e.control.enabled)
            self.assertFalse(e.can_control(self.gen))
            self.assertEqual(e.received, 0)
            self.m.cover.update({"lockScreenVisible": True})
            await self.restore.still()
            screenshot.assert_awaited_once()

    async def test_late_still_after_change_is_discarded_before_decode(self):
        self.e.pause_video(self.gen)
        self.e.allow_stills = True

        async def switched(*args):
            self.e.change(True, "usb", OTHER)
            return png()

        with (
            patch.object(recovery, "native_png", side_effect=switched),
            patch.object(recovery, "decode_still") as decode,
        ):
            await self.restore.still()
        decode.assert_not_called()
        self.assertIsNone(self.e.preview)

    async def test_hardware_button_pairs_are_bounded_and_guarded_in_view_only(self):
        sent = AsyncMock()
        self.m.s._indigo = NS(send_button=sent)
        self.m.s._ensure_hid = AsyncMock()
        for name, code in (("volume_up", 0xE9), ("volume_down", 0xEA), ("lock", 0x30), ("siri", 0xCF)):
            with patch("iphonedesk.device.link.asyncio.sleep", new_callable=AsyncMock) as delay:
                await self.m.button(name)
                delay.assert_awaited_once_with(1.0 if name == "siri" else 0.05)
            self.assertEqual(
                [item.args for item in sent.await_args_list[-2:]], [(12, code, 1), (12, code, 2)]
            )
        self.m.view_only = True
        with self.assertRaises(NotReady):
            await self.m.button("lock")
        self.assertEqual(sent.await_count, 8)

    async def test_hid_can_detect_a_transport_loss_before_video_times_out(self):
        e, m = self.e, self.m
        m.reset_input = AsyncMock(side_effect=ConnectionResetError())
        e.inputs.enqueue("key", (3,), time.monotonic())
        with self.assertRaises(LinkLost) as lost:
            await e.inputs._recover("down", ConnectionResetError())
        self.assertEqual(recovery.next_attempt(e, lost.exception), 1)
        self.assertFalse(e.inputs.pending)
        m.reset_input.side_effect = NotReady("access denied")
        with self.assertRaises(NotReady) as denied:
            await e.inputs._recover("down", ValueError())
        self.assertEqual(recovery.next_attempt(e, denied.exception), 0)

    async def test_late_decoded_frame_is_never_published_or_used_to_resume(self):
        e, m = self.e, self.m
        e.frame_time = time.monotonic()
        m.q = asyncio.Queue()
        m.q.put_nowait(b"picture")
        video = Mock()
        video.poll.return_value = 1
        video.decode = AsyncMock(return_value=video_frame())

        def stop_after_request(*args):
            self.assertTrue(e.paused)
            e.change(False)

        video.decoder_failed.side_effect = stop_after_request
        with (
            patch("iphonedesk.video.Playback", return_value=video),
            patch("iphonedesk.engine.clock_ms", side_effect=[1234, 3500]),
        ):
            await asyncio.wait_for(e.pump(m, self.gen, "27"), 1)
        self.assertFalse(e.frames or e.received)
        video.delivered.assert_not_called()
