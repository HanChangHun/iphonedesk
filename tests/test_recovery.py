"""Offline failures of video, device ownership and transport have distinct recovery rules."""

import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, call, patch
from uuid import uuid4

from pymobiledevice3.exceptions import CoreDeviceError
from pymobiledevice3.services.notification_proxy import NotificationStateError

from iphonedesk import connection, recovery
from iphonedesk.commands.control import Commands
from iphonedesk.device.link import (
    CAMERA_NOTIFICATIONS,
    CameraPower,
    DeskStream,
    DisplayService,
    LinkLost,
    Mirror,
    NotReady,
    device_hash,
)
from iphonedesk.diagnostics import Code
from iphonedesk.engine import STOP_UNCONFIRMED, WAIT_AUTO_LIMIT, WAIT_POLL_SECONDS, WAIT_RESUMED, Engine
from iphonedesk.inputs import INPUT_TTL, InputQueue
from iphonedesk.media.diagnostics import Options, clock_ms
from iphonedesk.media.session import MediaSession
from iphonedesk.video import StreamInterrupted
from tests.fixtures import app_screen, service_context, stop_task, video_frame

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


def video_peer(loop):
    peer = object.__new__(Mirror)
    peer.q = asyncio.Queue()
    peer.cover = app_screen()
    peer.s = NS(
        _device_disconnected=asyncio.Event(),
        _device_silent=False,
        _shared_session_id=uuid4(),
        _active_recv_task=NS(done=lambda: False),
        _last_packet_t=loop.time(),
        _stream_started_t=loop.time(),
        _request_recovery_idr=Mock(),
        _subscribers={peer.q: NS(needs_key=False)},
        _display_size=(128, 96),
        _display_rotation=0,
    )
    peer.start = AsyncMock()
    peer.need_refresh = True
    peer.reset_input = AsyncMock()
    peer.owned = True
    peer.close = AsyncMock(return_value=True)
    return peer


class ReconnectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_full_worker_drains_a_lost_share_before_retry_and_finishes_its_recording(self):
        from selfcheck import SAMPLE

        e = setup_engine()
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        peers = []
        events = []
        first_live, second_live = asyncio.Event(), asyncio.Event()

        def make_peer(rsd):
            peer = video_peer(e.loop)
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
                await e._run_session(gen)
                self.assertTrue(e.current(gen + 1))
                self.assertEqual((e.transport, e.target, e.view_only), (route, TARGET, read_only))
                self.assertEqual(e.retry, 1)
                self.assertFalse(e.frames or e.receive_token or e.running)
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


def camera_proxy(test, initial=(0, 0)):
    query, reader = service_context()
    observer, relay = service_context()
    reader.notify_get_state.side_effect = initial
    queue = asyncio.Queue()

    async def receive():
        while True:
            event = await queue.get()
            if isinstance(event, Exception):
                raise event
            yield event

    relay.receive_notification = receive
    factory = test.enterContext(
        patch("iphonedesk.device.link.RemoteNotificationProxyService", side_effect=[observer, query])
    )
    return NS(query=query, reader=reader, observer=observer, relay=relay, queue=queue, factory=factory)


class CameraPowerTests(unittest.IsolatedAsyncioTestCase):
    async def test_snapshot_and_relays_are_separate_and_missing_state_disables_observation(self):
        proxy = camera_proxy(self, (1, 0))
        camera = CameraPower(object())
        task = asyncio.create_task(camera.watch())
        self.addAsyncCleanup(stop_task, task)
        async with asyncio.timeout(2):
            await camera.activated.wait()
            proxy.query.__aexit__.assert_awaited_once()
            proxy.reader.notify_register_dispatch.assert_not_called()
            proxy.relay.notify_get_state.assert_not_called()
            names = [call(name) for name in CAMERA_NOTIFICATIONS]
            self.assertEqual(proxy.reader.notify_get_state.await_args_list, names)
            self.assertEqual(proxy.relay.notify_register_dispatch.await_args_list, names)
            self.assertEqual((camera.back, camera.front), (1, 0))
            back, front = CAMERA_NOTIFICATIONS
            for name, state in [(back, 0), (front, 1), (front, 0), (back, 1)]:
                proxy.queue.put_nowait(NS(command="RelayNotification", name=name, state=state))
                await (camera.activated if state else camera.cleared).wait()
                self.assertTrue(camera.supported)
                self.assertEqual(camera.active, bool(state))
                self.assertNotEqual(camera.activated.is_set(), camera.cleared.is_set())
            proxy.queue.put_nowait(NS(command="RelayNotification", name=back, state=None))
            await task
        self.assertFalse(camera.supported or camera.active)
        self.assertTrue(camera.cleared.is_set())
        proxy.observer.__aexit__.assert_awaited_once()

    async def test_registered_before_snapshot_and_only_relays_change_state(self):
        proxy = camera_proxy(self)
        camera = CameraPower(object())
        back, front = CAMERA_NOTIFICATIONS

        async def snapshot(name):
            self.assertEqual(proxy.relay.notify_register_dispatch.await_args_list, [call(back), call(front)])
            if name == back:
                proxy.queue.put_nowait(NS(command="Other", name=front, state=1))
                proxy.queue.put_nowait(NS(command="RelayNotification", name=back, state=1))
            return 0

        proxy.reader.notify_get_state.side_effect = snapshot
        task = asyncio.create_task(camera.watch())
        self.addAsyncCleanup(stop_task, task)
        await asyncio.wait_for(camera.activated.wait(), 1)
        self.assertEqual((camera.back, camera.front), (1, 0))

    async def test_unsupported_query_and_boolean_states_end_observation(self):
        for initial in ([NotificationStateError(CAMERA_NOTIFICATIONS[0], 1)], (True, 0), (0, False)):
            proxy = camera_proxy(self, initial)
            camera = CameraPower(object())
            await asyncio.wait_for(camera.watch(), 1)
            self.assertFalse(camera.supported)
            proxy.observer.__aexit__.assert_awaited_once()
        for value in (True, False):
            proxy = camera_proxy(self, (1, 0))
            proxy.queue.put_nowait(NS(command="RelayNotification", name=CAMERA_NOTIFICATIONS[0], state=value))
            camera = CameraPower(object())
            await asyncio.wait_for(camera.watch(), 1)
            self.assertFalse(camera.supported or camera.active)

    async def test_transient_observer_drop_resubscribes_and_reads_new_snapshot(self):
        proxy = camera_proxy(self, (0, 1, 1, 0))
        proxy.factory.side_effect = [proxy.observer, proxy.query] * 2
        camera = CameraPower(object())
        self.enterContext(patch("iphonedesk.device.link.CAMERA_RETRY_DELAY", 0.01))
        task = asyncio.create_task(camera.watch())
        self.addAsyncCleanup(stop_task, task)
        async with asyncio.timeout(2):
            await camera.activated.wait()
            proxy.queue.put_nowait(asyncio.IncompleteReadError(b"", 4))
            await camera.disconnected.wait()
            self.assertFalse(camera.supported or camera.active)
            await camera.activated.wait()
        self.assertFalse(camera.disconnected.is_set())
        self.assertEqual((camera.back, camera.front), (1, 0))
        self.assertEqual(proxy.relay.notify_register_dispatch.await_count, 4)


class MediaWaitTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.e = e = setup_engine()
        self.gen = e.generation
        self.rsd = NS(service=NS(address=("::1", 0)))
        self.addCleanup(e.saves.close)
        self.modes, self.notices, self.states = [], [], []
        e.wait_changed.connect(lambda gen, mode, detail: self.modes.append((gen, mode, detail)))
        e.wait_notice.connect(lambda gen, message: self.notices.append((gen, message)))
        e.status.connect(lambda gen, state, message: self.states.append(state))
        self.awake = False

        async def awake(*args):
            self.awake = True
            try:
                await asyncio.Event().wait()
            finally:
                self.awake = False

        e.awake = AsyncMock(side_effect=awake)

    async def until(self, check):
        async with asyncio.timeout(3):
            while not check():
                await asyncio.sleep(0.002)

    def start(self, *peers):
        self.mirror = self.enterContext(patch("iphonedesk.device.link.Mirror", side_effect=peers))
        task = asyncio.create_task(self.e.stream(self.rsd, self.gen, "27"))
        self.addAsyncCleanup(stop_task, task)
        return task

    @staticmethod
    def frame(peer):
        from selfcheck import SAMPLE

        peer.q.put_nowait(b"\0\0\0\0\2" + SAMPLE)

    async def live_camera(self):
        self.proxy = camera_proxy(self)
        self.first, self.second = video_peer(self.e.loop), video_peer(self.e.loop)
        self.enterContext(patch("iphonedesk.engine.WAIT_POLL_SECONDS", 0.02))
        self.enterContext(patch("iphonedesk.engine.CAMERA_CLEAR_DEBOUNCE", 0.12))
        self.task = self.start(self.first, self.second)
        self.frame(self.first)
        await self.until(lambda: self.e.running)

    def power(self, state, *, front=False):
        name = CAMERA_NOTIFICATIONS[int(front)]
        self.proxy.queue.put_nowait(NS(command="RelayNotification", name=name, state=state))

    async def resumed(self, *, connections=2):
        await self.until(lambda: self.second.start.await_count)
        self.frame(self.second)
        await self.until(lambda: self.e.running)
        self.assertEqual(self.mirror.call_args_list, [call(self.rsd), call(self.rsd)])
        self.assertEqual(self.proxy.factory.call_count, connections)
        self.assertEqual(self.notices, [(self.gen, WAIT_RESUMED)])
        self.assertEqual(self.modes[-1], (self.gen, "off", ""))

    async def test_camera_holds_tunnel_without_polling_across_lens_switch(self):
        await self.live_camera()
        self.power(1)
        await self.until(lambda: self.first.close.await_count)
        self.assertEqual(self.e.wait_mode, "busy")
        self.assertFalse(self.e.running)
        await asyncio.sleep(0.08)
        self.second.start.assert_not_awaited()
        self.power(0)
        await asyncio.sleep(0.03)
        self.power(1, front=True)
        await asyncio.sleep(0.15)
        self.second.start.assert_not_awaited()
        self.power(0, front=True)
        await asyncio.sleep(0.05)
        self.second.start.assert_not_awaited()
        await self.resumed()

    async def test_only_sustained_unlocked_front_camera_pauses(self):
        self.enterContext(patch("iphonedesk.engine.FRONT_CAMERA_SETTLE", 0.08))
        await self.live_camera()
        self.first.cover.visible = True
        self.power(1, front=True)
        await asyncio.sleep(0.18)
        self.first.close.assert_not_awaited()
        self.first.cover.visible = False
        self.power(0, front=True)
        self.power(1, front=True)
        await asyncio.sleep(0.02)
        self.first.close.assert_not_awaited()
        await self.until(lambda: self.first.close.await_count)
        self.assertEqual(self.e.wait_mode, "busy")

    async def test_lost_camera_state_falls_back_to_polling_instead_of_hanging(self):
        await self.live_camera()
        self.power(1)
        await self.until(lambda: self.first.close.await_count)
        self.power(None)
        await self.resumed()

    async def test_camera_activation_interrupts_9022_poll_until_explicit_retry(self):
        self.proxy = camera_proxy(self)
        self.first, self.second = video_peer(self.e.loop), video_peer(self.e.loop)
        self.first.start.side_effect = CoreDeviceError(code=9022)
        self.enterContext(patch("iphonedesk.engine.WAIT_POLL_SECONDS", 0.08))
        self.start(self.first, self.second)
        await self.until(lambda: self.first.close.await_count)
        self.power(1)
        await asyncio.sleep(0.15)
        self.second.start.assert_not_awaited()
        # Simulate a missed power-off relay. The click must read a fresh snapshot.
        self.proxy.factory.side_effect = [self.proxy.query]
        self.proxy.reader.notify_get_state.side_effect = (0, 0)
        self.e.retry_wait(self.gen)
        await self.resumed(connections=3)
        self.assertEqual(self.proxy.reader.notify_get_state.await_count, 4)
        self.assertEqual(self.modes[-2], (self.gen, "reconnecting", ""))

    async def test_manual_pause_revokes_access_before_release_and_upgrades_to_camera_wait(self):
        await self.live_camera()
        e = self.e
        release = asyncio.Event()
        self.first.close.side_effect = release.wait
        e.set_receiving(True)
        self.assertIsNotNone(e.receiving(self.gen))
        with patch.object(e.control, "disable", wraps=e.control.disable) as disable:
            self.assertTrue(e.pause_for_media(self.gen))
            disable.assert_called_once()
        self.assertFalse(e.pause_for_media(self.gen))
        self.assertFalse(e.inputs.active() or e.can_control(self.gen) or e.frames or e.receive_token)
        e._publish_frame(self.gen, "27", Mock(), video_frame(), 0, clock_ms())
        self.assertFalse(e.running or e.frames)
        await self.until(lambda: self.first.close.await_count)
        self.assertFalse(self.modes)
        release.set()
        await self.until(lambda: self.modes)
        self.assertEqual(self.modes, [(self.gen, "manual", "")])
        self.power(1)
        await self.until(lambda: e.wait_mode == "busy")
        self.power(0)
        await self.resumed()

    async def test_manual_pause_ignores_face_id_then_resumes_after_sustained_front_camera(self):
        self.enterContext(patch("iphonedesk.engine.FRONT_CAMERA_SETTLE", 0.08))
        await self.live_camera()
        self.assertTrue(self.e.pause_for_media(self.gen))
        await self.until(lambda: self.modes)
        self.power(1, front=True)
        await asyncio.sleep(0.02)
        self.power(0, front=True)
        await asyncio.sleep(0.12)
        self.assertEqual(self.modes, [(self.gen, "manual", "")])
        self.second.start.assert_not_awaited()
        self.power(1, front=True)
        await self.until(lambda: self.e.wait_mode == "busy")
        self.power(0, front=True)
        await self.resumed()
        self.assertEqual(self.modes[-2], (self.gen, "reconnecting", ""))

    async def test_camera_unconfirmed_stop_never_announces_busy(self):
        await self.live_camera()
        self.first.close.return_value = False
        self.power(1)
        await asyncio.wait_for(self.task, 2)
        self.assertEqual(self.e.reason, STOP_UNCONFIRMED)
        self.assertFalse(self.modes or self.e.wait_path)
        self.second.start.assert_not_awaited()

    async def test_manual_pause_never_polls_and_click_reuses_tunnel(self):
        await self.live_camera()
        self.assertTrue(self.e.pause_for_media(self.gen))
        await self.until(lambda: self.modes)
        await asyncio.sleep(0.1)
        self.second.start.assert_not_awaited()
        self.e.retry_wait(self.gen)
        await self.resumed()

    async def test_manual_unconfirmed_stop_never_enters_wait(self):
        await self.live_camera()
        self.first.close.return_value = False
        self.assertTrue(self.e.pause_for_media(self.gen))
        await asyncio.wait_for(self.task, 2)
        self.assertEqual(self.e.reason, STOP_UNCONFIRMED)
        self.assertFalse(self.modes or self.e.wait_path)
        self.second.start.assert_not_awaited()

    async def test_manual_tunnel_loss_stays_offline_without_retry(self):
        e = self.e
        proxy = camera_proxy(self)
        peer = video_peer(e.loop)
        self.enterContext(patch("iphonedesk.device.link.Mirror", return_value=peer))
        e.session = lambda gen: e.stream(self.rsd, gen, "27")
        with patch.object(recovery, "next_attempt") as retry:
            task = asyncio.create_task(e._run_session(self.gen))
            self.addAsyncCleanup(stop_task, task)
            self.frame(peer)
            await self.until(lambda: e.running)
            self.assertTrue(e.pause_for_media(self.gen))
            await self.until(lambda: self.modes)
            proxy.queue.put_nowait(ConnectionResetError())
            await asyncio.wait_for(task, 2)
            retry.assert_not_called()
        self.assertTrue(e._manual_wait)
        self.assertFalse(e.enabled or e.wait_path or e.reason or e.retry)
        self.assertEqual(self.modes[-1], (self.gen, "manual", ""))

    async def test_tunnel_exception_during_manual_wait_never_uses_live_path(self):
        e = self.e
        camera_proxy(self)
        peer = video_peer(e.loop)
        self.enterContext(patch("iphonedesk.device.link.Mirror", return_value=peer))
        e.session = lambda gen: e.stream(self.rsd, gen, "27")
        e.wait_manual = AsyncMock(side_effect=LinkLost())
        with patch.object(recovery, "next_attempt") as retry:
            task = asyncio.create_task(e._run_session(self.gen))
            self.addAsyncCleanup(stop_task, task)
            self.frame(peer)
            await self.until(lambda: e.running)
            self.assertTrue(e.pause_for_media(self.gen))
            await asyncio.wait_for(task, 2)
            retry.assert_not_called()
        self.assertTrue(e._manual_wait)
        self.assertFalse(e.enabled or e.wait_path or e.retry or e.reason)
        self.assertEqual(self.modes[-1], (self.gen, "manual", ""))

    async def test_minimize_manual_wait_cancels_observer(self):
        await self.live_camera()
        self.assertTrue(self.e.pause_for_media(self.gen))
        await self.until(lambda: self.modes)
        self.e.set_minimized(True)
        await asyncio.wait_for(self.task, 2)
        self.proxy.observer.__aexit__.assert_awaited_once()
        self.second.start.assert_not_awaited()

    async def test_stop_during_camera_wait_cancels_observer(self):
        await self.live_camera()
        self.power(1)
        await self.until(lambda: self.first.close.await_count)
        self.e.change(False)
        await asyncio.wait_for(self.task, 2)
        self.proxy.observer.__aexit__.assert_awaited_once()
        self.second.start.assert_not_awaited()

    async def test_initial_busy_retries_hd_and_announces_only_the_first_decoded_frame(self):
        e = self.e
        first, second, last = (video_peer(e.loop) for _ in range(3))
        first.start.side_effect = second.start.side_effect = CoreDeviceError(code=9022)
        self.assertEqual(WAIT_POLL_SECONDS, 5)
        self.enterContext(patch("iphonedesk.engine.WAIT_POLL_SECONDS", 0.01))
        e.retry = 4
        self.start(first, second, last)
        await self.until(lambda: e.media is not None)
        self.assertEqual(e.retry, 0)
        self.assertFalse(e.running or e.live_path or self.notices)
        self.assertNotIn("live", self.states)
        self.assertEqual(e.wait_mode, "busy")
        self.assertIsNone(e._wait_event)
        self.assertEqual(e._diagnostics.counts["wifi", "fail"], 1)
        self.assertEqual(e._diagnostics.counts["wifi", "ok"], 0)
        self.assertIn("media_busy", e.connection_report())
        first.close.assert_awaited_once()
        second.close.assert_awaited_once()
        self.frame(last)
        await self.until(lambda: e.running)
        self.frame(last)
        await self.until(lambda: e.received == 2)
        modes = ["busy", "off"]
        self.assertEqual(self.modes, [(self.gen, mode, "") for mode in modes])
        self.assertEqual(self.states, ["loading", "live"])
        self.assertEqual(self.notices, [(self.gen, WAIT_RESUMED)])
        self.assertEqual(e.wait_mode, "off")
        self.assertIsNone(e.wait_path)
        self.assertEqual(e.live_path, ("wifi", TARGET, False))

    async def test_busy_midstream_drains_recording_and_services_before_same_tunnel_resume(self):
        e = self.e
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        first, last = video_peer(e.loop), video_peer(e.loop)
        self.frame(first)
        first.s._ensure_fresh_stream = AsyncMock(side_effect=CoreDeviceError(code=9022))
        self.enterContext(patch.object(recovery.VideoRecovery, "check_owner", new_callable=AsyncMock))
        self.start(first, last)
        await self.until(lambda: e.running and self.awake)
        control, inputs, receiver, media = e.control, e.inputs, e.receiver, e.media
        control.permission = control.gate = object()
        e.receive_token = object()
        media.request("record", True, folder, Options(), first.cover.revision)
        self.assertIsNotNone(media.capture)
        media.playback = asyncio.create_task(asyncio.Event().wait())
        media.sound = "on"
        closed = []
        first.close.side_effect = lambda: closed.append((e.wait_mode, self.awake)) or True
        first.s._device_silent = True
        first.q.put_nowait(b"")
        await self.until(lambda: closed and self.modes and not e.saves.pending("record"))
        self.assertEqual(closed, [("busy", False)])
        self.assertEqual(self.modes, [(self.gen, "busy", "")])
        self.assertEqual(len(list(folder.glob("*.mp4"))), 1)
        self.assertTrue(media.closed and media.playback.cancelled())
        self.assertFalse(media.capture or control.permission or inputs.active() or e.receive_token)
        self.assertFalse(e.running or e.media or e.receiver or e.control or e.inputs or e.frames)
        self.assertIsNone(first.cover.on_change)
        self.frame(last)
        e.retry_wait(self.gen)
        await self.until(lambda: e.running)
        self.assertIsNot(e.receiver, receiver)
        self.assertIsNot(e.inputs, inputs)
        self.assertFalse(e.control.permission or e.media.capture or e.receive_token)
        self.assertEqual(self.states, ["loading", "live", "live"])
        self.assertEqual(self.notices, [(self.gen, WAIT_RESUMED)])
        self.assertEqual([call.args for call in self.mirror.call_args_list], [(self.rsd,), (self.rsd,)])

    async def test_unconfirmed_stop_aborts_wait(self):
        e = self.e
        peer = video_peer(e.loop)
        peer.close.return_value = False

        async def busy(mirror, gen, version):
            e._publish_frame(gen, version, Mock(), video_frame(), mirror.cover.revision, clock_ms())
            raise recovery.MediaBusy()

        e.pump = busy
        await asyncio.wait_for(self.start(peer), 2)
        self.assertEqual(e.reason, STOP_UNCONFIRMED)
        self.assertFalse(e.running or e.wait_path or self.notices)
        self.assertEqual(e.wait_mode, "off")
        self.mirror.assert_called_once()

    async def test_real_rejected_start_opens_no_capture_power_clipboard_commands_or_hid(self):
        e = self.e
        del e.awake
        forbidden = [
            "iphonedesk.media.session.ScreenCaptureService",
            "pymobiledevice3.services.power_assertion.PowerAssertionService",
            "iphonedesk.device.clipboard.PasteboardService",
            "iphonedesk.device.link.PasteboardService",
            "pymobiledevice3.remote.core_device.screen_stream.UniversalHIDServiceService",
            "pymobiledevice3.remote.core_device.screen_stream.IndigoHIDService",
            "iphonedesk.commands.control.Commands",
        ]
        services = [self.enterContext(patch(name)) for name in forbidden]
        ctx, service = service_context()
        service.get_media_stream_server_status.return_value = {"sessions": []}
        ctx.start_video_stream.side_effect = CoreDeviceError(code=9022)
        self.enterContext(patch("iphonedesk.device.link.DisplayService", return_value=ctx))
        self.enterContext(patch.object(DeskStream, "_resolve_display", new_callable=AsyncMock))
        udp = Mock(port=1234)
        self.enterContext(patch("iphonedesk.device.link.open_media_receiver", return_value=(udp, "::1")))
        self.enterContext(patch("iphonedesk.engine.WAIT_POLL_SECONDS", 0.01))
        task = asyncio.create_task(e.stream(self.rsd, self.gen, "27"))
        try:
            await self.until(lambda: ctx.start_video_stream.await_count >= 2 and e.wait_mode == "busy")
            e.set_minimized(True)
            await asyncio.wait_for(task, 1)
        finally:
            await stop_task(task)
        for service_type in services:
            service_type.assert_not_called()
        self.assertEqual(udp.close.call_count, ctx.start_video_stream.await_count)
        self.assertEqual(ctx.close.await_count, udp.close.call_count)
        self.assertFalse(e.wait_path or e.running)

    async def test_clicks_wake_only_one_poll_and_never_overlap_starts(self):
        e = self.e
        first, second = video_peer(e.loop), video_peer(e.loop)
        first.start.side_effect = CoreDeviceError(code=9022)
        release = asyncio.Event()

        async def busy():
            await release.wait()
            raise CoreDeviceError(code=9022)

        second.start.side_effect = busy
        task = self.start(first, second)
        await self.until(lambda: e.wait_mode == "busy")
        e.retry_wait(self.gen - 1)
        await asyncio.sleep(0.01)
        self.mirror.assert_called_once()

        def click():
            for _ in range(50):
                e.retry_wait(self.gen)

        await asyncio.to_thread(click)
        await self.until(lambda: second.start.await_count)
        for _ in range(10):
            e.retry_wait(self.gen)
        release.set()
        await self.until(lambda: e.wait_mode == "busy")
        await asyncio.sleep(0.02)
        self.assertEqual(self.mirror.call_count, 2)
        second.start.assert_awaited_once()
        e.change(False)
        await asyncio.wait_for(task, 1)
        self.assertIsNone(e.wait_path)

    async def test_cancelling_inflight_retry_drains_peer_and_forgets_wait_path(self):
        e = self.e
        first, second = video_peer(e.loop), video_peer(e.loop)
        first.start.side_effect = CoreDeviceError(code=9022)
        second.start.side_effect = asyncio.Event().wait
        task = self.start(first, second)
        await self.until(lambda: e.wait_mode == "busy")
        e.retry_wait(self.gen)
        await self.until(lambda: second.start.await_count)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(task, 1)
        second.close.assert_awaited_once()
        self.assertEqual(e.wait_mode, "off")
        self.assertFalse(e.wait_path or e.running or self.notices)
        self.assertFalse(recovery.next_attempt(e, LinkLost()))

    async def test_deadline_drains_a_retry_that_never_delivers_a_frame(self):
        e = self.e
        first, second = video_peer(e.loop), video_peer(e.loop)
        first.start.side_effect = CoreDeviceError(code=9022)
        self.enterContext(patch("iphonedesk.engine.WAIT_AUTO_LIMIT", 0.15))
        self.enterContext(patch("iphonedesk.engine.WAIT_POLL_SECONDS", 0.001))
        await asyncio.wait_for(self.start(first, second), 2)
        second.start.assert_awaited_once()
        second.close.assert_awaited_once()
        self.assertEqual(self.modes[-1], (self.gen, "manual", ""))
        self.assertFalse(e.reason or self.awake or e.running or e.wait_path or self.notices)
        self.assertNotIn("live", self.states)

    async def test_manual_timeout_releases_tunnel_and_does_not_flash_picker(self):
        self.assertEqual(WAIT_AUTO_LIMIT, 1800)
        e = self.e
        peer = video_peer(e.loop)
        peer.start.side_effect = CoreDeviceError(code=9022)
        self.enterContext(patch("iphonedesk.engine.WAIT_AUTO_LIMIT", 0.05))
        self.enterContext(patch("iphonedesk.device.link.Mirror", return_value=peer))
        tunnel_closed = asyncio.Event()

        async def connect(request):
            try:
                await e.stream(self.rsd, request.generation, "27")
            finally:
                tunnel_closed.set()

        self.enterContext(patch.object(connection.ConnectionAttempt, "run", connect))
        worker = asyncio.create_task(e.main())
        try:
            await self.until(lambda: tunnel_closed.is_set() and not e.enabled)
            self.assertEqual(self.modes, [(self.gen, "busy", ""), (self.gen, "manual", "")])
            self.assertEqual(self.states, ["loading"])
            self.assertFalse(e.reason or e.running or e.wait_path or self.notices)
            self.assertEqual(e.wait_mode, "off")
            peer.close.assert_awaited_once()
        finally:
            e.closing = True
            e.change(False)
            await asyncio.wait_for(worker, 1)

    async def test_wait_tunnel_reconnects_only_the_original_selection_before_or_after_live(self):
        e = self.e
        e.auto_reconnect = False
        self.enterContext(patch("iphonedesk.recovery.RETRY_DELAYS", (0,)))
        self.enterContext(patch("iphonedesk.engine.WAIT_POLL_SECONDS", 0.001))
        attempts = []

        async def connect(request):
            attempts.append((request.transport, request.target, request.engine.view_only))
            await e.stream(object(), request.generation, "27")

        self.enterContext(patch.object(connection.ConnectionAttempt, "run", connect))
        for route in ("usb", "wifi"):
            for view_only in (True, False):
                for live in (True, False):
                    path = route, TARGET, view_only
                    with self.subTest(path=path, live=live):
                        e.change(True, route, TARGET, view_only=view_only)
                        gen = e.generation
                        first, dropped, recovered = (video_peer(e.loop) for _ in range(3))
                        if not live:
                            first.start.side_effect = CoreDeviceError(code=9022)
                        dropped.start.side_effect = ConnectionResetError()
                        dropped.owned = False

                        async def pump(peer, generation, version, first=first):
                            e._publish_frame(generation, version, Mock(), video_frame(), 0, clock_ms())
                            if peer is first:
                                raise recovery.MediaBusy()

                        e.pump = pump
                        with patch("iphonedesk.device.link.Mirror", side_effect=[first, dropped, recovered]):
                            await asyncio.wait_for(e._run_session(gen), 2)
                            self.assertTrue(e.current(gen + 1))
                            self.assertEqual(e.wait_path, path)
                            self.assertEqual(e.live_path, path if live else None)
                            self.assertEqual(e.retry, 1)
                            self.assertFalse(recovery.next_attempt(e, LinkLost()))
                            await asyncio.wait_for(e._run_session(gen + 1), 2)
                        self.assertEqual(attempts[-2:], [path, path])
                        self.assertEqual(recovered.view_only, view_only)
                        self.assertEqual(self.notices[-1], (gen + 1, WAIT_RESUMED))
                        self.assertEqual(e.live_path, path)
                        self.assertIsNone(e.wait_path)
                        self.assertFalse(e.enabled or e.reason)

    async def test_wait_rejects_changed_selection_competing_owner_and_cancellation(self):
        e = self.e
        e.live_path = ("wifi", TARGET, False)
        for path in (("usb", TARGET, False), ("wifi", OTHER, False), ("wifi", TARGET, True)):
            e.wait_path = path
            self.assertFalse(recovery.next_attempt(e, LinkLost()))
        e.wait_path = e.live_path
        for exc in (NotReady(), asyncio.CancelledError(), ValueError()):
            self.assertFalse(recovery.next_attempt(e, exc))
        for flag in ("closing", "minimized"):
            with patch.object(e, flag, True):
                self.assertFalse(recovery.next_attempt(e, LinkLost()))
        e.retry = 1
        with patch.object(connection.ConnectionAttempt, "run") as run:
            task = asyncio.create_task(e._run_session(self.gen))
            await self.until(lambda: e.wait_mode == "reconnecting")
            e.change(True, "usb", OTHER)
            await asyncio.wait_for(task, 1)
            run.assert_not_called()
        self.assertFalse(e.wait_path or e.retry)
        self.assertEqual(e.wait_mode, "off")
        self.assertFalse(recovery.next_attempt(e, LinkLost()))

    async def test_tunnel_backoff_cannot_extend_wait_deadline(self):
        e = self.e
        e.wait_path = ("wifi", TARGET, False)
        e._wait_deadline = e.loop.time() + 0.05
        e.retry = 1
        with patch.object(connection.ConnectionAttempt, "run") as run:
            await asyncio.wait_for(e._run_session(self.gen), 1)
            run.assert_not_called()
        self.assertEqual(self.modes[-1], (self.gen, "manual", ""))
        self.assertFalse(e.enabled or e.reason or e.wait_path)


class DeskStreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_failed_or_cancelled_negotiations_close_every_opened_handle(self):
        stream = DeskStream(NS(service=NS(address=("::1", 0))), app_screen())
        for stage in ("connect", "receiver", "busy", "cancel", "invalid"):
            with self.subTest(stage=stage):
                service = AsyncMock()
                transport = Mock(port=4567)
                receiver = Mock(return_value=(transport, "::1"))
                error = ConnectionError
                if stage == "connect":
                    service.connect.side_effect = error
                elif stage == "receiver":
                    receiver.side_effect = error
                elif stage == "busy":
                    error = CoreDeviceError
                    service.start_video_stream.side_effect = error(code=9022)
                elif stage == "cancel":
                    error = asyncio.CancelledError
                    service.start_video_stream.side_effect = error
                else:
                    error = KeyError
                    service.start_video_stream.return_value = {}
                with (
                    patch("iphonedesk.device.link.DisplayService", return_value=service),
                    patch("iphonedesk.device.link.open_media_receiver", receiver),
                    self.assertRaises(error),
                ):
                    await stream._ensure_fresh_stream()
                service.close.assert_awaited_once()
                self.assertEqual(transport.close.call_count, int(stage not in ("connect", "receiver")))
                self.assertIsNone(stream._active_sock)
                self.assertIsNone(stream._active_service)

    async def test_success_hands_udp_and_rtcp_to_active_stream_until_close(self):
        stream = DeskStream(NS(service=NS(address=("::1", 0))), app_screen())
        service = AsyncMock()
        transport = Mock(port=4567, recv=lambda size: asyncio.Event().wait())
        service.start_video_stream.return_value = {
            "connection": {
                "options": {"avcMediaStreamOptionClientSessionID": {"uuid": str(stream._shared_session_id)}},
                "streamConfig": {"SourcePort": 9999, "RemoteSSRC": 11, "LocalSSRC": 22},
            }
        }
        with (
            patch("iphonedesk.device.link.DisplayService", return_value=service),
            patch("iphonedesk.device.link.open_media_receiver", return_value=(transport, "::1")),
        ):
            try:
                await stream._ensure_fresh_stream()
                await stream._ensure_fresh_stream()
                service.start_video_stream.assert_awaited_once()
                self.assertEqual(stream._active_session_id, stream._shared_session_id)
                self.assertEqual(stream._rtcp_dest, ("::1", 9999))
                self.assertEqual((stream._local_ssrc, stream._remote_ssrc), (11, 22))
                await asyncio.sleep(0)
                self.assertFalse(stream._active_recv_task.done())
                self.assertIsNotNone(stream._active_rtcp_task)
                transport.close.assert_not_called()
                service.close.assert_not_awaited()
            finally:
                await stream._stop_active_stream()
        transport.close.assert_called_once()
        service.close.assert_awaited_once()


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
        self.assertFalse(e.frames or e.receiving(self.gen) or e.media.latest)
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

    async def test_media_busy_immediately_returns_control_to_the_engine(self):
        m = self.m
        busy = CoreDeviceError(code=9022)
        m.s._ensure_fresh_stream.side_effect = busy
        self.restore.check_owner = AsyncMock()
        self.e.pause_video(self.gen)
        with self.assertRaises(recovery.MediaBusy) as caught:
            await self.restore.restart()
        self.assertIs(caught.exception.__cause__, busy)
        self.assertEqual(caught.exception.code, Code.MEDIA_BUSY)
        self.restore.check_owner.assert_awaited_once()
        m.s._ensure_fresh_stream.assert_awaited_once_with(force=True)
        self.assertTrue(m.need_refresh)
        self.assertTrue(self.e.paused)
        self.assertFalse(self.e.can_control(self.gen))
        m.s._stream_ready.wait.assert_not_awaited()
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

    async def test_pause_revokes_media_without_background_capture(self):
        e = self.e
        with patch("iphonedesk.media.session.ScreenCaptureService") as capture:
            e.pause_video(self.gen)
            self.restore.check_owner = AsyncMock()
            self.m.s._ensure_fresh_stream.side_effect = CoreDeviceError(code=9022)
            with self.assertRaises(recovery.MediaBusy):
                await self.restore.restart()
            capture.assert_not_called()
        self.assertFalse(e.frames or e.media.latest or e.control.latest or e.control.enabled)
        self.assertFalse(e.can_control(self.gen))
        self.assertEqual(e.received, 0)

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
        m.s.reports = Mock()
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
