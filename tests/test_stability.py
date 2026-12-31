"""Offline checks for input queues, video streams and local profiles."""

import asyncio
import struct
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

import av

from iphonedesk import engine, video
from iphonedesk.device import link, wireless
from iphonedesk.device.link import NotReady
from iphonedesk.device.picture import Render
from iphonedesk.engine import Engine
from iphonedesk.recovery import VideoRecovery
from iphonedesk.ui.window import Window
from tests.fixtures import app_screen, desktop_app, stop_task, video_frame


def sender_report(source, timestamp, count):
    return struct.pack("!BBHIQIII", 0x80, 200, 6, source, timestamp, 48, count, 512)


class VideoBatchTests(unittest.TestCase):
    def test_decode_keeps_the_latest_keyframe_and_following_deltas(self):
        queue = asyncio.Queue()
        key = b"\0\0\0\0\2key"
        delta = b"\0\0\0\0\1delta"
        for packet in (None, b"", b"\0\0\0\0\1", delta, key, b"\0\0\0\0\3invalid", delta):
            queue.put_nowait(packet)
        self.assertEqual(video.decode_batch(queue, b"\0\0\0\0\0old"), [key, delta])
        self.assertTrue(queue.empty())
        self.assertEqual(video.decode_batch(queue, b"bad"), [])

    def test_decode_does_not_drain_an_unbounded_producer(self):
        queue = asyncio.Queue()
        delta = b"\0\0\0\0\1delta"
        for _ in range(link.VIDEO_QUEUE_SIZE):
            queue.put_nowait(delta)
        self.assertEqual(video.decode_batch(queue, delta), [delta] * link.VIDEO_QUEUE_SIZE)
        self.assertEqual(queue.qsize(), 1)


class StreamTests(unittest.IsolatedAsyncioTestCase):
    def prepare(self):
        e = Engine()
        e.enabled = True
        e.loop = asyncio.get_running_loop()
        e.pool = None
        q = asyncio.Queue()
        s = NS(
            _device_disconnected=asyncio.Event(),
            _device_silent=False,
            _active_recv_task=NS(done=lambda: False),
            _last_packet_t=e.loop.time(),
            _stream_started_t=e.loop.time(),
            _request_recovery_idr=Mock(),
            _subscribers={q: NS(needs_key=False, mark_needs_key=Mock())},
            _display_size=(402, 874),
            _display_rotation=0,
        )
        return e, NS(s=s, q=q)

    async def test_sleep_keeps_hid_attached_until_a_current_frame_after_wake(self):
        from selfcheck import SAMPLE

        e, m = self.prepare()
        e.running = True
        m.point = None
        m.cover = m.s.cover = app_screen()
        m.sleeping_display = AsyncMock(return_value=True)
        e.inputs = engine.InputQueue(e, m, e.generation)
        e.media = Mock()
        e.frame_time = e.loop.time()
        e.frame_revision = m.cover.revision
        m.cover.display({"backlightState": "off"})
        self.assertFalse(e.can_control(e.generation))
        m.cover.update({"lockScreenVisible": True})
        m.s._last_packet_t = m.s._stream_started_t = e.loop.time() - 30
        packet = b"\0\0\0\0\2" + SAMPLE

        async def packets():
            self.assertTrue(e.paused and e.can_wake())
            yield packet
            self.assertFalse(e.frames or e.received)
            m.cover.display({"backlightState": "activeOn"})
            self.assertFalse(e.can_wake() or e.can_control(e.generation))
            yield packet
            self.assertFalse(e.paused)
            self.assertTrue(e.can_control(e.generation))
            self.assertEqual(e.received, 1)
            self.assertEqual(e.frame_revision, m.cover.revision)
            m.cover.update({"lockScreenVisible": False})
            self.assertFalse(e.can_control(e.generation))
            e.change(False)
            yield b""

        m.q.get = packets().__anext__
        await asyncio.wait_for(e.pump(m, e.generation, "27"), 2)
        m.sleeping_display.assert_awaited_once()

    async def test_sleep_never_hides_a_disconnection_or_missing_receiver(self):
        e, m = self.prepare()
        m.cover = app_screen()
        playback = video.Playback(m, 0)
        args = {"running": True, "viewing": True, "view_only": False, "sleeping": True}
        m.s._active_recv_task = None
        with self.assertRaises(video.StreamInterrupted):
            playback.poll(90, 90, **args)
        m.s._device_disconnected.set()
        with self.assertRaises(link.LinkLost):
            playback.poll(91, 91, **args)
        m.sleeping_display = AsyncMock(side_effect=ConnectionResetError)
        with self.assertRaises(link.LinkLost):
            await VideoRecovery(e, m, e.generation).check_sleep()

    async def test_late_power_service_does_not_keep_an_old_phone_awake(self):
        e, _ = self.prepare()
        connection = AsyncMock()

        async def open_service(*args, **kwargs):
            e.change(False)
            return connection

        rsd = NS(start_lockdown_service=open_service)
        await asyncio.wait_for(e.awake(rsd, e.generation), 1)
        connection.close.assert_awaited_once()
        connection.send_recv_plist.assert_not_awaited()

    async def test_power_renewal_holds_previous_connection_through_one_retry(self):
        e, _ = self.prepare()
        first, failed, replacement = AsyncMock(), AsyncMock(), AsyncMock()
        failed.send_recv_plist.side_effect = ConnectionError()
        rsd = NS(start_lockdown_service=AsyncMock(side_effect=[first, failed, replacement]))

        async def renew(request):
            first.close.assert_not_awaited()
            failed.close.assert_awaited_once()
            self.assertEqual(request["AssertionTypeKey"], "PreventUserIdleSystemSleep")

        replacement.send_recv_plist.side_effect = renew
        with (
            patch.object(engine.asyncio, "sleep", side_effect=[None, None, asyncio.CancelledError]) as sleep,
            self.assertRaises(asyncio.CancelledError),
        ):
            await e.awake(rsd, e.generation)
        first.close.assert_awaited_once()
        replacement.close.assert_awaited_once()
        timeout = first.send_recv_plist.await_args.args[0]["AssertionTimeoutKey"]
        refresh, retry, next_refresh = (call.args[0] for call in sleep.await_args_list)
        self.assertLess(refresh + retry, timeout)
        self.assertEqual(refresh, next_refresh)

    async def test_cancel_during_power_renewal_releases_both_connections(self):
        e, _ = self.prepare()
        first, pending = AsyncMock(), AsyncMock()
        rsd = NS(start_lockdown_service=AsyncMock(side_effect=[first, pending]))
        started = asyncio.Event()

        async def wait_for_reply(request):
            started.set()
            await asyncio.Event().wait()

        pending.send_recv_plist.side_effect = wait_for_reply
        with patch.object(engine.asyncio, "sleep", new_callable=AsyncMock):
            task = asyncio.create_task(e.awake(rsd, e.generation))
            try:
                await asyncio.wait_for(started.wait(), 1)
                first.close.assert_not_awaited()
            finally:
                await stop_task(task)
        self.assertTrue(task.cancelled())
        first.close.assert_awaited_once()
        pending.close.assert_awaited_once()

    async def test_late_assertion_releases_connection_without_waiting(self):
        e, _ = self.prepare()
        connection = AsyncMock()
        connection.send_recv_plist.side_effect = lambda request: e.change(False)
        rsd = NS(start_lockdown_service=AsyncMock(return_value=connection))
        await asyncio.wait_for(e.awake(rsd, e.generation), 1)
        connection.close.assert_awaited_once()

    async def test_first_frame_decoded_after_switch_cannot_make_the_new_phone_live(self):
        e, m = self.prepare()
        m.q.put_nowait(b"\0\0\0\0\2k")
        statuses = []
        e.status.connect(lambda *args: statuses.append(args))

        async def switch(*args):
            e.change(True, "wifi", "next")
            return video_frame()

        e.loop = NS(time=e.loop.time, run_in_executor=switch)
        await e.pump(m, e.generation, "27")
        self.assertEqual(e.target, "next")
        self.assertFalse(e.frames or e.running or e.received or statuses)

    async def test_packet_after_stop_never_reaches_the_decoder(self):
        e, m = self.prepare()

        async def late():
            e.change(False)
            return b"\0\0\0\0\2k"

        m.q.get = late
        with patch.object(Render, "draw", return_value=video_frame()) as render:
            await e.pump(m, e.generation, "27")
        render.assert_not_called()
        self.assertFalse(e.frames or e.running or e.received)

    async def test_decode_failure_after_switch_does_not_request_recovery(self):
        e, m = self.prepare()
        m.q.put_nowait(b"\0\0\0\0\2k")

        async def fail(*args):
            e.change(True, "wifi", "next")
            raise ValueError("Old stream")

        e.loop = NS(time=e.loop.time, run_in_executor=fail)
        await e.pump(m, e.generation, "27")
        m.s._request_recovery_idr.assert_not_called()
        m.s._subscribers[m.q].mark_needs_key.assert_not_called()
        self.assertFalse(e.frames or e.running or e.received)

    async def test_fresh_frame_never_allows_input_after_a_transport_failure(self):
        from selfcheck import SAMPLE

        e, m = self.prepare()

        async def packets():
            yield b"\0\0\0\0\2" + SAMPLE
            gen = e.generation
            self.assertTrue(e.can_control(gen))
            m.s._device_silent = True
            self.assertFalse(e.can_control(gen))
            m.s._device_silent = False
            m.s._device_disconnected.set()
            self.assertFalse(e.can_control(gen))
            m.s._device_disconnected.clear()
            m.s._subscribers[m.q].needs_key = True
            self.assertFalse(e.can_control(gen))
            m.s._subscribers[m.q].needs_key = False
            m.s._active_recv_task.done = lambda: True
            self.assertFalse(e.can_control(gen))
            e.change(False)
            yield b""

        m.q.get = packets().__anext__
        await e.pump(m, e.generation, "27")

    async def test_quiet_screen_refreshes_before_first_input_expires(self):
        from selfcheck import SAMPLE

        e, m = self.prepare()
        now = 100.0
        packet = b"\0\0\0\0\2" + SAMPLE

        async def stream():
            nonlocal now
            yield packet
            now += 1.25
            yield b""  # Poll while the phone has no screen changes to encode.
            m.s._request_recovery_idr.assert_called_once_with(reason="desktop-wait")
            now += 0.25
            yield packet  # Fresh response to the request.
            now += 0.45
            self.assertTrue(e.can_control(e.generation))
            self.assertEqual(e.received, 2)
            e.change(False)
            yield b""

        m.q.get = stream().__anext__
        with patch("iphonedesk.engine.time", NS(monotonic=lambda: now)):
            await e.pump(m, e.generation, "27.2")

    async def test_keepalive_and_refresh_request_cannot_authorize_stale_input(self):
        for view_only in (False, True):
            with self.subTest(view_only=view_only):
                await self.check_keepalive(view_only)

    async def check_keepalive(self, view_only):
        e, m = self.prepare()
        e.running = True
        e.view_only = view_only
        now = e.frame_time = 100.0

        async def stream():
            nonlocal now
            for age in (1.25, 1.95, 2.15, 2.55):
                now = 100 + age
                m.s._last_packet_t = e.loop.time()
                yield b""
                if age == 1.25:
                    self.assertEqual(m.s._request_recovery_idr.call_count, int(not view_only))
                if age > engine.INPUT_TTL:
                    self.assertFalse(e.can_control(e.generation))
            self.assertEqual(m.s._request_recovery_idr.call_count, 1 if view_only else 2)
            e.change(False)
            yield b""

        m.q.get = stream().__anext__
        with patch("iphonedesk.engine.time", NS(monotonic=lambda: now)):
            await e.pump(m, e.generation, "27.2")

    async def test_idle_picture_keeps_stream_but_requires_matching_sender_reports_for_control(self):
        from selfcheck import SAMPLE

        e, m = self.prepare()
        now = 100.0
        m.s._rtp_packets_received = 40
        m.s._rtp_cur_frame_pkts = 0
        m.s.cover = app_screen()
        m.s.reports = link.VideoReports(None, 99)

        async def stream():
            nonlocal now
            yield b"\0\0\0\0\2" + SAMPLE
            for seconds in range(1, 61):
                now = 100.0 + seconds
                m.s._last_packet_t = e.loop.time()
                m.s.reports.observe(sender_report(99, seconds, 40), now)
                yield b""
                self.assertTrue(e.running and e.can_control(e.generation))
                self.assertEqual(e.received, 1)
            self.assertLessEqual(m.s._request_recovery_idr.call_count, 6)
            m.s._subscribers[m.q].needs_key = True
            self.assertFalse(e.can_control(e.generation))
            m.s._subscribers[m.q].needs_key = False
            m.s._display_rotation = 90
            self.assertFalse(e.can_control(e.generation))
            m.s._display_rotation = 0
            m.s._rtp_cur_frame_pkts = 1
            self.assertFalse(e.can_control(e.generation))
            m.s._rtp_cur_frame_pkts = 0
            m.s.reports.observe(sender_report(99, 61, 41), now)
            self.assertFalse(e.can_control(e.generation))
            m.s.reports.observe(sender_report(99, 62, 40), now)
            m.s.cover.display({"backlightState": "off"})
            self.assertFalse(e.can_control(e.generation))
            e.change(False)
            yield b""

        m.q.get = stream().__anext__
        with patch("iphonedesk.engine.time", NS(monotonic=lambda: now)):
            await e.pump(m, e.generation, "27.2")

    async def test_a_still_screen_that_changes_gets_time_for_its_next_picture(self):
        """The iPhone reports Notification Center before the first picture of it has arrived."""
        from selfcheck import SAMPLE

        e, m = self.prepare()
        now = 100.0
        cover = m.cover = m.s.cover = app_screen()
        m.s._rtp_packets_received = 40
        m.s.reports = link.VideoReports(None, 99)
        e.media = Mock()
        packet = b"\0\0\0\0\2" + SAMPLE

        async def packets():
            nonlocal now
            yield packet
            now += 5
            m.s.reports.observe(sender_report(99, 1, 40), now)
            yield b""
            self.assertTrue(e.can_control(e.generation))
            cover.update({"lockScreenVisible": True})
            now += engine.STILL_TTL - 0.1
            yield b""
            self.assertFalse(e.paused)
            self.assertFalse(e.can_control(e.generation))
            self.assertTrue(e.can_control(e.generation, dragging=True, pulling=True))
            now += 0.2
            yield b""
            self.assertTrue(e.paused)
            yield packet
            self.assertFalse(e.paused)
            self.assertTrue(e.can_control(e.generation))
            e.change(False)
            yield b""

        m.q.get = packets().__anext__
        with patch("iphonedesk.engine.time", NS(monotonic=lambda: now)):
            await asyncio.wait_for(e.pump(m, e.generation, "27.2"), 2)

    async def test_static_session_needs_no_user_activity_and_does_not_ignore_disconnect(self):
        from selfcheck import SAMPLE

        e, m = self.prepare()
        now = 100.0
        m.s._rtp_packets_received = 20

        async def stream():
            nonlocal now
            yield b"\0\0\0\0\2" + SAMPLE
            for age in (3, 8, 60, 600):
                now = 100.0 + age
                m.s._last_packet_t = e.loop.time()
                yield b""
                self.assertTrue(e.running)
                self.assertFalse(e.can_control(e.generation))
            m.s._last_packet_t = m.s._stream_started_t = e.loop.time() - 5
            yield b""

        m.q.get = stream().__anext__
        with (
            patch("iphonedesk.engine.time", NS(monotonic=lambda: now)),
            self.assertRaisesRegex(NotReady, "끊겼습니다"),
        ):
            await e.pump(m, e.generation, "27.2")

    async def test_media_loss_after_long_idle_gets_its_own_recovery_window(self):
        from selfcheck import SAMPLE

        e, m = self.prepare()
        now = 100.0
        m.s._rtp_packets_received = 20

        async def stream():
            nonlocal now
            yield b"\0\0\0\0\2" + SAMPLE
            now += 90
            yield b""
            m.s._rtp_packets_received += 1
            m.s._subscribers[m.q].needs_key = True
            now += 0.1
            yield b""
            self.assertTrue(e.running)
            now += 4
            yield b""

        m.q.get = stream().__anext__
        with (
            patch("iphonedesk.engine.time", NS(monotonic=lambda: now)),
            self.assertRaisesRegex(NotReady, "영상 수신"),
        ):
            await e.pump(m, e.generation, "27.2")

    async def test_sender_report_validation_and_pass_through(self):
        good = sender_report(11, 5, 40)
        transport = NS(recv=AsyncMock(side_effect=[b"datagram", good]))
        reports = link.VideoReports(transport, 11)
        self.assertEqual(await reports.recv(65535), b"datagram")
        self.assertIsNone(reports.count)
        self.assertEqual(await reports.recv(65535), good)
        self.assertEqual(reports.count, 40)
        for invalid in (
            good[:20],
            good,
            sender_report(11, 4, 40),
            sender_report(12, 6, 40),
            b"\x80\xc8\xff\xff" + good[4:],
            b"\x81" + good[1:],
            b"\x40" + good[1:],
            b"\x80\xc9" + good[2:],
        ):
            reports.observe(invalid, 105)
            self.assertIsNone(reports.count)
        reports.observe(sender_report(11, 6, 40), 106)
        self.assertEqual((reports.count, reports.seen), (40, 106))

    async def test_stream_of_garbage_requests_recovery_then_stops(self):
        e, m = self.prepare()
        e.running = True
        for _ in range(100):
            m.q.put_nowait(b"\0")
        clock = NS(monotonic=Mock(side_effect=[1.0, 3.1, 5.4, 8.1]))
        with patch("iphonedesk.engine.time", clock), self.assertRaisesRegex(NotReady, "새 화면"):
            await e.pump(m, e.generation, "27.2")
        self.assertEqual(e.received, 0)
        self.assertLessEqual(m.s._request_recovery_idr.call_count, 3)

    async def test_decoder_fault_then_valid_frame_does_not_replay_old_packets(self):
        e, m = self.prepare()
        pkt = b"\x00\x00\x00\x00\x02\x03"
        m.q.put_nowait(pkt)
        m.q.put_nowait(pkt)
        with patch.object(Render, "draw", side_effect=[ValueError("bad"), video_frame()]) as render:
            consumer = asyncio.create_task(e.pump(m, e.generation, "27.2"))
            try:
                async with asyncio.timeout(3):
                    while not m.s._request_recovery_idr.called:
                        await asyncio.sleep(0.005)
                    m.q.put_nowait(pkt)
                    while not e.running:
                        await asyncio.sleep(0.005)
                self.assertEqual(render.call_args_list[0].args[0], [pkt])
                self.assertEqual(e.received, 1)
                self.assertTrue(e.can_control(e.generation))
                self.assertEqual(len(e.frames), 1)
                e.change(False)
                self.assertFalse(e.frames)
            finally:
                await stop_task(consumer)

    async def test_bad_packet_burst_is_rate_limited(self):
        e, m = self.prepare()
        for _ in range(96 * 3):
            m.q.put_nowait(b"1234\x02bad")
        e.running = True
        with patch.object(Render, "draw", side_effect=ValueError) as render:
            consumer = asyncio.create_task(e.pump(m, e.generation, "27.2"))
            try:
                async with asyncio.timeout(2):
                    while render.call_count < 3:
                        await asyncio.sleep(0.005)
                self.assertEqual(m.s._request_recovery_idr.call_count, 1)
            finally:
                await stop_task(consumer)

    async def test_detect_disconnected_or_stopped_receiver(self):
        for event in ("lost", "eof", "silence", "timeout"):
            e, m = self.prepare()
            if event == "lost":
                m.s._device_disconnected.set()
            if event == "eof":
                m.s._active_recv_task.done = lambda: True
            if event == "silence":
                m.s._device_silent = True
            if event == "timeout":
                m.s._last_packet_t = m.s._stream_started_t = e.loop.time() - 5
            with self.subTest(event=event), self.assertRaises(NotReady):
                await asyncio.wait_for(e.pump(m, 0, "27.2"), 0.5)

    async def test_worker_stop_and_reconnect_never_overlaps_an_old_session(self):
        e = Engine()
        starts, ends = [], []
        running = set()
        ready = asyncio.Event()

        async def session(gen):
            self.assertFalse(running)
            starts.append((gen, e.transport, e.view_only))
            running.add(gen)
            ready.set()
            try:
                await asyncio.Event().wait()
            finally:
                await asyncio.sleep(0)
                running.remove(gen)
                ends.append(gen)

        e.session = session
        worker = asyncio.create_task(e.main())
        try:
            async with asyncio.timeout(8):
                await asyncio.sleep(0)
                for i in range(100):
                    ready.clear()
                    e.change(True, "wifi" if i % 2 else "usb", str(i), view_only=bool(i % 3))
                    await ready.wait()
                    e.change(False)
                e.closing = True
                e.change(False)
                await worker
            self.assertEqual(len(starts), 100)
            self.assertEqual([row[0] for row in starts], ends)
            self.assertEqual(
                [row[1:] for row in starts], [("wifi" if i % 2 else "usb", bool(i % 3)) for i in range(100)]
            )
            self.assertFalse(running)
        finally:
            await stop_task(worker)

    async def test_slow_bonjour_keeps_valid_usb_device_and_previous_matches(self):
        one, two = link.device_hash("one"), link.device_hash("two")
        closed = asyncio.Event()

        async def slow(*args, **kwargs):
            try:
                yield two, "192.0.2.22", 1234
                await asyncio.Event().wait()
            finally:
                closed.set()

        with (
            patch.object(wireless, "WIFI_SCAN_LIMIT", 0.03),
            patch.object(wireless, "usb_listing", return_value=({one: "USB"}, None)),
            patch.object(wireless, "registered_phones", return_value={two}),
            patch.object(wireless, "matching_records", return_value={two: "example"}),
            patch.object(wireless, "record_key", return_value=b"key"),
            patch.object(wireless, "allowed_phones", return_value=None),
            patch.object(wireless, "endpoints", slow),
        ):
            phones, _, _ = await asyncio.wait_for(wireless.discover(), 1)
        self.assertTrue(closed.is_set())
        self.assertEqual([(p.usb, p.ip) for p in phones], [(True, ""), (False, "192.0.2.22")])

    async def test_trusted_usb_precedes_slow_wifi_and_does_not_start_a_session(self):
        e = Engine()
        digest = link.device_hash("known")
        reported = asyncio.Event()
        finish = asyncio.Event()
        seen = []

        async def radio():
            await finish.wait()
            return {digest}, {digest: "192.0.2.4"}, {}

        def first(gen, phone):
            seen.append((gen, phone))
            reported.set()

        e.usb_ready.connect(first)
        e.discovered.connect(lambda gen, phones, _: seen.append((gen, phones[0])))
        with (
            patch.object(wireless, "usb_listing", return_value=({digest: "USB"}, None)),
            patch.object(wireless, "wifi_listing", radio),
            patch.object(wireless, "registered_phones", return_value={digest}),
            patch.object(wireless, "allowed_phones", return_value={digest}),
            patch("pymobiledevice3.remote.userspace_tunnel.UserspaceRsdTunnel") as tunnel,
        ):
            task = asyncio.create_task(e.scan(0))
            try:
                await asyncio.wait_for(reported.wait(), 1)
                self.assertFalse(task.done())
                self.assertEqual(seen, [(0, wireless.Phone(digest, "USB", True, True))])
            finally:
                finish.set()
                await asyncio.wait_for(task, 1)
            self.assertEqual(seen[-1], (0, wireless.Phone(digest, "USB", True, True, "192.0.2.4")))
            self.assertFalse(e.enabled)
            tunnel.assert_not_called()

    async def test_multi_device_or_unapproved_usb_never_gets_a_provisional_selection(self):
        a, b = link.device_hash("first"), link.device_hash("second")
        early = Mock()
        for pins, devices in (({a, b}, {a: "A"}), ({a}, {b: "B"}), ({a}, {a: "A", b: "B"})):
            with (
                patch.object(wireless, "usb_listing", return_value=(devices, None)),
                patch.object(wireless, "wifi_listing", return_value=(pins, {}, {})),
                patch.object(wireless, "registered_phones", return_value=pins),
                patch.object(wireless, "allowed_phones", return_value=pins),
            ):
                await wireless.discover(on_usb=early)
        early.assert_not_called()

    async def test_discovery_distinguishes_no_lan_from_a_missing_key_per_phone(self):
        a, b = link.device_hash("valid"), link.device_hash("missing")
        with (
            patch.object(wireless, "registered_phones", return_value={a, b}),
            patch.object(wireless, "matching_records", return_value={a: "valid"}),
            patch.object(wireless, "record_key", return_value=b"key"),
            patch.object(wireless, "usb_listing", return_value=({}, None)),
            patch.object(wireless, "allowed_phones", return_value={a, b}),
            patch.object(wireless, "lan_interfaces", return_value={}),
            patch.object(wireless, "browse_remotepairing") as browse,
        ):
            phones, _, _ = await wireless.discover()
            browse.assert_not_called()
        self.assertEqual(
            {p.digest: p.wifi_issue for p in phones},
            {a: wireless.LAN_REQUIRED, b: wireless.PAIRING_MISSING},
        )
        self.assertFalse(any(p.available for p in phones))

    async def test_abandoned_scan_cannot_replace_current_picker(self):
        e = Engine()
        seen = []
        e.discovered.connect(lambda *args: seen.append(args))

        e.usb_ready.connect(lambda *args: seen.append(args))

        async def stale(*, on_usb):
            e.change(True, "usb", "other")
            on_usb(wireless.Phone("old", usb=True, wifi=True))
            return [], "old", wireless.Scan()

        with patch.object(wireless, "discover", stale):
            await e.scan(e.generation)
        self.assertFalse(seen)

    async def test_stop_while_cleanup_already_running_finishes_cleanup_first(self):
        e = Engine()
        e.enabled = True
        e.view_only = True
        e.target = link.device_hash("sample")
        records = []
        e.share_pending.connect(lambda key, pending: records.append((key, pending)))
        started = asyncio.Event()
        allow = asyncio.Event()
        done = asyncio.Event()

        async def close():
            started.set()
            await allow.wait()
            done.set()
            return True

        m = NS(owned=True, close=close, cover=app_screen())
        m.start = AsyncMock(side_effect=lambda: m.on_open())
        e.pump = AsyncMock()
        e.awake = AsyncMock(side_effect=lambda *args: None)
        with patch("iphonedesk.device.link.Mirror", return_value=m):
            session_task = asyncio.create_task(e.stream(None, e.generation, "27.2"))
            await asyncio.wait_for(started.wait(), 1)
            session_task.cancel()
            await asyncio.sleep(0)
            self.assertFalse(session_task.done())
            allow.set()
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(session_task, 1)
        self.assertTrue(done.is_set())
        self.assertEqual(records, [(e.target, True), (e.target, False)])

    async def test_status_check_only_clears_warning_after_confirmed_end(self):
        e = Engine()
        e.target = link.device_hash("sample")
        cleared = []
        e.share_pending.connect(lambda key, pending: cleared.append((key, pending)))
        for active, count in ((True, 2), (True, 0), (False, 0)):
            with patch("iphonedesk.connection.probe", return_value={"sessions": count, "running": active}):
                e.change(True, "check_wifi", e.target)
                await e.session(e.generation)
            if active:
                self.assertFalse(cleared)
        self.assertEqual(cleared, [(e.target, False)])

    async def test_no_new_session_on_unconfirmed_close(self):
        e = Engine()
        e.enabled = True
        m = NS(start=AsyncMock(), close=AsyncMock(return_value=False), cover=app_screen())
        e.pump = AsyncMock()
        e.awake = AsyncMock()
        e.view_only = True
        with patch("iphonedesk.device.link.Mirror", return_value=m):
            await e.stream(None, 0, "27.2")
        self.assertIn("기기 허브", e.reason)
        self.assertIsNone(e.inputs)
        self.assertFalse(e.frames)
        self.assertFalse(e.running)

    def test_invalid_display_metadata_uses_decoded_size(self):
        import selfcheck

        for size in (None, (0, 0), ("bad", True), (100,)):
            render = Render()
            _, w, h, angle = render.draw([bytes([0, 0, 0, 0, 2]) + selfcheck.SAMPLE], size, None)
            self.assertEqual((w, h, angle), (128, 96, 0))

    def test_decode_real_synthetic_frame_geometry_and_gray_padding(self):
        render = Render()
        data = av.VideoFrame(432, 880, "yuv420p")
        y = data.planes[0]
        pixels = bytearray([128]) * y.buffer_size
        for row in range(704):
            pixels[row * y.line_size : row * y.line_size + 346] = bytes([60]) * 346
        y.update(pixels)
        for plane in data.planes[1:]:
            plane.update(bytes([128]) * plane.buffer_size)
        render.video.decode = Mock(return_value=data)
        frame, w, h, turn = render.draw([b"packet"], (432, 880), 0)
        self.assertLessEqual(abs(w - 346), 4)
        self.assertLessEqual(abs(h - 704), 4)
        self.assertEqual(frame.format.name, "bgra")
        self.assertEqual(turn, 0)


class ProfileTests(unittest.TestCase):
    def test_remove_only_selected_wifi_peer_and_keep_other_authorizations(self):
        from unittest.mock import MagicMock

        first, second = (link.device_hash(name) for name in ("first", "second"))
        path = MagicMock()
        path.is_file.return_value = True
        path.read_text.return_value = first + "\n" + second + "\n"
        pending = path.with_suffix.return_value
        with (
            patch.object(wireless, "WIFI_TARGET", path),
            patch.object(wireless, "allowed_phones", return_value={first, second}),
            patch.object(wireless.wifi_address, "save") as clear,
            patch.object(wireless, "record_key") as read,
        ):
            wireless.forget_wifi(first)
            clear.assert_called_once_with(first, "")
            path.read_text.return_value = pending.write_text.call_args.args[0]
            self.assertEqual(wireless.registered_phones(), {second})
            with self.assertRaises(NotReady):
                wireless.forget_wifi(first)
            wireless.forget_wifi(second)
            path.read_text.return_value = pending.write_text.call_args.args[0]
            self.assertFalse(wireless.registered())
            self.assertEqual(wireless.registered_phones(), set())
            with self.assertRaises(NotReady):
                link.read_hashes(path)
            link.remember(path, first, wifi=True)
            path.read_text.return_value = pending.write_text.call_args.args[0]
            self.assertEqual(wireless.registered_phones(), {first})
            read.assert_not_called()

    def test_malformed_or_unreadable_settings_never_mean_allow_all(self):
        with patch.object(link, "TARGET") as target:
            target.exists.return_value = True
            for invalid in (PermissionError(), UnicodeError()):
                target.read_text.side_effect = invalid
                with self.assertRaises(NotReady):
                    link.allowed_phones()
        with self.assertRaises(NotReady):
            link.write_hashes(Mock(), set())

    def test_failed_write_keeps_old_file(self):
        path = Mock()
        pending = path.with_suffix.return_value
        pending.write_text.side_effect = PermissionError()
        with self.assertRaises(NotReady):
            link.write_hashes(path, {link.device_hash("example")})
        pending.replace.assert_not_called()

    def test_startup_does_not_restore_malformed_geometry(self):
        with (
            patch("iphonedesk.ui.window.QSettings") as prefs,
            patch("iphonedesk.device.profile.registered", return_value=False),
        ):
            prefs.return_value.contains.return_value = True
            prefs.return_value.value.return_value = "not a geometry"
            app = desktop_app()
            w = Window(Engine())
            self.assertGreaterEqual(w.width(), 322)
            self.assertFalse(w.picker.view_check.isChecked())
            w.deleteLater()
            app.processEvents()

    def test_profile_separate_from_application(self):
        import os
        from pathlib import Path

        from support import ROOT, state_dir

        self.assertEqual(ROOT.name, "app")
        self.assertEqual(state_dir(ROOT, False), ROOT.parent)
        with patch.dict(os.environ, {"LOCALAPPDATA": str(ROOT.parent / "Example")}):
            self.assertEqual(state_dir(ROOT, True), ROOT.parent / "Example" / "iPhoneDesk")
        with patch.dict(os.environ, {"LOCALAPPDATA": str(Path("relative"))}), self.assertRaises(RuntimeError):
            state_dir(ROOT, True)

    def test_dependency_file_rejects_missing_hash_or_duplicate(self):
        from support import dependencies

        manifest = Mock()
        manifest.read_text.return_value = "pymobiledevice3==0.0.0"
        with self.assertRaisesRegex(ValueError, "hash"):
            dependencies(manifest)
        manifest.read_text.return_value = (
            "PySide6_Essentials==1 --hash=sha256:"
            + "0" * 64
            + "\n"
            + "pyside6-essentials==2 --hash=sha256:"
            + "1" * 64
            + "\n"
        )
        with self.assertRaisesRegex(ValueError, "duplicate"):
            dependencies(manifest)

    def test_known_hevc_packet_decodes_to_reference_color(self):
        import selfcheck

        self.assertEqual(selfcheck.check_video(), "HEVC 128x96")


if __name__ == "__main__":
    unittest.main(verbosity=2)
