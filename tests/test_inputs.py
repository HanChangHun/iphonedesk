"""Test manual and command input ordering without sending device events."""

import asyncio
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

from iphonedesk.device.link import Mirror
from iphonedesk.engine import Engine
from iphonedesk.inputs import MAX_PENDING, InputQueue
from tests.fixtures import app_screen, stop_task


class QueueTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.e = Engine()
        self.e.enabled = self.e.running = True
        self.m = NS(
            point=None,
            prepare_input=AsyncMock(),
            touch=AsyncMock(),
            key=AsyncMock(),
            reset_input=AsyncMock(),
            transfer=AsyncMock(),
            cover=app_screen(),
            swipe_cover=AsyncMock(),
            home=AsyncMock(),
            switcher=AsyncMock(),
        )
        self.queue = self.e.inputs = InputQueue(self.e, self.m, self.e.generation)

    def enqueue(self, kind, *args, age=0):
        self.queue.enqueue(kind, args, time.monotonic() - age)

    async def drain(self):
        worker = asyncio.create_task(self.queue.run())
        try:
            async with asyncio.timeout(1):
                while self.queue.available.is_set() and not worker.done():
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
        for i in range(MAX_PENDING * 4):
            self.enqueue("up", (i, i))
            self.assertLessEqual(len(self.queue.pending), MAX_PENDING)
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

    async def test_video_pause_releases_touch_and_discards_old_commands(self):
        self.e.loop = asyncio.get_running_loop()
        self.m.point = (5, 8)
        self.enqueue("move", (20, 40))
        self.enqueue("typing", "pending")
        before_pause = time.monotonic()
        self.e.pause_video(self.e.generation)
        self.e.send("key", 80)
        self.e.paused = False
        self.queue.enqueue("key", (81,), before_pause)
        self.enqueue("key", 82)
        await asyncio.sleep(0)
        await self.drain()
        self.assertEqual(self.e.generation, 0)
        self.m.touch.assert_awaited_once_with((5, 8), False)
        self.m.transfer.assert_not_awaited()
        self.m.key.assert_awaited_once_with(82)

    async def test_minimize_invalidates_pending_input_and_restore_does_not_resume_it(self):
        gen = self.e.generation
        self.enqueue("typing", "pending")
        self.e.set_minimized(True)
        self.assertTrue(self.e.minimized)
        self.assertNotEqual(self.e.generation, gen)
        self.assertFalse(self.queue.active())
        self.e.change(True, "wifi", "second")
        self.assertFalse(self.e.enabled)
        self.e.set_minimized(False)
        self.assertFalse(self.e.minimized or self.e.enabled or self.e.running)
        self.enqueue("key", 82)
        await self.drain()
        self.assertFalse(self.queue.pending)
        self.m.transfer.assert_not_awaited()
        self.m.key.assert_not_awaited()

    async def test_fast_restore_cannot_revive_inflight_command(self):
        self.e.loop = asyncio.get_running_loop()

        async def interrupted(_):
            self.e.set_minimized(True)
            self.e.set_minimized(False)
            await asyncio.sleep(0)
            self.assertFalse(self.m.input_valid())

        self.m.prepare_input.side_effect = interrupted
        self.enqueue("key", 81)
        await self.drain()
        self.assertFalse(self.e.enabled or self.e.running)
        self.m.key.assert_not_awaited()

    async def test_late_usb_failure_does_not_reattach_input_to_the_previous_phone(self):
        async def fail(*args):
            self.e.change(True, "wifi", "second")
            raise ConnectionError

        self.m.key.side_effect = fail
        self.enqueue("key", 44)
        self.enqueue("key", 45)
        await self.drain()
        self.m.key.assert_awaited_once_with(44)
        self.m.reset_input.assert_not_awaited()
        self.assertFalse(self.queue.pending)

    async def test_stopped_transfer_cannot_complete_a_new_draft(self):
        receipts = []
        self.e.input_result.connect(lambda *args: receipts.append(args))

        async def stop(text):
            self.e.change(False)

        self.m.paste = AsyncMock(side_effect=stop)
        self.enqueue("paste", "first")
        await self.drain()
        self.m.paste.assert_awaited_once_with("first")
        self.assertFalse(receipts)

    async def test_cancel_during_touch_release_cannot_start_a_fresh_gesture(self):
        self.m.point = (13, 21)

        def release(*args):
            self.m.point = None
            self.e.change(False)

        self.m.touch.side_effect = release
        self.enqueue("down", (9, 8))
        await self.drain()
        self.m.touch.assert_awaited_once_with((13, 21), False)
        self.m.prepare_input.assert_not_awaited()

    async def test_preview_has_no_command_queue(self):
        self.e.view_only = True
        for kind in ("down", "key", "up", "copy", "paste", "typing", "reset", "keyboard", "home"):
            self.e.send(kind)
            self.enqueue(kind)
        self.assertFalse(self.queue.pending)
        await asyncio.wait_for(self.queue.run(), 0.25)
        self.m.prepare_input.assert_not_awaited()

    async def test_delayed_qt_callbacks_stay_bound_to_the_original_queue(self):
        self.e.loop = asyncio.get_running_loop()
        self.e.send("key", 41)
        self.e.set_minimized(True)
        self.e.set_minimized(False)
        self.e.change(True, "wifi", "second")
        self.e.running = True
        new_queue = self.e.inputs = InputQueue(self.e, self.m, self.e.generation)
        self.e.send("key", 42)
        await asyncio.sleep(0)
        self.assertFalse(self.queue.pending)
        self.assertEqual([(action, args) for action, args, _ in new_queue.pending], [("key", (42,))])

    async def test_worker_cancellation_settles_queued_command_without_performing_it(self):
        job = Mock()
        self.queue.submit(job)
        self.assertTrue(self.queue.busy)
        self.e.change(False)
        await self.queue.run()
        job.cancel.assert_called_once_with()
        job.session.perform.assert_not_called()
        self.assertFalse(self.queue.busy)

    async def test_input_generation_and_coalescing(self):
        old = self.queue
        self.e.change(True, "usb", "second")
        self.e.running = True
        self.queue = self.e.inputs = InputQueue(self.e, self.m, self.e.generation)
        old.enqueue("key", (41,), time.monotonic())
        self.assertFalse(old.pending or self.queue.pending)
        self.enqueue("down", (12, 12))
        self.enqueue("move", (20, 30))
        self.enqueue("move", (21, 31))
        self.enqueue("up", (25, 32))
        self.assertEqual([ev[0] for ev in self.queue.pending], ["down", "move", "up"])
        self.assertEqual(self.queue.pending[1][1], ((21, 31),))

    async def test_recovery_does_not_replay(self):
        self.m.touch.side_effect = ConnectionError
        self.enqueue("down", (18, 10))
        self.enqueue("up", (18, 10))
        await self.drain()
        self.m.touch.assert_awaited_once()
        self.m.reset_input.assert_awaited_once()
        self.enqueue("reset")
        await self.drain()
        self.assertEqual(self.m.reset_input.await_count, 2)
        self.assertEqual(self.m.touch.await_count, 1)

    async def test_control_center_needs_a_fresh_screen_and_no_active_touch(self):
        self.enqueue("control_center", age=3)
        await self.drain()
        self.m.prepare_input.assert_not_awaited()
        self.m.point = (100, 120)
        self.enqueue("control_center")
        await self.drain()
        self.m.swipe_cover.assert_not_awaited()
        self.m.point = None
        self.enqueue("control_center")
        await self.drain()
        self.m.swipe_cover.assert_awaited_once_with(opening=True, control_center=True)

    async def test_cover_buttons_issue_one_swipe_per_action(self):
        for visible, action in (
            (False, "notifications"),
            (True, "notifications"),
            (True, "home"),
            (True, "switcher"),
        ):
            self.m.cover.visible = visible
            self.enqueue(action)
            await self.drain()
            self.m.prepare_input.assert_awaited_once_with(action)
            self.m.swipe_cover.assert_awaited_once_with(opening=not visible)
            self.m.swipe_cover.reset_mock()
            self.m.prepare_input.reset_mock()
        self.m.home.assert_not_awaited()
        self.m.switcher.assert_not_awaited()

    async def test_home_after_face_id_only_dismisses_on_a_new_request(self):
        m = object.__new__(Mirror)
        m.cover = app_screen()
        m.cover.display({"backlightState": "off"})
        m.cover.update({"lockScreenVisible": True})
        m.cover.display({"backlightState": "activeOn"})
        m.last_input = asyncio.get_running_loop().time()
        m.need_refresh = False
        m.reset_input = AsyncMock()
        m.home = AsyncMock()
        m.key = AsyncMock()
        protection = AsyncMock(side_effect=[True, False])
        drag = AsyncMock(side_effect=lambda *args, **kwargs: m.cover.update({"lockScreenVisible": False}))
        m.s = NS(
            _rsd=NS(get_value=protection),
            _uhs=NS(),
            _touch_service_id=1,
            _display_rotation=0,
            _ensure_hid=AsyncMock(),
            _indigo=NS(drag=drag),
        )
        self.queue.mirror = m
        self.enqueue("home")
        await self.drain()
        drag.assert_not_awaited()
        protection.assert_awaited_once_with(key="PasswordProtected")

        self.enqueue("home")
        self.enqueue("notifications")
        self.enqueue("key", 80)
        await self.drain()
        self.assertEqual(protection.await_count, 2)
        drag.assert_awaited_once()
        self.assertGreater(drag.await_args.args[1], 0.99)
        m.home.assert_not_awaited()
        m.key.assert_not_awaited()
        self.enqueue("key", 81)
        await self.drain()
        m.key.assert_awaited_once_with(81)

    async def test_home_cannot_reach_the_next_app_during_hid_setup(self):
        self.m.cover.update({"lockScreenVisible": True})
        self.m.prepare_input.side_effect = lambda action: self.m.cover.update({"lockScreenVisible": False})
        self.enqueue("home")
        await self.drain()
        self.m.home.assert_not_awaited()
        self.m.swipe_cover.assert_not_awaited()
