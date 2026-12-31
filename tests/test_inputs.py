"""Test manual and command input ordering without sending device events."""

import asyncio
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

from iphonedesk.device.link import TOUCHSCREEN_STATE_CONTACT, TOUCHSCREEN_STATE_RELEASE, LinkLost, Mirror, hid
from iphonedesk.device.profile import NotReady
from iphonedesk.engine import Engine
from iphonedesk.inputs import (
    AUTO_RECOVER_COOLDOWN,
    MAX_PENDING,
    RESET_OK,
    SILENT_DROP_GAP,
    STALE_FRAME,
    UNLOCK_PRIME_DELAY,
    InputQueue,
)
from tests.fixtures import app_screen, service_context, stop_task


class QueueTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.e = Engine()
        self.e.enabled = self.e.running = True
        self.m = NS(
            point=None,
            need_refresh=False,
            input_connected=AsyncMock(return_value=True),
            prepare_input=AsyncMock(),
            touch=AsyncMock(),
            key=AsyncMock(),
            reset_input=AsyncMock(),
            transfer=AsyncMock(),
            cover=app_screen(),
            swipe_cover=AsyncMock(),
            home=AsyncMock(),
            switcher=AsyncMock(),
            s=NS(_display_rotation=0),
        )
        self.m.cover.slept = False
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

    def first_frame(self):
        self.e.running = False
        self.m.need_refresh = True
        self.e._publish_frame(self.e.generation, "27", Mock(), object(), self.m.cover.revision, 0)

    async def test_unlock_primes_idle_hid_once_before_first_click(self):
        m = self.lock_screen()
        self.e.loop = Mock()
        m.cover.on_unlock = self.queue.schedule_unlock_prime
        m.cover.update({"lockScreenVisible": False})
        delay, callback = self.e.loop.call_later.call_args.args
        self.assertEqual(delay, UNLOCK_PRIME_DELAY)
        m.reset_input.side_effect = lambda: setattr(m, "need_refresh", False)
        callback()
        await self.drain()
        self.assertFalse(m.cover.slept)
        self.enqueue("down", (10, 20))
        await self.drain()
        m.s._uhs.send_touchscreen.assert_awaited_once()
        m.reset_input.assert_awaited_once()

    async def test_click_before_unlock_timer_refreshes_immediately_and_skips_late_prime(self):
        m = self.lock_screen()
        self.e.loop = Mock()
        m.cover.on_unlock = self.queue.schedule_unlock_prime
        m.cover.update({"lockScreenVisible": False})
        callback = self.e.loop.call_later.call_args.args[1]
        m.reset_input.side_effect = lambda: setattr(m, "need_refresh", False)
        stamp = time.monotonic()
        for action in ("down", "up"):
            await self.queue._manual(action, ((10, 20),), stamp)
        m.reset_input.assert_awaited_once()
        self.assertEqual(m.s._uhs.send_touchscreen.await_count, 2)
        callback()
        self.assertFalse(self.queue.pending)

    async def test_unlock_timer_cancels_on_suspend_and_exit_and_skips_drag(self):
        self.e.loop = Mock()
        self.m.cover.slept = True
        self.queue.schedule_unlock_prime()
        handle = self.e.loop.call_later.return_value
        self.queue.suspend()
        handle.cancel.assert_called_once()
        await self.drain()
        handle.reset_mock()
        self.queue.schedule_unlock_prime()
        self.e.enabled = False
        await self.queue.run()
        handle.cancel.assert_called_once()
        self.e.enabled = True
        self.queue.schedule_unlock_prime()
        self.m.point = (10, 20)
        self.e.loop.call_later.call_args.args[1]()
        self.assertFalse(self.queue.pending)
        self.assertFalse(self.m.need_refresh)

    def touch_sequence(self):
        clock = self.enterContext(patch("iphonedesk.inputs.time"))
        self.enterContext(patch("iphonedesk.inputs.asyncio", wraps=asyncio, sleep=AsyncMock()))
        self.e.loop = Mock()
        self.timer = self.e.loop.call_later
        start = time.monotonic()
        resets = []

        def prepare(action):
            if self.m.need_refresh:
                resets.append(clock.monotonic() - start)
                self.m.need_refresh = False

        def touch(position, down=True):
            self.m.point = position if down else None

        self.m.prepare_input.side_effect = prepare
        self.m.touch.side_effect = touch

        async def tap(offset):
            stamp = clock.monotonic.return_value = start + offset
            for action in ("down", "up"):
                await self.queue._manual(action, ((10, 20),), stamp)

        return tap, resets

    def picture(self, *, different):
        video = Mock()
        video.render.motion.different = different
        self.e._publish_frame(self.e.generation, "27", video, object(), self.m.cover.revision, 0)

    async def check_click(self):
        delay, callback = self.timer.call_args.args
        self.assertEqual(delay, SILENT_DROP_GAP)
        callback()
        await self.drain()

    async def test_missing_input_service_reconnects_after_one_click_without_replaying(self):
        tap, _ = self.touch_sequence()
        self.m.input_connected.return_value = False
        result = Mock()
        self.e.input_result.connect(result)
        await tap(0)
        await self.check_click()
        self.m.input_connected.assert_awaited_once()
        self.m.reset_input.assert_awaited_once()
        result.assert_called_once_with(self.e.generation, "reset", True, RESET_OK)
        self.assertEqual(self.m.touch.await_count, 2)

    async def test_identical_frames_do_not_hide_silent_clicks_or_require_a_third_press(self):
        self.e.loop = asyncio.get_running_loop()
        m = self.lock_screen()
        m.cover = app_screen()
        m.cover.slept = False
        m.s._kb_service_id = None
        checked, reset = asyncio.Event(), asyncio.Event()

        async def connected():
            checked.set()
            return {"connectedServices": [{"_ServiceID": m.s._touch_service_id}]}

        m.s._uhs.list_connected_services = connected
        m.reset_input.side_effect = reset.set
        self.addAsyncCleanup(stop_task, asyncio.create_task(self.queue.run()))
        for done in (checked, reset):
            self.enqueue("down", (10, 20))
            self.enqueue("up", (10, 20))
            await asyncio.sleep(0.1)
            self.picture(different=False)
            await asyncio.wait_for(done.wait(), 2)
        m.reset_input.assert_awaited_once()
        self.assertEqual(m.s._uhs.send_touchscreen.await_count, 4)
        self.assertFalse(m.need_refresh)

    async def test_sustained_fast_clicks_recover_once_then_observe_cooldown(self):
        tap, _ = self.touch_sequence()
        for offset in (0, 0.2, 0.4, 0.6):
            await tap(offset)
        await self.check_click()
        self.m.reset_input.assert_awaited_once()
        self.timer.reset_mock()
        await tap(1.2)
        await tap(1.8)
        self.timer.assert_not_called()

    async def test_single_blank_click_only_checks_input_and_motion_cancels_recovery(self):
        tap, _ = self.touch_sequence()
        await tap(0)
        await self.check_click()
        self.m.input_connected.assert_awaited_once()
        self.m.reset_input.assert_not_awaited()
        await tap(0.6)
        self.picture(different=True)
        self.timer.return_value.cancel.assert_called_once()
        await self.check_click()
        self.m.reset_input.assert_not_awaited()

    async def test_late_service_check_cannot_reset_after_the_screen_or_share_changes(self):
        tap, _ = self.touch_sequence()
        for change in ("motion", "rotation", "lock", "stale", "pause", "view_only", "disconnect"):
            with self.subTest(change=change):
                self.e.running = self.e.enabled = True
                self.e.view_only = self.e.paused = False
                self.e.frame_time = self.e.input_cutoff = 0
                self.m.cover = app_screen()
                self.m.cover.slept = False
                self.e.frame_revision = self.m.cover.revision

                def missing(change=change):
                    if change == "motion":
                        self.picture(different=True)
                    elif change == "rotation":
                        self.m.s._display_rotation = 90
                    elif change == "lock":
                        self.m.cover.update({"lockScreenVisible": True})
                    elif change == "stale":
                        self.e.frame_time = time.monotonic() - 3
                    elif change == "pause":
                        self.e.pause_video(self.e.generation)
                    elif change == "view_only":
                        self.e.view_only = True
                    else:
                        self.e.change(False)
                    return False

                self.m.input_connected = AsyncMock(side_effect=missing)
                await tap(1)
                await self.check_click()
                self.m.input_connected.assert_awaited_once()
                self.m.reset_input.assert_not_awaited()

    async def test_drag_does_not_schedule_a_click_check(self):
        tap, _ = self.touch_sequence()
        await tap(0)
        stamp = time.monotonic()
        await self.queue._manual("down", ((10, 20),), stamp)
        await self.queue._manual("up", ((4000, 20),), stamp)
        self.timer.assert_called_once()
        self.timer.return_value.cancel.assert_called_once()
        self.assertIsNone(self.queue._touch_handle)

    async def test_silent_touches_refresh_before_third_tap_and_respect_cooldown(self):
        tap, resets = self.touch_sequence()
        for offset in (0, 0.5, 1, 1.5, 2, 3):
            await tap(offset)
        self.assertEqual(resets, [1])
        await tap(1 + AUTO_RECOVER_COOLDOWN)
        self.assertEqual(resets, [1, 1 + AUTO_RECOVER_COOLDOWN])
        self.assertEqual(self.m.touch.await_count, 14)

    async def test_rapid_taps_screen_changes_and_long_gaps_do_not_trigger_refresh(self):
        tap, resets = self.touch_sequence()
        for offset in (0, 0.1, 0.2, 0.3, 1):
            await tap(offset)
        self.assertEqual(self.queue._unresponsive_touches, 1)
        for offset in (2, 3, 4):
            self.picture(different=True)
            await tap(offset)
            self.assertEqual(self.queue._unresponsive_touches, 0)
        for offset in (5, 16, 17):
            await tap(offset)
        self.assertFalse(resets)

    async def test_first_frame_starts_hid_before_click_and_keeps_video_moving(self):
        point = (10, 20)

        async def reset():
            self.assertEqual(self.e.received, 1)
            self.enqueue("down", point)
            self.enqueue("up", point)
            self.e._publish_frame(self.e.generation, "27", Mock(), object(), self.m.cover.revision, 0)
            await asyncio.sleep(0)
            self.m.touch.assert_not_awaited()
            self.m.need_refresh = False

        def touch(position, down=True):
            self.m.point = position if down else None

        self.m.reset_input.side_effect = reset
        self.m.touch.side_effect = touch
        self.first_frame()
        await self.drain()
        self.assertEqual(self.e.received, 2)
        self.assertFalse(self.m.need_refresh)
        self.m.reset_input.assert_awaited_once()
        self.assertEqual([c.args for c in self.m.touch.await_args_list], [(point,), (point, False)])

    async def test_failed_early_reset_leaves_first_action_for_normal_preparation(self):
        self.m.reset_input.side_effect = TimeoutError()
        self.first_frame()
        self.enqueue("key", 81)
        await self.drain()
        self.assertTrue(self.m.need_refresh)
        self.m.reset_input.assert_awaited_once()
        self.m.prepare_input.assert_awaited_once_with("key")
        self.m.key.assert_awaited_once_with(81)

    async def test_f5_during_early_reset_shares_the_result(self):
        self.m.reset_input.side_effect = lambda: self.enqueue("reset")
        result = Mock()
        self.e.input_result.connect(result)
        self.first_frame()
        await self.drain()
        self.m.reset_input.assert_awaited_once()
        result.assert_called_once()
        self.assertEqual(result.call_args.args[:3], (self.e.generation, "reset", True))

    async def test_disconnect_during_early_reset_cancels_first_touch(self):
        self.m.reset_input.side_effect = lambda: self.e.change(False)
        self.first_frame()
        self.enqueue("down", (10, 20))
        await self.drain()
        self.m.reset_input.assert_awaited_once()
        self.m.touch.assert_not_awaited()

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

    async def test_new_picture_cannot_revive_input_queued_during_a_video_gap(self):
        results = []
        self.m.gesture = AsyncMock()
        self.m.paste = AsyncMock()
        self.e.input_result.connect(lambda _, action, ok, message: results.append((action, ok, message)))

        def reset():
            # The picture is stale, but the stream has not paused yet. It recovers before dequeue.
            self.e.frame_time = self.e.still_time = time.monotonic() - 2
            self.enqueue("down", (20, 30))
            self.enqueue("up", (20, 30))
            self.enqueue("key", 80)
            self.enqueue("scroll", [(1, 2, 3, 4)], 0.1)
            self.enqueue("typing", "draft")
            self.enqueue("paste", "text")
            self.e.frame_time = time.monotonic()
            self.enqueue("key", 81)

        self.m.reset_input.side_effect = reset
        self.enqueue("reset")
        await self.drain()
        self.m.touch.assert_not_awaited()
        self.m.prepare_input.assert_awaited_once_with("key")
        self.m.key.assert_awaited_once_with(81)
        self.assertEqual(
            [action for action, ok, message in results if not ok and message == STALE_FRAME],
            ["down", "key", "scroll", "typing", "paste"],
        )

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

    async def test_refused_press_on_full_queue_still_resets_the_previous_contact_after_resume(self):
        self.e.input_cutoff = time.monotonic() - 5
        self.m.point = (10, 20)
        self.m.reset_input.side_effect = lambda: setattr(self.m, "point", None)
        for _ in range(MAX_PENDING):
            self.enqueue("key", 80)
        self.e.frame_time = time.monotonic() - 2
        self.enqueue("down", (20, 30))
        self.e.frame_time = time.monotonic()
        self.enqueue("move", (40, 50))
        await self.drain()
        self.m.reset_input.assert_awaited_once()
        self.m.key.assert_not_awaited()
        self.m.touch.assert_not_awaited()

    async def test_failure_drops_queued_commands(self):
        self.m.key.side_effect = OSError()
        self.enqueue("key", 42)
        self.enqueue("key", 40)
        self.enqueue("typing", "draft")
        await self.drain()
        self.m.reset_input.assert_awaited_once()
        self.m.key.assert_awaited_once_with(42)
        self.m.transfer.assert_not_awaited()

    async def test_failed_lift_off_after_a_refused_drag_uses_the_normal_recovery(self):
        for lost in (ConnectionResetError, TimeoutError):
            for reset, error in ((None, None), (ConnectionResetError, LinkLost)):
                with self.subTest(lost=lost, reset=reset):
                    self.m.point = (30, 30)
                    self.m.touch = AsyncMock(side_effect=[NotReady("changed"), lost])
                    self.m.reset_input = AsyncMock(side_effect=reset)
                    self.enqueue("move", (40, 40))
                    if error:
                        with self.assertRaises(error):
                            await self.drain()
                    else:
                        await self.drain()
                    self.m.touch.assert_awaited_with((30, 30), False)
                    self.m.reset_input.assert_awaited_once()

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
            home = action in ("home", "switcher")
            self.m.prepare_input.assert_awaited_once_with("cover_home" if home else action)
            self.m.swipe_cover.assert_awaited_once_with(opening=not visible)
            self.m.swipe_cover.reset_mock()
            self.m.prepare_input.reset_mock()
        self.m.home.assert_not_awaited()
        self.m.switcher.assert_not_awaited()

    def lock_screen(self):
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
        m.s = NS(
            _rsd=NS(get_value=AsyncMock(return_value=True)),
            _uhs=NS(send_touchscreen=AsyncMock(), multi_drag=AsyncMock()),
            _touch_service_id=1,
            _display_id=1,
            _display_rotation=0,
            _ensure_hid=AsyncMock(),
            _indigo=NS(drag=AsyncMock(), send_button=AsyncMock()),
        )
        self.queue.mirror = m
        return m

    async def test_locked_wheel_uses_only_direction_on_each_display_rotation(self):
        m = self.lock_screen()
        send = m.s._uhs.send_touchscreen
        self.enterContext(patch("iphonedesk.device.link.asyncio", wraps=asyncio, sleep=AsyncMock()))
        for rotation in (0, 90, 180, 270):
            m.s._display_rotation = rotation
            for raw, fixed in (
                (((0.77, 0.44), (0.77, 0.65)), ((0.09, 0.49), (0.09, 0.76))),
                (((0.19, 0.71), (0.81, 0.71)), ((0.065, 0.37), (0.935, 0.37))),
            ):
                for direction in (1, -1):
                    with self.subTest(rotation=rotation, raw=raw, direction=direction):
                        path = tuple(v for p in raw[::direction] for v in hid(*p, rotation))
                        start, end = (hid(*p, rotation) for p in fixed[::direction])
                        self.enqueue("scroll", [path], 0.16)
                        await self.drain()
                        reports = [c.args for c in send.await_args_list]
                        self.assertGreater(len(reports), 3)
                        self.assertEqual(reports[0], (TOUCHSCREEN_STATE_CONTACT, *start))
                        self.assertEqual(reports[-2], (TOUCHSCREEN_STATE_CONTACT, *end))
                        self.assertEqual(reports[-1], (TOUCHSCREEN_STATE_RELEASE, *end))
                        send.reset_mock()
        m.s._uhs.multi_drag.assert_not_awaited()
        m.reset_input.assert_not_awaited()

    async def test_reverse_locked_scroll_requires_a_matching_widget_swipe(self):
        m = self.lock_screen()
        send = m.s._uhs.send_touchscreen
        self.enterContext(patch("iphonedesk.device.link.asyncio", wraps=asyncio, sleep=AsyncMock()))
        for right, permitted in ((False, False), (True, True), (False, True), (False, False)):
            path = (100, 200, 300, 200) if right else (300, 200, 100, 200)
            self.enqueue("scroll", [path], 0.16)
            await self.drain()
            self.assertEqual(send.await_count > 0, permitted)
            send.reset_mock()

    async def test_locked_wheel_releases_contact_on_rotation_or_cover_change(self):
        for change in ("rotation", "cover"):
            with self.subTest(change=change):
                m = self.lock_screen()
                send = m.s._uhs.send_touchscreen

                def interrupt(m=m, change=change):
                    if m.point is None:
                        return
                    if change == "rotation":
                        m.s._display_rotation = 90
                    else:
                        m.cover.update({"lockScreenVisible": False})

                m.s._ensure_hid.side_effect = interrupt
                self.enqueue("scroll", [(100, 200, 100, 300)], 0.16)
                await self.drain()
                self.assertEqual(send.await_count, 2)
                first, last = (c.args for c in send.await_args_list)
                self.assertEqual(first[0], TOUCHSCREEN_STATE_CONTACT)
                self.assertEqual(last, (TOUCHSCREEN_STATE_RELEASE, *first[1:]))
                self.assertIsNone(m.point)
                m.reset_input.assert_not_awaited()

    async def test_locked_cover_rejects_keys_pinch_free_gestures_and_unverified_wheel(self):
        m = self.lock_screen()
        path = (100, 200, 100, 300)
        self.enqueue("key", 80)
        self.enqueue("gesture", [path], 0.23)
        self.enqueue("scroll", [path, path], 0.22)
        await self.drain()
        self.enqueue("scroll", [(100, 200, 300, 400)], 0.16)
        await self.drain()
        m.s._rsd.get_value.return_value = None
        self.enqueue("scroll", [path], 0.16)
        await self.drain()
        m.s._rsd.get_value.return_value = True
        m.cover.display({"backlightState": "off"})
        self.enqueue("scroll", [path], 0.16)
        await self.drain()
        m.key.assert_not_awaited()
        m.s._uhs.multi_drag.assert_not_awaited()
        m.s._uhs.send_touchscreen.assert_not_awaited()
        m.reset_input.assert_not_awaited()

    async def test_manual_click_before_and_after_face_id_and_after_relock(self):
        m = self.lock_screen()
        results = []
        self.e.input_result.connect(lambda *args: results.append(args))
        m.s._rsd.get_value.side_effect = [True, False, True]
        points = ((10, 20), (30, 40), (50, 60))
        for point in points:
            self.enqueue("down", point)
            self.enqueue("up", point)
            await self.drain()
        self.assertFalse(results)
        self.assertTrue(m.cover.visible)
        self.assertEqual(m.s._rsd.get_value.await_count, 3)
        self.assertEqual(
            [c.args for c in m.s._uhs.send_touchscreen.await_args_list],
            [(state, *p) for p in points for state in (TOUCHSCREEN_STATE_CONTACT, TOUCHSCREEN_STATE_RELEASE)],
        )
        m.s._indigo.drag.assert_not_awaited()
        m.reset_input.assert_not_awaited()

    async def test_locked_drag_follows_mouse_and_releases_at_destination(self):
        m = self.lock_screen()
        start, middle, end = hid(0.76, 0.63), hid(0.58, 0.61), hid(0.24, 0.57)
        self.enqueue("down", start)
        self.enqueue("move", middle)
        self.enqueue("up", end)
        await self.drain()
        reports = [c.args for c in m.s._uhs.send_touchscreen.await_args_list]
        self.assertEqual(reports[0], (TOUCHSCREEN_STATE_CONTACT, *start))
        self.assertIn((TOUCHSCREEN_STATE_CONTACT, *middle), reports)
        self.assertEqual(reports[-2], (TOUCHSCREEN_STATE_CONTACT, *end))
        self.assertEqual(reports[-1], (TOUCHSCREEN_STATE_RELEASE, *end))
        self.assertIsNone(m.point)
        m.s._rsd.get_value.assert_awaited_once_with(key="PasswordProtected")
        m.s._uhs.multi_drag.assert_not_awaited()

    async def test_locked_drag_cannot_move_onto_a_changed_screen(self):
        for change in ("rotation", "dismiss", "sleep"):
            with self.subTest(change=change):
                m = self.lock_screen()
                self.enqueue("down", (100, 200))
                await self.drain()
                if change == "rotation":
                    m.s._display_rotation = 90
                elif change == "dismiss":
                    m.cover.update({"lockScreenVisible": False})
                    # An intervening action may have refreshed the mirror's state.
                    m.input_revision = m.cover.revision
                else:
                    m.cover.display({"backlightState": "off"})
                self.enqueue("move", (5000, 6000))
                self.enqueue("up", (7000, 8000))
                await self.drain()
                self.assertEqual(
                    [c.args for c in m.s._uhs.send_touchscreen.await_args_list],
                    [(TOUCHSCREEN_STATE_CONTACT, 100, 200), (TOUCHSCREEN_STATE_RELEASE, 100, 200)],
                )

    async def test_cover_click_requires_current_video_and_known_lock_state(self):
        m = self.lock_screen()
        m.s._rsd.get_value.side_effect = [None, TimeoutError(), "false"]
        for _ in range(3):
            self.enqueue("down", (10, 20))
            self.enqueue("up", (10, 20))
            await self.drain()
        self.e.frame_time = time.monotonic() - 3
        self.enqueue("down", (30, 40))
        self.enqueue("up", (30, 40))
        await self.drain()
        self.assertEqual(m.s._rsd.get_value.await_count, 3)
        m.s._uhs.send_touchscreen.assert_not_awaited()
        m.reset_input.assert_not_awaited()

    async def test_side_buttons_on_lock_screen_and_notification_center_never_swipe_or_type(self):
        ctx, info = service_context()
        self.enterContext(patch("iphonedesk.device.link.DeviceInfoService", return_value=ctx))
        info.get_display_info.return_value = {"displays": [{"displayId": 1, "backlightState": "activeOn"}]}
        m = self.lock_screen()
        results = Mock()
        self.e.input_result.connect(results)
        m.s._rsd.get_value.side_effect = [True, True, False, False, True]
        for action in ("volume_up", "volume_down", "volume_down", "volume_up", "lock", "lock"):
            self.enqueue(action)
        await self.drain()
        self.assertEqual(
            [event.args for event in m.s._indigo.send_button.await_args_list],
            [(12, code, state) for code in (0xE9, 0xEA, 0xEA, 0xE9, 0x30) for state in (1, 2)],
        )
        self.assertEqual(m.s._rsd.get_value.await_count, 5)
        info.get_display_info.assert_awaited_once()
        results.assert_not_called()
        m.s._indigo.drag.assert_not_awaited()
        m.key.assert_not_awaited()
        m.reset_input.assert_not_awaited()
        m.cover.display({"backlightState": "off"})
        self.enqueue("wake")
        await self.drain()
        info.get_display_info.assert_awaited_once()

    async def test_lock_rechecks_the_active_panel_before_toggling_power(self):
        ctx, info = service_context()
        self.enterContext(patch("iphonedesk.device.link.DeviceInfoService", return_value=ctx))
        for panel in (None, "inactiveOn", "off", "alwaysOn", "unknown"):
            with self.subTest(panel=panel):
                m = self.lock_screen()
                self.queue.last_power = float("-inf")
                displays = [{"displayId": 2, "external": True, "backlightState": "activeOn"}]
                if panel:
                    displays.append({"displayId": 1, "backlightState": panel})
                info.get_display_info.return_value = {"displays": displays}
                self.enqueue("lock")
                await self.drain()
                m.s._indigo.send_button.assert_not_awaited()
                m.reset_input.assert_not_awaited()

    async def test_lock_never_toggles_after_a_failed_check_or_changed_display(self):
        ctx, info = service_context()
        self.enterContext(patch("iphonedesk.device.link.DeviceInfoService", return_value=ctx))
        m = self.lock_screen()

        async def changed():
            m.cover.display({"backlightState": "off"})
            m.cover.display({"backlightState": "activeOn"})
            return {"displays": [{"displayId": 1, "backlightState": "activeOn"}]}

        for result in (TimeoutError(), changed):
            self.queue.last_power = float("-inf")
            info.get_display_info.side_effect = result
            self.enqueue("lock")
            await self.drain()
        self.assertEqual(info.get_display_info.await_count, 2)
        m.s._indigo.send_button.assert_not_awaited()
        m.reset_input.assert_not_awaited()

    async def test_manual_home_requests_authentication_without_replay_or_a_home_key(self):
        m = self.lock_screen()
        protection = m.s._rsd.get_value
        protection.side_effect = [True, False]
        drag = m.s._indigo.drag
        self.enqueue("home")
        await self.drain()
        drag.assert_awaited_once()
        self.assertGreater(drag.await_args.args[1], 0.99)
        self.assertLess(drag.await_args.args[3], 0.5)
        self.assertTrue(m.cover.visible)
        self.enqueue("key", 79)
        await self.drain()
        m.key.assert_not_awaited()
        m.home.assert_not_awaited()
        protection.assert_awaited_once_with(key="PasswordProtected")

        drag.reset_mock()
        drag.side_effect = lambda *args, **kwargs: m.cover.update({"lockScreenVisible": False})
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
