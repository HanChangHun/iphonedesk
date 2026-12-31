"""Synthetic checks for motion, quiet-picture refinement and high-DPI rendering."""

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import av
from pymobiledevice3.remote.core_device.device_info import display_rotation
from PySide6.QtCore import Qt

from iphonedesk import engine
from iphonedesk.device.picture import (
    SETTLE,
    DetailRefresh,
    Motion,
    Picture,
    Render,
    display_geometry,
    fit,
    output_size,
    scale_rgb,
)
from iphonedesk.ui.screen import Screen
from tests.fixtures import desktop_app


def raw_frame(level=62, w=420, h=880):
    frame = av.VideoFrame(w, h, "yuv420p")
    for plane, value in zip(frame.planes, (level, 128, 128), strict=True):
        plane.update(bytes([value]) * plane.buffer_size)
    return frame


class QualityTests(unittest.TestCase):
    def test_coredevice_orientation_is_normalized_before_scaling(self):
        frame = raw_frame()
        for angle in (0, 90, 180, 270):
            with self.subTest(angle=angle):
                rotation = display_rotation({"currentOrientation": f"rot{angle}"})
                self.assertEqual(display_geometry(frame, (420, 880), rotation), (420, 880, angle))
        self.assertEqual(display_geometry(frame, (420, 880), 270), (420, 880, 270))
        self.assertEqual(display_geometry(frame, (420, 880), None), (420, 880, 0))
        self.assertEqual(display_geometry(frame, (880, 420), -90), (420, 880, 0))

    def test_fit_in_physical_pixels_before_or_after_rotation(self):
        for box in [(885, 1925), (459, 999), (740, 450), (1280, 300), (3840, 2160)]:
            for turn in (0, 90, 180, 270):
                w, h = fit(1206, 2622, box, turn)
                x, y = box[::-1] if turn % 180 else box
                self.assertLessEqual(w, x)
                self.assertLessEqual(h, y)
                self.assertLessEqual(abs(w - h * 1206 / 2622), 1.25)
                self.assertEqual(w % 2, 0)
        self.assertEqual(fit(100, 100, (1, 1), 0), (1, 1))
        w, h = output_size(1206, 2622, (7680, 4320), 0)
        self.assertLessEqual(w * h, 4_500_000)

    def test_frame_uses_native_crop_and_consistent_phone_aspect(self):
        frame = raw_frame(128)
        y = frame.planes[0]
        for row in range(704):
            offset = row * y.line_size
            memoryview(y)[offset : offset + 336] = b"\x40" * 336
        r = Render()
        r.viewport = ((306, 650), 0)
        r.video.decode = Mock(return_value=frame)
        prepared, w, h, turn = r.draw([b"packet"], (420, 880), 0)
        self.assertIsInstance(prepared, Picture)
        self.assertTrue(r.reduced)
        self.assertEqual((w, h, turn), (420, 880, 0))
        self.assertLessEqual(abs(prepared.original.width - 336), 3)
        self.assertLessEqual(abs(prepared.original.height - 704), 3)
        self.assertEqual((prepared.rgb.width, prepared.rgb.height), fit(w, h, (306, 650), 0))
        self.assertEqual(prepared.rgb.format.name, "bgra")

    def test_fine_lines_are_filtered_before_downsampling(self):
        src = raw_frame(w=800, h=620)
        y = src.planes[0]
        for row in range(620):
            offset = row * y.line_size
            memoryview(y)[offset : offset + 800] = bytes((16, 235)) * 400
        dst = scale_rgb(src, (240, 186))
        pixels = memoryview(dst.planes[0])
        row = pixels[dst.planes[0].line_size * 90 :][: 240 * 4]
        samples = list(row[12 * 4 : 226 * 4 : 4])
        self.assertLess(max(samples) - min(samples), 7)
        self.assertTrue(118 < sum(samples) / len(samples) < 136)

    def test_small_noise_does_not_start_a_refresh_cycle(self):
        m = Motion()
        self.assertFalse(m.changed(raw_frame(62)))
        self.assertFalse(m.changed(raw_frame(67)))
        self.assertFalse(m.different)
        self.assertTrue(m.changed(raw_frame(180)))
        self.assertTrue(m.different)
        self.assertFalse(m.changed(raw_frame(180)))
        self.assertFalse(m.different)

    def test_small_button_feedback_counts_for_input_without_refreshing_video(self):
        motion = Motion()
        motion.changed(raw_frame())
        highlighted = raw_frame()
        plane = highlighted.planes[0]
        for row in range(40):
            start = row * plane.line_size
            memoryview(plane)[start : start + 40] = b"\xc0" * 40
        self.assertFalse(motion.changed(highlighted))
        self.assertTrue(motion.different)

    def test_no_extra_requests_during_motion_and_one_when_it_stops(self):
        policy = DetailRefresh()
        for i in range(300):
            now = 10 + i / 60
            policy.picture(now, moving=True, reduced=False, key=False)
            self.assertGreater(policy.delay(now, 0), 0)
        self.assertAlmostEqual(policy.delay(now, 0), SETTLE)
        self.assertEqual(policy.delay(now + SETTLE + 0.001, 0), 0)
        policy.requested()
        self.assertIsNone(policy.delay(now + 1, 0))
        policy.picture(now + 2, moving=True, reduced=False, key=True)
        self.assertIsNone(policy.delay(now + 3, 0))

    def test_idle_reduced_picture_and_loss_cooldown(self):
        policy = DetailRefresh()
        policy.picture(5, moving=False, reduced=True, key=True)
        self.assertGreater(policy.delay(5.4, 5.3), 0.8)
        self.assertEqual(policy.delay(6.31, 5.3), 0)
        policy.requested()
        policy.picture(6.4, moving=False, reduced=True, key=True)
        self.assertIsNone(policy.delay(8, 0))
        policy.picture(9, moving=False, reduced=False, key=False)
        policy.picture(10, moving=False, reduced=True, key=False)
        self.assertEqual(policy.delay(10.5, 0), 0)


class LiveTests(unittest.IsolatedAsyncioTestCase):
    async def test_pump_sends_a_single_refinement_after_real_decoded_changes(self):
        q = asyncio.Queue()
        e = engine.Engine()
        e.enabled = True
        e.loop = asyncio.get_running_loop()
        e.pool = None
        e.viewport = ((300, 600), 0)
        now = 100.0
        requested = Mock()
        peer = SimpleNamespace(
            _device_disconnected=asyncio.Event(),
            _device_silent=False,
            _active_recv_task=SimpleNamespace(done=lambda: False),
            _display_size=(420, 880),
            _display_rotation=0,
            _stream_started_t=e.loop.time(),
            _last_packet_t=e.loop.time(),
            _subscribers={q: SimpleNamespace(needs_key=False)},
            _request_recovery_idr=requested,
        )
        mirror = SimpleNamespace(s=peer, q=q)

        async def packets():
            nonlocal now
            yield b"\0\0\0\0\2k"
            for i in range(25):
                now += 0.08
                yield b"\0\0\0\0\1p"
                requested.assert_not_called()
            now += SETTLE + 0.01
            yield b""
            requested.assert_called_once_with(reason="desktop-detail")
            now += 0.5
            yield b""
            self.assertEqual(requested.call_count, 1)
            self.assertIsInstance(e.frames[-1][0], Picture)
            e.change(False)
            yield b""

        q.get = packets().__anext__
        frames = [raw_frame(50), raw_frame(210)]
        with (
            patch("iphonedesk.engine.time", SimpleNamespace(monotonic=lambda: now)),
            patch("iphonedesk.device.picture.Video.decode", side_effect=lambda _: frames[e.received % 2]),
        ):
            await e.pump(mirror, e.generation, "test")
        self.assertFalse(e.frames)


class ResizeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = desktop_app()

    def test_resize_and_rotate_the_original_without_receiving_more_video(self):
        e = engine.Engine()
        win = SimpleNamespace(engine=e, offset=0)
        screen = Screen(win)
        screen.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        try:
            screen.resize(220, 470)
            screen.show()
            self.app.processEvents()
            r = Render()
            r.viewport = e.viewport
            original = raw_frame()
            r.video.decode = Mock(return_value=original)
            screen.frame(r.draw([b"demo"], (420, 880), 0))
            screen.grab()
            small = screen.history[1]
            for w, h, angle in ((402, 850, 0), (830, 415, 90), (500, 880, 180), (745, 453, 270)):
                win.offset = angle
                screen.resize(w, h)
                self.app.processEvents()
                screen.grab()
                rgb = screen.history[1]
                self.assertIsNot(rgb, small)
                self.assertIs(screen.original, original)
                self.assertEqual((rgb.width, rgb.height), output_size(420, 880, e.viewport[0], angle))
                box = screen.rect_on_screen
                self.assertAlmostEqual(box.width() / box.height(), 880 / 420 if angle % 180 else 420 / 880)
                a, b = screen.norm(box.center())
                self.assertAlmostEqual(a, 0.5)
                self.assertAlmostEqual(b, 0.5)
            screen.lost()
            self.assertIsNone(screen.original)
            self.assertIsNone(screen.history)
        finally:
            screen.hide()
            screen.deleteLater()
            self.app.processEvents()
