"""Offline checks for input queues, video streams and local profiles."""

import asyncio
import struct
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

import av
from PySide6.QtWidgets import QApplication

from iphonedesk import engine
from iphonedesk.device import link, wireless
from iphonedesk.device.link import NotReady
from iphonedesk.device.picture import Render
from iphonedesk.engine import Engine
from iphonedesk.ui.window import Window
from tests.fixtures import app_screen, stop_task, video_frame


def sender_report(source, timestamp, count):
    return struct.pack("!BBHIQIII", 0x80, 200, 6, source, timestamp, 48, count, 512)


class QueueTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.e = Engine()
        self.e.available = asyncio.Event()
        self.e.running = True
        self.m = NS(
            point=None,
            prepare_input=AsyncMock(),
            touch=AsyncMock(),
            key=AsyncMock(),
            reset_input=AsyncMock(),
            transfer=AsyncMock(),
        )

    def enqueue(self, kind, *args, age=0):
        self.e.enqueue(self.e.generation, kind, args, time.monotonic() - age)

    async def drain(self):
        worker = asyncio.create_task(self.e.inputs(self.m))
        try:
            async with asyncio.timeout(1):
                while self.e.available.is_set() and not worker.done():
                    await asyncio.sleep(0.001)
            if worker.done():
                await worker
        finally:
            await stop_task(worker)

    async def test_no_late_action_after_reconnect_during_hid_attach(self):
        self.m.prepare_input.side_effect = lambda kind: self.e.change(False)
        self.enqueue("down", (100, 100))
        self.enqueue("key", 81)
        await self.drain()
        self.m.touch.assert_not_awaited()
        self.m.key.assert_not_awaited()

    async def test_action_expires_if_video_freezes_during_hid_attach(self):
        self.m.prepare_input.side_effect = lambda kind: setattr(self.e, "frame_time", time.monotonic() - 3)
        self.enqueue("key", 81)
        await self.drain()
        self.m.key.assert_not_awaited()

    async def test_stale_video_blocks_all_but_releases_last_actual_contact(self):
        self.e.frame_time = time.monotonic() - 3
        self.m.point = (30, 30)
        self.enqueue("move", (40, 40))
        self.enqueue("up", (50, 50))
        self.enqueue("typing", "example")
        self.enqueue("key", 80)
        await self.drain()
        self.m.touch.assert_awaited_once_with((30, 30), False)
        self.m.prepare_input.assert_not_awaited()
        self.m.key.assert_not_awaited()
        self.m.transfer.assert_not_awaited()

    async def test_expired_command_is_never_replayed(self):
        self.enqueue("key", 80, age=3)
        self.enqueue("key", 81)
        await self.drain()
        self.m.key.assert_awaited_once_with(81)

    async def test_bounded_backlog_and_reset_after_overflow(self):
        self.enqueue("typing", "draft")
        for i in range(engine.MAX_PENDING * 4):
            self.enqueue("up", (i, i))
            self.assertLessEqual(len(self.e.pending), engine.MAX_PENDING)
        await self.drain()
        self.m.reset_input.assert_awaited_once()
        self.m.transfer.assert_not_awaited()

    async def test_failure_drops_queued_commands(self):
        self.m.key.side_effect = OSError()
        self.enqueue("key", 42)
        self.enqueue("key", 40)
        self.enqueue("typing", "draft")
        await self.drain()
        self.m.reset_input.assert_awaited_once()
        self.m.key.assert_awaited_once_with(42)
        self.m.transfer.assert_not_awaited()

    async def test_minimize_releases_touch_and_discards_old_commands(self):
        self.e.loop = asyncio.get_running_loop()
        self.m.point = (5, 8)
        self.enqueue("move", (20, 40))
        self.enqueue("typing", "pending")
        self.e.set_minimized(True)
        await asyncio.sleep(0)
        self.e.send("key", 80)
        self.enqueue("key", 81)
        self.e.set_minimized(False)
        self.enqueue("key", 82)
        await self.drain()
        self.assertEqual(self.e.generation, 0)
        self.m.touch.assert_awaited_once_with((5, 8), False)
        self.m.transfer.assert_not_awaited()
        self.m.key.assert_awaited_once_with(82)

    async def test_fast_restore_cancels_inflight_command_without_stopping_video(self):
        self.e.loop = asyncio.get_running_loop()

        async def interrupted(_):
            self.e.set_minimized(True)
            self.e.set_minimized(False)
            await asyncio.sleep(0)
            self.assertFalse(self.m.input_valid())

        self.m.prepare_input.side_effect = interrupted
        self.enqueue("key", 81)
        await self.drain()
        self.assertTrue(self.e.running)
        self.m.key.assert_not_awaited()

    async def test_preview_has_no_command_queue(self):
        self.e.view_only = True
        for kind in ("down", "key", "up", "copy", "paste", "typing", "reset", "keyboard", "home"):
            self.e.send(kind)
            self.enqueue(kind)
        self.assertFalse(self.e.pending)
        await asyncio.wait_for(self.e.inputs(self.m), 0.25)
        self.m.prepare_input.assert_not_awaited()

    async def test_reject_unknown_ios_or_older_version(self):
        for value in ("26.9", "", None, "beta"):
            with self.assertRaises(NotReady):
                link.supported_version(value)
        self.assertEqual(link.supported_version("27.0"), "27.0")


class VideoBatchTests(unittest.TestCase):
    def test_decode_keeps_the_latest_keyframe_and_following_deltas(self):
        queue = asyncio.Queue()
        key = b"\0\0\0\0\2key"
        delta = b"\0\0\0\0\1delta"
        for packet in (None, b"", b"\0\0\0\0\1", delta, key, b"\0\0\0\0\3invalid", delta):
            queue.put_nowait(packet)
        self.assertEqual(engine.decode_batch(queue, b"\0\0\0\0\0old"), [key, delta])
        self.assertTrue(queue.empty())
        self.assertEqual(engine.decode_batch(queue, b"bad"), [])

    def test_decode_does_not_drain_an_unbounded_producer(self):
        queue = asyncio.Queue()
        delta = b"\0\0\0\0\1delta"
        for _ in range(link.VIDEO_QUEUE_SIZE):
            queue.put_nowait(delta)
        self.assertEqual(engine.decode_batch(queue, delta), [delta] * link.VIDEO_QUEUE_SIZE)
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
            patch.object(wireless, "usb_listing", return_value=({one: "USB"}, False)),
            patch.object(wireless, "registered_phones", return_value={two}),
            patch.object(wireless, "matching_records", return_value={two: "example"}),
            patch.object(wireless, "record_key", return_value=b"key"),
            patch.object(wireless, "allowed_phones", return_value=None),
            patch.object(wireless, "endpoints", slow),
        ):
            phones, _ = await asyncio.wait_for(wireless.discover(), 1)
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
            patch.object(wireless, "usb_listing", return_value=({digest: "USB"}, False)),
            patch.object(wireless, "wifi_listing", radio),
            patch.object(wireless, "registered_phones", return_value={digest}),
            patch.object(wireless, "allowed_phones", return_value={digest}),
            patch.object(wireless, "UserspaceRsdTunnel") as tunnel,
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
                patch.object(wireless, "usb_listing", return_value=(devices, False)),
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
            patch.object(wireless, "usb_listing", return_value=({}, False)),
            patch.object(wireless, "allowed_phones", return_value={a, b}),
            patch.object(wireless, "lan_interfaces", return_value={}),
            patch.object(wireless, "browse_remotepairing") as browse,
        ):
            phones, _ = await wireless.discover()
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
            return [], "old"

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

        m = NS(owned=True, close=close)
        m.start = AsyncMock(side_effect=lambda: m.on_open())
        e.pump = AsyncMock()
        e.awake = asyncio.Event().wait
        with patch("iphonedesk.engine.Mirror", return_value=m):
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
        m = NS(start=AsyncMock(), close=AsyncMock(return_value=False))
        e.pump = AsyncMock()
        e.awake = AsyncMock()
        e.inputs = AsyncMock()
        e.view_only = True
        with patch("iphonedesk.engine.Mirror", return_value=m):
            await e.stream(None, 0, "27.2")
        self.assertIn("기기 허브", e.reason)
        e.inputs.assert_not_awaited()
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
            patch("iphonedesk.device.wireless.registered", return_value=False),
        ):
            prefs.return_value.contains.return_value = True
            prefs.return_value.value.return_value = "not a geometry"
            app = QApplication.instance() or QApplication([])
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
