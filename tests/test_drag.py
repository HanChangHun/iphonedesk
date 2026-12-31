"""Exercise the manual drag queue against a simulated touchscreen and clock."""

import asyncio
import time
import unittest
from itertools import pairwise, product
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

from iphonedesk.device.link import TOUCHSCREEN_STATE_CONTACT, TOUCHSCREEN_STATE_RELEASE, Mirror, hid
from iphonedesk.engine import Engine
from iphonedesk.inputs import INPUT_TTL, STILL_TTL, InputQueue
from tests.fixtures import app_screen

START = hid(0.5, 0.5, 0)
END = hid(0.5, 0.5 + 50 / 874, 0)


def home_screen():
    cover = app_screen()
    cover.display({"backlightState": "activeOn"})
    return cover


class DragTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.reports = []
        self.engine = Engine()
        self.engine.enabled = self.engine.running = True
        m = self.mirror = object.__new__(Mirror)
        m.cover = home_screen()
        self.now = time.monotonic()
        m.input_revision = m.cover.revision
        m.prepare_input = AsyncMock()
        m.s = NS(
            _ensure_hid=AsyncMock(),
            _uhs=NS(send_touchscreen=self.send),
            _touch_service_id=1,
            _display_rotation=0,
        )
        self.queue = self.engine.inputs = InputQueue(self.engine, m, self.engine.generation)
        self.enterContext(patch("iphonedesk.inputs.time", monotonic=lambda: self.now))
        self.enterContext(patch("iphonedesk.inputs.asyncio", wraps=asyncio, sleep=self.sleep))

    async def send(self, state, x, y, *, service_id):
        self.reports.append((state, (x, y), self.now))

    async def sleep(self, delay):
        self.now += delay

    def enqueue(self, action, point):
        self.queue.enqueue(action, (point,), self.now)

    async def drain(self):
        while self.queue.pending:
            await self.queue._manual(*self.queue.pending.popleft())

    async def test_50px_drag_with_only_press_and_release_has_spaced_contacts(self):
        self.enqueue("down", START)
        self.enqueue("up", END)
        await self.drain()
        contacts = [p for state, p, _ in self.reports if state == TOUCHSCREEN_STATE_CONTACT]
        self.assertGreaterEqual(len(contacts), 3)
        self.assertEqual((contacts[0], contacts[-1]), (START, END))
        self.assertLess(START[1], contacts[1][1])
        self.assertLess(contacts[1][1], END[1])
        self.assertEqual(self.reports[-1][:2], (TOUCHSCREEN_STATE_RELEASE, END))
        times = [t for _, _, t in self.reports]
        self.assertTrue(all(b - a >= 0.01 for a, b in pairwise(times)))
        self.assertLess(times[-1] - times[0], 0.08)

    async def test_move_out_and_back_while_busy_keeps_one_excursion(self):
        self.enqueue("down", START)
        self.enqueue("move", END)
        for _ in range(250):
            self.enqueue("move", START)
        self.enqueue("up", START)
        self.assertLessEqual(len(self.queue.pending), 4)
        await self.drain()
        self.assertIn(END, [p for _, p, _ in self.reports])
        self.assertEqual(self.reports[-1][:2], (TOUCHSCREEN_STATE_RELEASE, START))

    async def test_click_has_one_contact_and_original_hold(self):
        self.enqueue("down", START)
        self.enqueue("up", START)
        await self.drain()
        self.assertEqual(
            [(state, p) for state, p, _ in self.reports],
            [(TOUCHSCREEN_STATE_CONTACT, START), (TOUCHSCREEN_STATE_RELEASE, START)],
        )
        self.assertAlmostEqual(self.reports[1][2] - self.reports[0][2], 0.055)

    async def test_dense_movement_uses_actual_positions_without_adding_more(self):
        self.enqueue("down", START)
        await self.drain()
        path = [(START[0], START[1] + step * 400) for step in range(1, 12)]
        for point in path:
            self.now += 0.020
            self.enqueue("move", point)
            await self.drain()
        self.enqueue("up", path[-1])
        await self.drain()
        self.assertEqual([p for _, p, _ in self.reports], [START, *path, path[-1]])

    async def test_minimize_and_restore_during_first_sample_only_lifts(self):
        async def minimize(delay):
            self.now += delay
            self.engine.set_minimized(True)
            self.engine.set_minimized(False)

        self.enqueue("down", START)
        self.enqueue("move", END)
        self.enqueue("up", END)
        with patch("iphonedesk.inputs.asyncio.sleep", minimize):
            await self.drain()
        self.assertFalse(self.engine.enabled or self.engine.running)
        self.assertFalse(self.queue.active())
        self.assertEqual(
            [(state, p) for state, p, _ in self.reports],
            [(TOUCHSCREEN_STATE_CONTACT, START), (TOUCHSCREEN_STATE_RELEASE, START)],
        )

    async def test_cover_change_during_drag_releases_last_accepted_point(self):
        async def lock_after_midpoint(delay):
            self.now += delay
            if len(self.reports) == 2:
                self.mirror.cover.update({"lockScreenVisible": True})

        self.enqueue("down", START)
        self.enqueue("move", END)
        self.enqueue("up", END)
        with patch("iphonedesk.inputs.asyncio.sleep", lock_after_midpoint):
            await self.drain()
        self.assertEqual(len(self.reports), 3)
        self.assertNotIn(END, [p for _, p, _ in self.reports])
        self.assertEqual(self.reports[-1][:2], (TOUCHSCREEN_STATE_RELEASE, self.reports[1][1]))

    async def pull(self, change, *, start=(0.2, 0.03), rotation=0):
        """Drag down from start. The iPhone reports a change after the second position."""
        self.now = max(self.now, time.monotonic()) + 1
        self.mirror.s._display_rotation = rotation
        self.mirror.point = None
        self.mirror.input_revision = self.mirror.cover.revision
        self.engine.frame_revision = self.mirror.cover.revision
        self.reports.clear()
        x, y = start
        path = [hid(x, y + step * 0.06, rotation) for step in range(10)]
        self.enqueue("down", path[0])
        await self.drain()
        for step, point in enumerate(path[1:]):
            self.now += 0.02
            self.enqueue("move", point)
            await self.drain()
            if step == 1:
                change(self.mirror.cover)
            elif step == 5:  # A picture of the new screen has arrived.
                self.engine.frame_revision = self.mirror.cover.revision
        self.enqueue("up", path[-1])
        await self.drain()
        self.assertIsNone(self.mirror.point)
        # The first movement also adds a point halfway.
        return path, [p for state, p, _ in self.reports if state == TOUCHSCREEN_STATE_CONTACT and p in path]

    async def test_notification_center_can_be_pulled_down_to_the_end(self):
        results = []
        self.engine.input_result.connect(lambda *args: results.append(args[1:]))

        def opens(cover):
            cover.update({"lockScreenVisible": True})

        def returns(cover):
            cover.update({"lockScreenVisible": True})
            cover.update({"lockScreenVisible": False})

        for change in (opens, returns):
            for rotation in (0, 90, 180, 270):
                self.mirror.cover = home_screen()
                with self.subTest(change=change.__name__, rotation=rotation):
                    path, contacts = await self.pull(change, rotation=rotation)
                    self.assertEqual(contacts, path)
                    self.assertEqual(self.reports[-1][:2], (TOUCHSCREEN_STATE_RELEASE, path[-1]))
        self.assertEqual(results, [])

    async def test_a_picture_on_its_way_does_not_interrupt_a_drag(self):
        results = []
        self.engine.input_result.connect(lambda *args: results.append(args[1:]))
        idle = self.engine.idle_frame = Mock()
        self.engine.frame_time = time.monotonic() - 5  # The screen stood still until the drag began.
        for start, state in product(((0.2, 0.03), (0.5, 0.3)), ("on its way", "late", "stopped")):
            alive = state == "on its way"

            def moves(cover, state=state):
                idle.confirmed.return_value = False
                idle.receiving.return_value = state != "stopped"
                if state == "late":
                    self.engine.still_time -= STILL_TTL

            results.clear()
            idle.confirmed.return_value = idle.receiving.return_value = True
            self.engine.still_time = time.monotonic()
            with self.subTest(start=start, state=state):
                path, contacts = await self.pull(moves, start=start)
                self.assertEqual(contacts, path if alive else path[:3])
                self.assertEqual(bool(results), not alive)
        self.engine.idle_frame = None

    async def test_a_pull_lets_go_when_the_screen_locks_turns_off_or_rotates(self):
        def turns_off(cover):
            cover.display({"backlightState": "off"})

        def locks(cover):
            cover.display({"backlightState": "off"})
            cover.update({"lockScreenVisible": True})
            cover.display({"backlightState": "activeOn"})

        def unknown(cover):
            cover.update({})

        def rotates(cover):
            cover.update({"lockScreenVisible": True})
            self.mirror.s._display_rotation = 90

        # The mouse stands still until the iPhone is open again.
        def locks_and_opens(cover):
            cover.update({"lockScreenVisible": True})
            cover.display({"backlightState": "inactive"})
            cover.display({"backlightState": "activeOn"})
            cover.update({"lockScreenVisible": False})

        def standby(cover):
            cover.update({"lockScreenVisible": True, "standByVisible": True})
            cover.update({"lockScreenVisible": False})

        def monitor_restarts(cover):
            cover.update({})
            cover.update({"lockScreenVisible": False})

        for change in (turns_off, locks, unknown, rotates, locks_and_opens, standby, monitor_restarts):
            self.mirror.cover = home_screen()
            with self.subTest(change=change.__name__):
                path, contacts = await self.pull(change)
                self.assertEqual(contacts, path[:3])
                self.assertEqual(self.reports[-1][:2], (TOUCHSCREEN_STATE_RELEASE, path[2]))

    async def test_only_a_drag_from_the_top_edge_continues_onto_a_cover(self):
        path, contacts = await self.pull(
            lambda cover: cover.update({"lockScreenVisible": True}), start=(0.2, 0.079)
        )
        self.assertEqual(contacts, path)
        for start, rotation in (((0.2, 0.081), 0), ((0.2, 0.3), 0), ((0.03, 0.3), 90), ((0.97, 0.3), 0)):
            self.mirror.cover = home_screen()
            with self.subTest(start=start, rotation=rotation):
                path, contacts = await self.pull(
                    lambda cover: cover.update({"lockScreenVisible": True}), start=start, rotation=rotation
                )
                self.assertEqual(contacts, path[:3])

    async def test_a_pull_needs_a_known_display_state(self):
        # Older developer images send no display events. A lock would look like Notification Center.
        self.mirror.cover = app_screen()
        path, contacts = await self.pull(lambda cover: cover.update({"lockScreenVisible": True}))
        self.assertEqual(contacts, path[:3])

    async def test_a_refused_press_ends_a_pull_whose_mouse_up_was_lost(self):
        await self.refused_press(during_enqueue=True)

    async def test_a_press_that_expires_in_the_queue_ends_the_previous_pull(self):
        await self.refused_press(during_enqueue=False)

    async def refused_press(self, *, during_enqueue):
        self.engine.frame_revision = self.mirror.cover.revision
        self.enqueue("down", hid(0.2, 0.03, 0))
        self.enqueue("move", hid(0.2, 0.12, 0))
        await self.drain()
        if during_enqueue:
            self.mirror.cover.update({"lockScreenVisible": True})
        self.enqueue("down", START)
        if not during_enqueue:
            self.mirror.cover.update({"lockScreenVisible": True})
            await self.drain()
        self.engine.frame_revision = self.mirror.cover.revision
        self.enqueue("move", END)
        self.enqueue("up", END)
        await self.drain()
        self.assertEqual(self.reports[-1][:2], (TOUCHSCREEN_STATE_RELEASE, hid(0.2, 0.12, 0)))
        self.assertNotIn(END, [p for _, p, _ in self.reports])

    async def test_nothing_else_is_sent_while_notification_center_opens(self):
        self.mirror.key = AsyncMock()
        self.engine.frame_revision = self.mirror.cover.revision
        self.enqueue("down", hid(0.2, 0.03, 0))
        await self.drain()
        self.mirror.cover.update({"lockScreenVisible": True})
        self.queue.enqueue("key", (4,), self.now)
        await self.drain()
        self.mirror.key.assert_not_awaited()

    async def test_stale_while_waiting_to_move_only_lifts(self):
        self.enqueue("down", START)
        await self.drain()
        self.enqueue("up", END)
        self.now += INPUT_TTL - 0.001
        await self.drain()
        self.assertNotIn(END, [p for _, p, _ in self.reports])
        self.assertEqual(self.reports[-1][0], TOUCHSCREEN_STATE_RELEASE)
