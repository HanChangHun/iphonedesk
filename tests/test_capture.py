"""Exercise real encoders with synthetic frames in disposable, local directories."""

import asyncio
import errno
import io
import json
import os
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import av
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage

from iphonedesk.device.link import Mirror
from iphonedesk.device.picture import Picture
from iphonedesk.engine import Engine
from iphonedesk.media import capture, movie
from iphonedesk.media.capture import Capture, ReplayRing, Saves
from iphonedesk.media.diagnostics import Event, Meter, Options, Stats, Timeline
from iphonedesk.media.movie import Movie, Sample, export_replay
from iphonedesk.media.session import MediaSession, native_png
from tests.fixtures import app_screen, desktop_app, service_context, video_frame

STATS = Stats(27, 4, 2)


def png():
    image = QImage(812, 1756, QImage.Format.Format_RGB32)
    image.fill(0xFF355673)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise ValueError
    return bytes(buffer.data())


def rows_for(path):
    with zipfile.ZipFile(path.with_suffix(".zip")) as archive:
        assert archive.namelist() == ["screen.mp4", "timeline.jsonl"]
        assert archive.read("screen.mp4") == path.read_bytes()
        return [json.loads(row) for row in archive.read("timeline.jsonl").splitlines()]


class HistoryTests(unittest.TestCase):
    def test_inclusive_thirty_second_boundary_and_expiry_during_idle(self):
        ring = ReplayRing()
        for t in (10, 11, 12, 30009, 30010):
            ring.events.append(Event(t, "up"))
            ring.add(Sample(t, b"jpeg", 0, STATS))
        images, marks = ring.snapshot(30011)
        self.assertEqual([f.at for f in images], [11, 12, 30009, 30010])
        self.assertEqual([m.at for m in marks], [11, 12, 30009, 30010])
        self.assertEqual(ring.size, 16)
        ring.trim(60011)
        self.assertEqual(ring.snapshot(60011), ((), ()))
        self.assertEqual(ring.size, 0)

    def test_byte_limit_drops_oldest_frame_and_its_events(self):
        ring = ReplayRing(limit=8)
        for t in range(80):
            ring.events.append(Event(t, "down"))
            ring.add(Sample(t, b"jpeg", 0, STATS))
        frames, marks = ring.snapshot(80)
        self.assertEqual([f.at for f in frames], [78, 79])
        self.assertEqual([m.at for m in marks], [78, 79])
        ring.clear()
        self.assertEqual(ring.snapshot(81), ((), ()))

    def test_meter_has_no_estimate_of_network_or_end_to_end_delay(self):
        meter = Meter()
        meter.add(100, 9, False)
        meter.add(110, 2, True)
        meter.add(111, 7, False)
        self.assertEqual(meter.read(1099), Stats(3, 7, 1))
        self.assertEqual(meter.read(1100), Stats(2, 7, 1))
        self.assertEqual(meter.read(1111), Stats(0, None, 0))

    def test_schema_rejects_keyboard_clipboard_commands_and_raw_event_payloads(self):
        secret = "secret.example.invalid/한글-19420"
        for kind in ("typing", "paste", "key", "keyboard", "clipboard", "copy", "command", secret):
            self.assertIsNone(Event.sent(7, kind, (secret,), touches=True))
        path = ((17001, 19193, 63771, 37391),)
        self.assertFalse(Event.sent(7, "drag", path, touches=False).paths)
        event = Event.sent(7, "drag", path, touches=True)
        self.assertTrue(event.paths)
        file = io.BytesIO()
        timeline = Timeline(file)
        timeline.inputs([Event(2, "down"), Event(4, secret), Event(5, "key"), event], 3)
        rows = [json.loads(row) for row in file.getvalue().splitlines()]
        self.assertEqual(rows[1:], [{"ms": 4, "input": "drag"}])
        self.assertNotIn(b"17001", file.getvalue())
        self.assertNotIn(b"secret.example", file.getvalue())


class FileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = desktop_app()

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = video_frame()[0]
        self.notices = []
        self.saves = Saves(lambda *args: self.notices.append(args))
        self.addCleanup(self.saves.close)

    def sample(self, at, angle=0):
        return Sample(at, self.source, angle, STATS)

    def test_protected_videos_folder_keeps_fragments_timeline_and_final_video_together(self):
        blocked = self.folder / "Videos" / "iPhoneDesk"
        fallback = self.folder / "iPhoneDesk" / "Captures"
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.folder)))
        self.assertEqual(movie.local_capture_folder(), fallback)
        self.assertFalse(fallback.exists())
        mkdir = Path.mkdir

        def guarded(path, *args, **kwargs):
            if path == blocked:
                raise FileNotFoundError(errno.ENOENT, "protected folder", str(path))
            return mkdir(path, *args, **kwargs)

        item = Movie(blocked, Options(report=True))
        self.addCleanup(item.close)
        with patch.object(Path, "mkdir", guarded):
            item.write(self.sample(100), [])
            self.assertEqual(item.partial.parent, fallback)
            self.assertTrue(item.partial.is_file())
            item.log.rollover()  # A long recording spills its timeline to the same directory.
            item.write(self.sample(200), [])
            path = item.finish(350, [])
        self.assertEqual(path.parent, fallback)
        self.assertEqual(rows_for(path)[-1], {"duration_ms": 250})
        self.assertFalse(item.partial.exists())
        self.assertFalse(blocked.exists())
        with av.open(path) as video:
            self.assertEqual(sum(1 for _ in video.decode(video=0)), 2)

    def test_protected_existing_folder_redirects_png_and_saved_replay_on_first_open(self):
        blocked = self.folder / "protected"
        blocked.mkdir()
        fallback = self.folder / "Captures"
        original = Path.open

        def guarded(path, *args, **kwargs):
            if path.parent == blocked:
                raise PermissionError(errno.EACCES, "protected file", str(path))
            return original(path, *args, **kwargs)

        data = png()
        with (
            patch.object(movie, "local_capture_folder", return_value=fallback),
            patch.object(Path, "open", guarded),
        ):
            photo = movie.save_png(blocked, data)
            clip = export_replay(blocked, Options(), [self.sample(50).compressed()], (), 500)
        self.assertEqual(photo.parent, fallback)
        self.assertEqual(photo.read_bytes(), data)
        self.assertEqual(clip.parent, fallback)
        self.assertFalse(list(blocked.iterdir()))
        with av.open(clip) as video:
            self.assertEqual(video.duration, 450000)

    def test_two_denied_destinations_fail_once_and_do_not_expose_paths(self):
        fallback = self.folder / "Captures"
        with (
            patch.object(movie, "local_capture_folder", return_value=fallback),
            patch.object(movie, "destination", side_effect=PermissionError("private path")) as create,
        ):
            lane = Capture(self.folder, Options(), False, self.saves)
            lane.offer(self.sample(120))
            lane.stop(690)
            self.saves.close()
        self.assertEqual(self.notices, [(capture.WRITE_FAILED, None)])
        self.assertEqual([c.args[0] for c in create.call_args_list], [self.folder, fallback])
        self.assertFalse(list(self.folder.iterdir()))

    def test_no_redirection_on_disk_full_name_collision_or_late_write_error(self):
        with patch.object(movie, "local_capture_folder") as fallback:
            for error in (OSError(errno.ENOSPC, "full"), FileExistsError("collision")):
                with (
                    self.subTest(error=error),
                    patch.object(Path, "open", side_effect=error),
                    self.assertRaises(type(error)),
                ):
                    movie.save_png(self.folder, b"test")
            with patch.object(Path, "open") as create, self.assertRaises(PermissionError):
                create.return_value.write.side_effect = PermissionError("write failed")
                movie.save_png(self.folder, b"test")
            fallback.assert_not_called()

    def test_recording_publishes_complete_fragments_without_claiming_the_file_is_finished(self):
        item = Movie(self.folder, Options(report=True))
        self.addCleanup(item.close)
        for index in range(45):
            item.write(self.sample(1000 + index * 60), [])
        self.assertFalse(item.path.exists())
        self.assertFalse(list(self.folder.glob("*.zip")))
        # Open only the bytes that have made it out of the process, with the muxer still open.
        snapshot = item.partial.read_bytes()
        self.assertGreater(len(snapshot), 0)
        with av.open(io.BytesIO(snapshot)) as video:
            frames = list(video.decode(video=0))
        self.assertGreater(len(frames), 1)
        self.assertLess(len(frames), 45)
        finished = item.finish(4000, [])
        self.assertFalse(item.partial.exists())
        with av.open(finished) as video:
            self.assertEqual(sum(1 for _ in video.decode(video=0)), 45)

    def test_slow_encoder_does_not_publish_an_incomplete_movie_or_lose_the_final_write(self):
        lane = Capture(self.folder, Options(), False, self.saves)
        started, resume = threading.Event(), threading.Event()
        write = lane.movie.write

        def delayed(sample, events):
            started.set()
            if not resume.wait(5):
                raise TimeoutError()
            write(sample, events)

        with patch.object(lane.movie, "write", side_effect=delayed):
            lane.offer(self.sample(500))
            try:
                self.assertTrue(started.wait(3))
                lane.stop(1200)
                self.assertTrue(self.saves.pending("record"))
                self.assertFalse(self.notices)
                self.assertFalse(list(self.folder.glob("*.mp4")))
            finally:
                resume.set()
                self.saves.close()
        self.assertFalse(self.saves.pending())
        self.assertEqual(len(self.notices), 1)
        self.assertEqual(self.notices[0][0], capture.SAVED)
        self.assertTrue(self.notices[0][1].is_file())

    def test_plain_movie_has_only_video_source_pixels_no_overlays_or_sidecars(self):
        item = Movie(self.folder, Options())
        self.addCleanup(item.close)
        source = Picture(self.source, av.VideoFrame(42, 84, "bgra"))
        item.write(Sample(4100, source, 0, STATS), [Event(4100, "down", ((0.2, 0.1, 0.2, 0.1),))])
        item.write(self.sample(4241, 90), [])
        item.write(self.sample(8105, 180), [])
        path = item.finish(8601, [])
        self.assertEqual(list(self.folder.iterdir()), [path])
        with av.open(path) as video:
            self.assertEqual(len(video.streams), 1)
            self.assertEqual(video.streams.video[0].codec_context.codec.name, "h264")
            frames = list(video.decode(video=0))
            self.assertEqual([round(frame.time * 1000) for frame in frames], [0, 141, 4005])
            self.assertEqual(video.duration, 4501000)
        self.assertEqual([(f.width, f.height) for f in frames], [(402, 874)] * 3)
        self.assertAlmostEqual(
            memoryview(frames[0].planes[0])[0], memoryview(frames[0].planes[0])[5000], delta=3
        )
        # Landscape content was fitted onto the same canvas rather than stretched.
        self.assertLess(memoryview(frames[1].planes[0])[0], 22)
        self.assertGreater(memoryview(frames[1].planes[0])[437 * frames[1].planes[0].line_size + 200], 30)

    def test_saved_replay_pts_and_report_use_only_the_requested_interval(self):
        ring = ReplayRing()
        for t in (7999, 8000, 8942, 17301, 37913):
            ring.add(self.sample(t, 90 if t == 17301 else 0).compressed())
        ring.events.extend(
            [
                Event(7999, "siri"),
                Event(8000, "down", ((0.2, 0.6, 0.2, 0.6),)),
                Event(8122, "drag", ((0.1, 0.3, 0.4, 0.7),)),
                Event(37999, "home"),
                Event(38001, "up"),
            ]
        )
        images, marks = ring.snapshot(38000)
        out = export_replay(self.folder, Options(True, True, True), images, marks, 38000)
        rows = rows_for(out)
        self.assertEqual(rows[-1], {"duration_ms": 30000})
        self.assertEqual(
            [(r["ms"], r["input"]) for r in rows if "input" in r],
            [(0, "down"), (122, "drag"), (29999, "home")],
        )
        with av.open(out) as video:
            self.assertEqual(video.duration, 30_000_000)
            frames = list(video.decode(video=0))
            self.assertEqual([round(f.time * 1000) for f in frames], [r["ms"] for r in rows if "fps" in r])
        self.assertEqual([r["ms"] for r in rows if "fps" in r], [0, 942, 9301, 29913])
        self.assertEqual(rows[0]["clock"], "ms from first video frame")
        self.assertEqual(len(list(self.folder.iterdir())), 2)

    def test_still_holds_last_picture_until_stop_and_flushes_last_input(self):
        lane = Capture(self.folder, Options(report=True), False, self.saves)
        lane.offer(self.sample(7000))
        lane.sent(7642, "scroll", [(0, 1, 2, 3)])
        lane.stop(9080)
        lane.stop(9081)
        self.saves.close()
        self.assertEqual(len(self.notices), 1)
        message, path = self.notices[0]
        self.assertEqual(message, capture.REPORT_SAVED)
        rows = rows_for(path)
        self.assertEqual(rows[-2:], [{"ms": 642, "input": "scroll"}, {"duration_ms": 2080}])
        with av.open(path) as video:
            self.assertEqual(video.duration, 2080000)

    def test_replay_never_writes_without_save_and_late_compression_cannot_restore_it(self):
        lane = Capture(self.folder, Options(report=True), True, self.saves)
        started, release = threading.Event(), threading.Event()

        def compress(scaler):
            started.set()
            release.wait(2)
            return self.sample(41).compressed()

        frame = Mock(at=41, compressed=compress)
        lane.offer(frame)
        self.assertTrue(started.wait(2))
        lane.sent(45, "home", ())
        lane.stop(47)
        release.set()
        lane.worker.shutdown(wait=True)
        self.assertFalse(lane.ring.frames or lane.ring.events)
        self.assertFalse(list(self.folder.iterdir()))
        self.assertEqual(lane.save_recent(48), capture.NOT_READY)

    def test_save_snapshots_survive_stop_and_do_not_include_later_events(self):
        lane = Capture(self.folder, Options(report=True), True, self.saves)
        lane.offer(self.sample(54))
        lane.worker.submit(lambda: None).result(timeout=3)
        lane.sent(74, "down", [])
        lane.save_recent(500)
        lane.sent(501, "lock", [])
        lane.stop(600)
        self.saves.close()
        rows = rows_for(self.notices[0][1])
        self.assertEqual([r["input"] for r in rows if "input" in r], ["down"])
        self.assertEqual(rows[-1], {"duration_ms": 446})
        self.assertEqual(lane.ring.size, 0)

    def test_report_failure_keeps_playable_video(self):
        with patch("iphonedesk.media.movie.bundle", side_effect=OSError("sensitive path")):
            lane = Capture(self.folder, Options(report=True), False, self.saves)
            lane.offer(self.sample(411))
            lane.stop(500)
            self.saves.close()
        message, path = self.notices[0]
        self.assertEqual(message, capture.REPORT_FAILED)
        with av.open(path) as video:
            self.assertEqual(len(list(video.decode(video=0))), 1)

    def test_disk_error_is_sanitized_and_cannot_overwrite_an_existing_file(self):
        path = self.folder / "previous.mp4"
        path.write_bytes(b"original")
        with patch.object(movie, "destination", return_value=path):
            lane = Capture(self.folder, Options(), False, self.saves)
            lane.offer(self.sample(1))
            lane.stop(2)
            self.saves.close()
        self.assertEqual(self.notices, [(capture.WRITE_FAILED, None)])
        self.assertEqual(path.read_bytes(), b"original")


class MediaTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.engine = Engine()
        self.engine.loop = asyncio.get_running_loop()
        self.engine.change(True, "wifi", "private-device-name")
        self.engine.running = True
        self.mirror = object.__new__(Mirror)
        self.mirror.cover = app_screen()
        self.mirror.s = Mock(_rsd=object())
        self.media = self.engine.media = MediaSession(self.engine, self.mirror, self.engine.generation)
        self.rev = self.mirror.cover.revision
        self.media.observe(video_frame(), self.rev, 0, False)
        self.addCleanup(self.engine.saves.close)
        self.addAsyncCleanup(self.media.close)

    def start(self, mode):
        self.media.request(mode, True, self.folder, Options(report=True), self.rev)
        return self.media.captures[mode]

    async def test_full_size_phone_png_and_no_fallback_to_desktop_pixels(self):
        data = png()
        ctx, service = service_context()
        service.active_display_unique_id.return_value = "active-panel"
        service.capture_screenshot.return_value = {"image": data}
        with patch("iphonedesk.media.session.ScreenCaptureService", return_value=ctx):
            self.media.request("png", True, self.folder, Options(), self.rev)
            await self.media.screenshot
        self.engine.saves.close()
        path = next(self.folder.glob("*.png"))
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(QImage(str(path)).height(), 1756)
        service.capture_screenshot.assert_awaited_once_with(
            display_unique_id="active-panel", requested_format="png"
        )

    async def test_canceled_or_invalid_screenshot_cannot_be_written(self):
        ctx, service = service_context()
        service.capture_screenshot.return_value = {"image": b"not a png"}
        with patch("iphonedesk.media.session.ScreenCaptureService", return_value=ctx):
            with self.assertRaises(ValueError):
                await native_png(None, lambda: True)
            valid = Mock(side_effect=[True, False])
            service.capture_screenshot.return_value = {"image": png()}
            self.assertIsNone(await native_png(None, valid))
            service.capture_screenshot.reset_mock()
            self.assertIsNone(await native_png(None, lambda: False))
            service.capture_screenshot.assert_not_awaited()

    async def test_shutdown_keeps_media_pending_until_handoff_to_the_save_worker(self):
        engine = self.engine
        gen = engine.generation
        engine.closing = True
        engine.change(False)
        entered, release = asyncio.Event(), asyncio.Event()
        close = self.media.close

        async def delayed():
            entered.set()
            await release.wait()
            await close()

        self.mirror.close = AsyncMock(return_value=None)
        with patch.object(self.media, "close", side_effect=delayed):
            drain = asyncio.create_task(engine._stop_stream(self.mirror, gen, "test", []))
            try:
                await asyncio.wait_for(entered.wait(), 2)
                self.assertIs(engine.media, self.media)
                self.assertFalse(self.media.ready())
            finally:
                release.set()
                await asyncio.wait_for(drain, 2)
        self.assertIsNone(engine.media)
        self.mirror.close.assert_awaited_once()

    async def test_lock_discards_recent_and_finishes_regular_recording_once(self):
        self.start("record")
        recent = self.start("replay")
        self.media.sent("down", [(3, 3, 4, 4)])
        self.mirror.cover.update({"lockScreenVisible": True})
        self.assertFalse(self.media.captures)
        self.assertFalse(recent.ring.events or recent.ring.frames)
        self.assertIsNone(self.media.latest)
        self.mirror.cover.update({"lockScreenVisible": False})
        self.media.request("replay", True, self.folder, Options(), self.rev)
        self.assertFalse(self.media.captures)
        self.engine.saves.close()
        self.assertEqual(len(list(self.folder.glob("*.mp4"))), 1)

    async def test_stall_allows_only_explicit_pre_stall_save_until_expiry(self):
        with patch("iphonedesk.media.session.clock_ms", return_value=10_000):
            recent = self.start("replay")
        recent.worker.submit(lambda: None).result(timeout=3)
        recent.sent(10_050, "home", ())
        with patch("iphonedesk.media.session.clock_ms", return_value=11_000):
            self.engine.pause_video(self.engine.generation)
        self.assertEqual(recent.frozen_at, 11_000)
        recent.sent(11_003, "up", ())
        recent.offer(Sample(12_000, video_frame()[0], 0, STATS))
        self.assertEqual(recent.last, 10_000)
        with patch("iphonedesk.media.session.clock_ms", return_value=12_000):
            self.media.request("save", True, None, Options(), self.rev)
        self.engine.saves.close()
        path = next(self.folder.glob("*.mp4"))
        rows = rows_for(path)
        self.assertEqual([r["input"] for r in rows if "input" in r], ["home"])
        self.assertEqual(rows[-1], {"duration_ms": 1000})
        self.assertFalse(recent.expire(40_000))
        self.assertTrue(recent.expire(40_001))
        self.assertEqual(recent.ring.size, 0)
        self.assertEqual(recent.save_recent(40_001), capture.NOT_READY)

    async def test_running_replay_honors_a_newly_remembered_video_folder_only_on_save(self):
        fallback = self.folder / "Captures"
        with patch("iphonedesk.media.session.clock_ms", return_value=1000):
            recent = self.start("replay")
        recent.worker.submit(lambda: None).result(timeout=3)
        self.assertFalse(list(self.folder.iterdir()))
        with patch("iphonedesk.media.session.clock_ms", return_value=2000):
            self.media.request("save", True, fallback, Options(), self.rev)
        self.engine.saves.close()
        self.assertEqual(list(self.folder.iterdir()), [fallback])
        self.assertEqual(rows_for(next(fallback.glob("*.mp4")))[-1], {"duration_ms": 1000})

    async def test_stalled_replay_is_destroyed_at_lock_without_save(self):
        recent = self.start("replay")
        self.engine.pause_video(self.engine.generation)
        self.mirror.cover.display({"backlightState": "off"})
        self.assertTrue(recent.closed)
        self.assertFalse(recent.ring.frames or recent.ring.events)
        self.assertFalse(self.media.captures)
        self.assertFalse(list(self.folder.iterdir()))

    async def test_new_generation_cannot_save_old_replay_or_revive_recording(self):
        recent = self.start("replay")
        self.engine.change(True, "usb", "other")
        self.media.request("record", True, self.folder, Options(), self.rev)
        self.media.request("save", True, None, Options(), self.rev)
        self.assertNotIn("record", self.media.captures)
        await self.media.close()
        self.assertFalse(recent.ring.events or recent.ring.frames)
        self.assertFalse(list(self.folder.iterdir()))

    async def test_successful_hid_sends_only_and_no_contact_payload_in_log(self):
        recent = self.start("replay")
        s = self.mirror.s
        s._ensure_hid = AsyncMock()
        s._uhs.send_touchscreen = AsyncMock()
        s._uhs.multi_drag = AsyncMock()
        await self.mirror.touch((3, 8))
        await self.mirror.touch((6, 7))
        await self.mirror.touch((6, 7), False)
        await self.mirror.gesture([(4, 7, 6, 9)], 0.1, kind="scroll")
        s._uhs.send_touchscreen.side_effect = OSError
        with self.assertRaises(OSError):
            await self.mirror.touch((1, 1))
        self.assertEqual([e.kind for e in recent.ring.events], ["down", "drag", "up", "scroll"])
        self.assertTrue(all(not e.paths for e in recent.ring.events))
