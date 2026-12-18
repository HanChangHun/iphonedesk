"""No phone or network. Exercise the same stream, UI and clipboard paths used on Windows."""

import asyncio
import struct
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import av
from pymobiledevice3.remote.core_device.pasteboard_service import text_item
from PySide6.QtCore import QPoint
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest

import desk
import engine
import link
import wireless
from desk import CTRL, LEFT, MIDDLE, RIGHT, SHIFT, K, QApplication, Qt, Window
from engine import Engine
from link import Mirror, NotReady
from test_desk import app_screen, fixture


def sender_report(source, timestamp, count):
    return struct.pack("!BBHIQIII", 0x80, 200, 6, source, timestamp, 48, count, 512)


def session(identifier):
    return {"connection": {"options": {"avcMediaStreamOptionClientSessionID": {"uuid": str(identifier)}}}}


def clipboard(text, change):
    return {"pasteboard": {"items": [text_item(text)], "metadata": {"nonce": 1, "changeCount": change}}}


def channel():
    context = AsyncMock()
    return context, context.__aenter__.return_value


async def stop(task):
    task.cancel()
    await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 2)


class OwnershipTests(unittest.IsolatedAsyncioTestCase):
    async def test_unknown_or_other_sessions_are_never_stopped(self):
        ours, theirs = uuid4(), uuid4()
        for rows, answer in (
            ([], True),
            (None, False),
            ([{}], False),
            ([session("unrecognized")], False),
            ([session(theirs)], True),
            ([session(ours), session(theirs)], False),
            ([session(ours), session(ours)], False),
            ([session(ours), {}], False),
        ):
            ctx, ds = channel()
            ds.get_media_stream_server_status.return_value = {"sessions": rows}
            with self.subTest(rows=rows), patch("link.DisplayService", return_value=ctx):
                self.assertIs(await link.release_owned_stream(None, ours), answer)
                ds.stop_media_stream.assert_not_awaited()
        self.assertFalse(await link.release_owned_stream(None, None))

    async def test_stop_only_our_sole_session_once_and_verify(self):
        ours = uuid4()
        for rows, answer in (
            ([[], []], True),
            ([[session(ours)], [session(uuid4())]], True),
            ([[session(ours)]] * 3, False),
        ):
            ctx, ds = channel()
            ds.get_media_stream_server_status.side_effect = [
                {"sessions": [session(ours)]},
                *({"sessions": group} for group in rows),
            ]
            with patch("link.DisplayService", return_value=ctx):
                self.assertIs(await link.release_owned_stream(None, ours), answer)
            ds.stop_media_stream.assert_awaited_once_with(stop_all=True)
            self.assertGreaterEqual(ds.get_media_stream_server_status.await_count, 2)

    async def test_lost_stop_reply_only_rechecks_status(self):
        ours = uuid4()
        for rows, ok in (([], True), ([session(ours)], False)):
            ctx, ds = channel()
            retry, other = channel()
            ds.get_media_stream_server_status.return_value = {"sessions": [session(ours)]}
            other.get_media_stream_server_status.return_value = {"sessions": rows}
            ds.stop_media_stream.side_effect = ConnectionResetError()
            with patch("link.DisplayService", side_effect=[ctx, retry]):
                self.assertIs(await link.release_owned_stream(None, ours), ok)
            ds.stop_media_stream.assert_awaited_once()
            other.stop_media_stream.assert_not_awaited()

    async def test_cancelled_contact_is_released_without_creating_new_hid(self):
        m = object.__new__(Mirror)
        active = asyncio.Event()

        async def touch(state, *args, **kwargs):
            if state == link.TOUCHSCREEN_STATE_CONTACT:
                active.set()
                await asyncio.Event().wait()

        send = AsyncMock(side_effect=touch)
        m.s = NS(_uhs=NS(send_touchscreen=send), _touch_service_id=3, _ensure_hid=AsyncMock())
        task = asyncio.create_task(m.touch((60, 90)))
        await asyncio.wait_for(active.wait(), 1)
        await stop(task)
        self.assertEqual(m.point, (60, 90))
        m.closed = True
        await m.touch(m.point, False)
        self.assertIsNone(m.point)
        self.assertEqual(send.await_count, 2)
        self.assertEqual(send.await_args.args, (link.TOUCHSCREEN_STATE_RELEASE, 60, 90))
        m.s._uhs = None
        await m.touch((1, 2), False)
        m.s._ensure_hid.assert_awaited_once()

    def mirror(self):
        s = NS(
            _rsd=None,
            _subscribers={},
            _hid_worker_task=None,
            _shared_session_id=uuid4(),
            _stream_ready=asyncio.Event(),
            _resolve_display=AsyncMock(),
            _ensure_fresh_stream=AsyncMock(),
            _ensure_hid=AsyncMock(),
            _rctl_feedback_loop=asyncio.Event().wait,
            _decoder_refresh_loop=asyncio.Event().wait,
            _display_monitor_loop=asyncio.Event().wait,
            _stop_hid=AsyncMock(),
            _stop_active_stream=AsyncMock(),
        )
        with patch("link.DeskStream", return_value=s):
            m = Mirror(None)
        m.watch_lock = asyncio.Event().wait
        m.attach_input = AsyncMock()
        return m

    async def test_preview_creates_no_input_and_close_is_idempotent(self):
        m = self.mirror()
        m.s._stream_ready.set()
        m.view_only = True
        ctx, ds = channel()
        ds.get_media_stream_server_status.return_value = {"sessions": []}
        with (
            patch("link.DisplayService", return_value=ctx),
            patch("link.release_owned_stream", return_value=True) as release,
        ):
            await m.start()
            self.assertTrue(m.owned)
            m.attach_input.assert_not_awaited()
            m.s._ensure_hid.assert_not_awaited()
            with self.assertRaises(NotReady):
                await m.transfer("preview")
            self.assertTrue(await m.close())
            self.assertTrue(await m.close())
            release.assert_awaited_once_with(None, m.s._shared_session_id)
            m.s._stop_active_stream.assert_awaited_once()
            self.assertFalse(m.s._subscribers)
            self.assertTrue(all(t.done() for t in m.jobs))

    async def test_cancelled_handshake_still_closes_our_session(self):
        m = self.mirror()
        ctx, ds = channel()
        ds.get_media_stream_server_status.return_value = {"sessions": []}
        started = asyncio.Event()
        replied = asyncio.Event()

        async def negotiate():
            started.set()
            await replied.wait()

        m.s._ensure_fresh_stream.side_effect = negotiate
        with (
            patch("link.DisplayService", return_value=ctx),
            patch("link.release_owned_stream", side_effect=OSError) as release,
        ):
            action = asyncio.create_task(m.start())
            await asyncio.wait_for(started.wait(), 1)
            action.cancel()
            replied.set()
            with self.assertRaises(asyncio.CancelledError):
                await action
            self.assertFalse(await m.close())
            release.assert_awaited_once()
            m.s._stop_active_stream.assert_awaited_once()
            m.attach_input.assert_not_awaited()

    async def test_start_rejects_ambiguous_status_without_taking_ownership(self):
        for result in ({}, {"sessions": None}, {"sessions": [{}]}):
            m = self.mirror()
            ctx, ds = channel()
            ds.get_media_stream_server_status.return_value = result
            with (
                patch("link.DisplayService", return_value=ctx),
                patch("link.release_owned_stream") as release,
            ):
                with self.assertRaises(NotReady):
                    await m.start()
                await m.close()
                release.assert_not_awaited()
                m.s._ensure_fresh_stream.assert_not_awaited()

    async def test_lock_observer_failure_revokes_access(self):
        m = object.__new__(Mirror)
        m.s = NS(_rsd=None)
        m.cover = app_screen()
        ctx, service = channel()
        entered = asyncio.Event()

        async def events():
            entered.set()
            yield {"lockScreenVisible": False}
            raise RuntimeError("malformed event")

        service.standby_state_updates = events
        with patch("link.DeviceInfoService", return_value=ctx):
            watch = asyncio.create_task(m.watch_lock())
            try:
                await asyncio.wait_for(entered.wait(), 1)
                self.assertIsNone(m.cover.visible)
                with self.assertRaises(NotReady):
                    m.cover.allow_text()
            finally:
                await stop(watch)


class ClipboardTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.m = object.__new__(Mirror)
        self.m.cover = app_screen()
        self.send = AsyncMock()
        self.m.s = NS(
            _ensure_keyboard=AsyncMock(), _kb_service_id=8, _rsd=None, _uhs=NS(send_keyboard=self.send)
        )
        self.ctx, self.pb = channel()
        self.prev, self.ours = clipboard("before", 4), clipboard("한글 test", 5)
        self.pb.set_text.return_value = self.ours
        self.enterContext(patch("link.PasteboardService", return_value=self.ctx))

    async def test_duplicate_content_with_new_version_cannot_be_pasted_or_restored(self):
        for replacement in (clipboard("third party", 6), clipboard("한글 test", 6)):
            self.send.reset_mock()
            self.pb.get.side_effect = [self.prev, self.prev, self.ours, replacement, replacement]
            with self.assertRaises(NotReady):
                await self.m.transfer("한글 test", restore=True, typing=True)
            self.assertEqual([c.args[1] for c in self.send.await_args_list], [(227,), ()])
            self.pb.set.assert_not_awaited()

    async def test_identical_new_copy_after_success_is_not_overwritten(self):
        self.pb.get.side_effect = [self.prev, self.prev, self.ours, self.ours, clipboard("한글 test", 6)]
        await self.m.transfer("한글 test", restore=True, typing=True)
        self.assertIn((227, 25), [c.args[1] for c in self.send.await_args_list])
        self.pb.set.assert_not_awaited()

    async def test_cancel_after_command_key_restores_original_and_releases_keyboard(self):
        keydown = asyncio.Event()
        self.send.side_effect = lambda *args: keydown.set()
        self.pb.get.side_effect = [self.prev, self.prev, self.ours, self.ours]
        task = asyncio.create_task(self.m.transfer("한글 test", restore=True, typing=True))
        await asyncio.wait_for(keydown.wait(), 1)
        await stop(task)
        self.assertEqual([c.args[1] for c in self.send.await_args_list], [(227,), ()])
        self.pb.set.assert_awaited_once_with([text_item("before")])

    async def test_no_write_after_source_changed_or_if_missing_metadata(self):
        for first, second in ((self.prev, clipboard("new", 5)), ({}, {})):
            self.pb.get.side_effect = [first, second]
            with self.assertRaises(NotReady):
                await self.m.transfer("한글 test", restore=True)
        self.pb.set_text.assert_not_awaited()
        self.send.assert_not_awaited()

    async def test_no_commit_when_dismissed_during_verification(self):
        active = True
        self.m.input_valid = lambda: active
        calls = 0

        async def read(**kwargs):
            nonlocal active, calls
            calls += 1
            if calls == 2:
                active = False
            return self.ours

        self.pb.get.side_effect = read
        with self.assertRaises(NotReady):
            await self.m.transfer("한글 test")
        self.assertEqual([c.args[1] for c in self.send.await_args_list], [(227,), ()])

    async def test_lock_while_opening_keyboard_revokes_action(self):
        self.m.input_revision = self.m.cover.revision
        self.m.s._ensure_keyboard.side_effect = lambda: self.m.cover.display({"backlightState": "off"})
        with self.assertRaises(NotReady):
            await self.m.transfer("한글 test")
        self.pb.set_text.assert_not_awaited()
        self.send.assert_not_awaited()

    async def test_invalid_payloads_never_open_device_clipboard(self):
        for payload in (b"", "", "가" * 180000, b"\0" * (8 * 1024 * 1024 + 1)):
            with self.assertRaises(NotReady):
                await self.m.transfer(payload)
        self.ctx.__aenter__.assert_not_awaited()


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
            await stop(worker)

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
        with patch("engine.time", NS(monotonic=lambda: now)):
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
        with patch("engine.time", NS(monotonic=lambda: now)):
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
        with patch("engine.time", NS(monotonic=lambda: now)):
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
        with patch("engine.time", NS(monotonic=lambda: now)), self.assertRaisesRegex(NotReady, "끊겼습니다"):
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
        with patch("engine.time", NS(monotonic=lambda: now)), self.assertRaisesRegex(NotReady, "영상 수신"):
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
        with patch("engine.time", clock), self.assertRaisesRegex(NotReady, "새 화면"):
            await e.pump(m, e.generation, "27.2")
        self.assertEqual(e.received, 0)
        self.assertLessEqual(m.s._request_recovery_idr.call_count, 3)

    async def test_decoder_fault_then_valid_frame_does_not_replay_old_packets(self):
        e, m = self.prepare()
        pkt = b"\x00\x00\x00\x00\x02\x03"
        m.q.put_nowait(pkt)
        m.q.put_nowait(pkt)
        with patch.object(engine.Render, "draw", side_effect=[ValueError("bad"), fixture()]) as render:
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
                await stop(consumer)

    async def test_bad_packet_burst_is_rate_limited(self):
        e, m = self.prepare()
        for _ in range(96 * 3):
            m.q.put_nowait(b"1234\x02bad")
        e.running = True
        with patch.object(engine.Render, "draw", side_effect=ValueError) as render:
            consumer = asyncio.create_task(e.pump(m, e.generation, "27.2"))
            try:
                async with asyncio.timeout(2):
                    while render.call_count < 3:
                        await asyncio.sleep(0.005)
                self.assertEqual(m.s._request_recovery_idr.call_count, 1)
            finally:
                await stop(consumer)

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
            await stop(worker)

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
        with patch("engine.Mirror", return_value=m):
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
            with patch("engine.probe", return_value={"sessions": count, "running": active}):
                await e.inspect(e.generation, True)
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
        with patch("engine.Mirror", return_value=m):
            await e.stream(None, 0, "27.2")
        self.assertIn("기기 허브", e.reason)
        e.inputs.assert_not_awaited()
        self.assertFalse(e.frames)
        self.assertFalse(e.running)

    def test_invalid_display_metadata_uses_decoded_size(self):
        import selfcheck

        for size in (None, (0, 0), ("bad", True), (100,)):
            render = engine.Render()
            _, w, h, angle = render.draw([bytes([0, 0, 0, 0, 2]) + selfcheck.SAMPLE], size, None)
            self.assertEqual((w, h, angle), (128, 96, 0))

    def test_decode_real_synthetic_frame_geometry_and_gray_padding(self):
        render = engine.Render()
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
        with patch("desk.QSettings") as prefs, patch("wireless.registered", return_value=False):
            prefs.return_value.contains.return_value = True
            prefs.return_value.value.return_value = "not a geometry"
            app = QApplication.instance() or QApplication([])
            w = Window(Engine())
            self.assertGreaterEqual(w.width(), 322)
            self.assertFalse(w.view_check.isChecked())
            w.deleteLater()
            app.processEvents()

    def test_profile_separate_from_application(self):
        import os
        from pathlib import Path

        from support import ROOT, state_dir

        self.assertEqual(state_dir(ROOT, False), ROOT)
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


class PreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")

    def setUp(self):
        self.e = Engine()
        self.e.send = Mock()
        self.enterContext(patch("wireless.registered", return_value=False))
        self.enterContext(patch("language.windows_language", return_value="ko"))
        self.settings = self.enterContext(patch("desk.QSettings")).return_value
        self.settings.value.return_value = False
        self.settings.contains.return_value = False
        self.w = Window(self.e)
        self.w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.w.resize(364, 700)
        self.w.show()
        self.app.processEvents()
        self.phone = wireless.Phone(link.device_hash("sample"), "Example", True, True, "192.0.2.4")
        self.w.show_phones(0, [self.phone], "")

    def tearDown(self):
        self.w.hide()
        self.w.deleteLater()
        self.app.processEvents()

    def live(self):
        self.w.view_check.setChecked(True)
        QTest.mouseClick(self.w.wifi_btn, LEFT)
        self.assertTrue(self.e.view_only)
        self.e.running = True
        self.w.status("live", "Wi-Fi")
        self.w.view.frame(fixture())
        self.app.processEvents()
        self.w.view.grab()

    def test_checkbox_fits_smallest_window_and_both_transports(self):
        self.w.resize(322, 442)
        self.app.processEvents()
        self.assertTrue(self.w.view_check.isVisible())
        self.assertTrue(self.w.view_check.geometry().right() < self.w.check_btn.geometry().left())
        self.w.view_check.setChecked(True)
        self.settings.setValue.assert_any_call("viewOnly", True)
        QTest.mouseClick(self.w.connect_btn, LEFT)
        self.assertTrue(self.e.view_only)
        self.assertEqual(self.e.transport, "usb")
        self.assertEqual(self.e.target, self.phone.digest)
        self.assertTrue(self.w.view_check.isHidden())

    def test_unconfirmed_warning_persists_for_the_correct_device_only(self):
        phone = self.phone
        other = wireless.Phone(link.device_hash("other"), "Another", True)
        self.w.mark_sharing(phone.digest, True)
        self.settings.setValue.assert_called_with("pending/" + phone.digest, True)
        self.w.show_phones(0, [phone, other], "")
        self.assertIn("화면 공유 상태 확인", self.w.description.text())
        self.w.phones.setCurrentRow(1)
        self.assertFalse(self.w.pending_notice())
        self.w.mark_sharing(other.digest, False)
        self.w.phones.setCurrentRow(0)
        self.assertTrue(self.w.pending_notice())
        self.w.mark_sharing(phone.digest, False)
        self.assertFalse(self.w.pending_notice())
        self.settings.remove.assert_called_with("pending/" + phone.digest)
        self.assertFalse(self.e.enabled)

    def test_reloaded_warning_does_not_autoconnect(self):
        self.settings.allKeys.return_value = ["pending/" + self.phone.digest]
        w = Window(self.e)
        try:
            w.show_phones(0, [self.phone], "")
            self.assertIn("이전 공유", w.pending_notice())
            self.assertFalse(self.e.enabled)
            self.e.send.assert_not_called()
        finally:
            w.deleteLater()

    def offline(self, issue=""):
        phone = wireless.Phone(self.phone.digest, "Example", wifi=True, wifi_issue=issue)
        self.w.show_phones(0, [phone], issue or wireless.OFFLINE)
        self.app.processEvents()
        return phone

    def test_offline_hint_and_unverified_close_stay_separate_in_both_languages(self):
        self.w.resize(322, 442)
        self.w.mark_sharing(self.phone.digest, True)
        self.w.notice = engine.STOP_UNCONFIRMED
        self.offline()
        self.assertTrue(self.w.retry_btn.isVisible() and self.w.retry_btn.isEnabled())
        self.assertTrue(self.w.connect_btn.isHidden() and self.w.wifi_btn.isHidden())
        self.assertFalse(self.w.check_btn.isVisible())
        for lang, help_text, warning, detail in (
            ("ko", "같은 네트워크", "기기 허브", "저장된 기기"),
            ("en", "same network", "Device Hub", "Saved"),
        ):
            self.w.set_language(lang)
            self.app.processEvents()
            self.assertIn(help_text, self.w.description.text())
            self.assertIn(warning, self.w.sharing_note.text())
            self.assertTrue(self.w.sharing_note.isVisible())
            self.assertIn(detail, self.w.phones.item(0).text())
            self.assertNotIn(self.phone.ip, self.w.phones.item(0).text())
            for label in (self.w.description, self.w.sharing_note):
                self.assertGreaterEqual(label.height(), label.heightForWidth(label.width()))
                self.assertLess(label.mapTo(self.w, label.rect().bottomRight()).y(), 442)
        self.assertIn(self.phone.digest, self.w.unfinished)
        self.assertFalse(self.e.enabled)

    def test_retry_is_bounded_and_a_button_press_restarts_discovery_only(self):
        phone = self.offline()
        with patch.object(self.e, "request_scan", return_value=True) as scan:
            for delay in desk.REDISCOVERY_MS:
                self.assertTrue(self.w.retry_timer.isActive())
                self.assertEqual(self.w.retry_timer.interval(), delay)
                self.w.retry_discovery()
                self.assertFalse(self.w.retry_timer.isActive())
                self.assertTrue(self.w.scanning)
                self.assertEqual(self.w.selected_phone(), phone)
                self.assertFalse(self.w.retry_btn.isEnabled())
                self.w.toggle("wifi")
                self.offline()
            self.assertFalse(self.w.retry_timer.isActive())
            self.w.retry_discovery()
            self.assertEqual(scan.call_count, len(desk.REDISCOVERY_MS))
            QTest.mouseClick(self.w.retry_btn, LEFT)
            self.assertEqual(scan.call_count, len(desk.REDISCOVERY_MS) + 1)
            self.offline()
            self.assertEqual(self.w.retry_timer.interval(), desk.REDISCOVERY_MS[0])
        self.assertFalse(self.e.enabled)
        self.e.send.assert_not_called()

    def test_wifi_reappearing_during_retry_requires_a_new_click_and_keeps_the_warning(self):
        self.w.mark_sharing(self.phone.digest, True)
        self.offline()
        fresh = wireless.Phone(self.phone.digest, "Example", wifi=True, ip="192.0.2.31")
        QTest.mousePress(self.w.retry_btn, LEFT)
        with patch.object(self.e, "request_scan", return_value=True):
            self.w.retry_discovery()
            self.w.show_phones(0, [fresh], "")
            self.app.processEvents()
            QTest.mouseRelease(self.w.retry_btn, LEFT)
        self.assertFalse(self.e.enabled)
        self.assertFalse(self.w.retry_timer.isActive())
        self.assertTrue(self.w.retry_btn.isHidden())
        self.assertTrue(self.w.sharing_note.isHidden())
        self.assertIn("화면 공유 상태 확인", self.w.description.text())
        self.assertIn(self.phone.digest, self.w.unfinished)
        self.assertTrue(self.w.check_btn.isVisible())
        self.assertIn(fresh.ip, self.w.phones.item(0).text())
        QTest.mouseClick(self.w.wifi_btn, LEFT)
        self.assertTrue(self.e.enabled)
        self.assertEqual((self.e.target, self.e.transport), (fresh.digest, "wifi"))

    def test_retries_do_not_continue_on_the_wrong_phone_or_in_the_background(self):
        offline = self.offline()
        other = wireless.Phone(link.device_hash("other"), "Another", usb=True)
        with patch.object(self.e, "request_scan", return_value=True) as scan:
            self.w.show_phones(0, [offline, other], "")
            self.w.phones.setCurrentRow(1)
            self.assertFalse(self.w.retry_timer.isActive())
            self.w.retry_discovery()
            self.w.show_usb(0, self.phone)
            self.assertEqual(self.w.selected_phone(), other)
            self.w.phones.setCurrentRow(0)
            self.assertTrue(self.w.retry_timer.isActive())
            self.w.showMinimized()
            self.app.processEvents()
            self.assertFalse(self.w.retry_timer.isActive())
            self.w.retry_discovery()
            scan.assert_not_called()
        self.assertFalse(self.e.enabled)

    def test_usable_usb_during_a_search_and_late_wifi_result_cannot_switch_transport(self):
        self.offline()
        with patch.object(self.e, "request_scan", return_value=True):
            self.w.retry_discovery()
            wired = wireless.Phone(self.phone.digest, "Example", usb=True, wifi=True)
            self.w.show_usb(0, wired)
            self.assertTrue(self.w.scanning)
            self.assertTrue(self.w.connect_btn.isEnabled() and self.w.connect_btn.isVisible())
            self.assertFalse(self.w.retry_btn.isEnabled())
            QTest.mouseClick(self.w.connect_btn, LEFT)
            self.w.show_phones(0, [self.phone], "")
            self.w.retry_discovery()
            self.assertEqual(self.w.state, "loading")
            self.assertEqual((self.e.target, self.e.transport), (self.phone.digest, "usb"))
            self.assertTrue(self.e.enabled)
            self.assertFalse(self.w.retry_timer.isActive())

    def test_pairing_repair_requires_missing_key_wired_phone_and_confirmation(self):
        self.offline(wireless.PAIRING_MISSING)
        self.assertFalse(self.w.retry_timer.isActive())
        usb = wireless.Phone(self.phone.digest, "Example", True, True, wifi_issue=wireless.PAIRING_MISSING)
        self.w.show_phones(0, [usb], wireless.PAIRING_MISSING)
        self.assertEqual(self.w.wifi_btn.text(), "Wi-Fi 재등록")
        self.assertTrue(self.w.connect_btn.isEnabled())
        with patch.object(desk.DeskDialog, "exec", return_value=desk.QDialog.DialogCode.Rejected) as ask:
            QTest.mouseClick(self.w.wifi_btn, LEFT)
            ask.assert_called_once()
        self.assertFalse(self.e.enabled)
        self.assertFalse(self.w.retry_timer.isActive())

    def test_forgetting_while_discovering_cannot_restore_the_forgotten_phone(self):
        self.offline()
        with (
            patch.object(self.e, "request_scan", return_value=True),
            patch.object(desk.DeskDialog, "exec", return_value=desk.QDialog.DialogCode.Accepted),
            patch.object(wireless, "forget_wifi") as forget,
        ):
            self.w.retry_discovery()
            self.w.forget_wifi()
            forget.assert_called_once_with(self.phone.digest)
            self.assertEqual(self.w.phones.count(), 0)
            self.w.show_usb(0, self.phone)
            self.w.show_phones(0, [self.phone], "")
            self.assertEqual(self.w.phones.count(), 0)
            self.assertTrue(self.w.scan_delay.isActive())
            self.assertFalse(self.w.retry_timer.isActive())
            self.assertFalse(self.e.enabled)

    def test_device_change_during_scan_schedules_one_refresh(self):
        self.w.scanning = True
        for _ in range(12):
            self.w.rescan_after_change()
        self.assertTrue(self.w.refresh_on_complete)
        self.w.show_phones(0, [self.phone], "")
        self.assertTrue(self.w.scan_delay.isActive())
        self.assertFalse(self.w.refresh_on_complete)
        self.assertFalse(self.e.enabled)

    def test_preview_has_no_input_or_clipboard_actions(self):
        self.live()
        v = self.w.view
        self.assertTrue(self.w.pc.isHidden() and self.w.bottom.isHidden())
        self.assertIsNone(v.focusProxy())
        self.assertEqual(self.w.brand.text(), "보기 전용")
        menu = self.w.make_menu()
        labels = [a.text().split("\t")[0] for a in menu.actions() if not a.isSeparator()]
        self.assertEqual(
            labels, ["화면 회전", "전체 화면", "언어 / Language", "사용법과 단축키", "화면 공유 종료"]
        )
        menu.deleteLater()
        pos = v.rect_on_screen.center()
        with patch.object(desk.QGuiApplication, "clipboard") as clipboard_access:
            for button in (LEFT, MIDDLE, RIGHT):
                QTest.mouseClick(v, button, pos=pos.toPoint())
            QTest.mouseDClick(v, LEFT, pos=pos.toPoint())
            wheel = QWheelEvent(
                pos,
                pos,
                QPoint(),
                QPoint(0, -120),
                Qt.MouseButton.NoButton,
                CTRL,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            self.app.sendEvent(v, wheel)
            QTest.keyClick(v, K.Key_V, CTRL)
            QTest.keyClick(v, K.Key_V, CTRL | SHIFT)
            QTest.keyClick(v, K.Key_Tab)
            for fn in (
                self.w.home,
                self.w.back,
                self.w.switcher,
                self.w.notifications,
                self.w.compose,
                self.w.paste,
                self.w.copy_only,
                self.w.reset_input,
            ):
                fn()
            self.e.send.assert_not_called()
            clipboard_access.assert_not_called()
            self.assertTrue(self.w.composer.isHidden())

    def test_offline_wifi_removal_is_explicit_and_never_starts_a_session(self):
        remote = wireless.Phone(self.phone.digest, "Sample", False, True)
        self.w.show_phones(0, [remote], "")
        with patch.object(desk.DeskDialog, "exec") as ask, patch("wireless.forget_wifi") as forget:
            ask.return_value = desk.QDialog.DialogCode.Rejected
            self.w.forget_wifi()
            forget.assert_not_called()
            ask.return_value = desk.QDialog.DialogCode.Accepted
            self.w.forget_wifi()
            forget.assert_called_once_with(remote.digest)
        self.assertFalse(self.e.enabled)
        self.assertIsNone(self.w.selected_phone())
        self.settings.remove.assert_called_once_with("phones/" + remote.digest)

    def test_minimize_preserves_view_only_and_restores_without_input(self):
        self.live()
        self.w.showMinimized()
        self.app.processEvents()
        self.assertTrue(self.e.minimized and self.e.view_only)
        self.e.frames.append(fixture())
        self.w.showNormal()
        self.app.processEvents()
        self.assertTrue(self.e.enabled and self.e.view_only)
        self.assertFalse(self.e.minimized)
        self.assertTrue(self.w.bottom.isHidden() and self.w.pc.isHidden())
        self.assertIsNone(self.w.view.focusProxy())
        self.e.send.assert_not_called()

    def test_return_to_control_requires_new_connection(self):
        self.live()
        self.w.toggle()
        self.assertFalse(self.e.running)
        self.w.status("pause", "Stopped")
        self.w.show_phones(self.e.generation, [self.phone], "")
        self.assertTrue(self.w.view_check.isChecked())
        self.w.view_check.setChecked(False)
        QTest.mouseClick(self.w.connect_btn, LEFT)
        self.e.running = True
        self.w.status("live", "USB")
        self.app.processEvents()
        self.assertFalse(self.e.view_only)
        self.assertTrue(self.w.pc.isVisible() and self.w.bottom.isVisible())
        self.assertIs(self.w.view.focusProxy(), self.w.pc)
        self.assertEqual(self.w.brand.text(), "iPhone Desk")


if __name__ == "__main__":
    unittest.main()
