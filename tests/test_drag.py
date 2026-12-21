"""Exercise the manual drag queue against a simulated touchscreen and clock."""

import asyncio
import time
import unittest
from itertools import pairwise
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

from iphonedesk.device.link import TOUCHSCREEN_STATE_CONTACT, TOUCHSCREEN_STATE_RELEASE, Mirror, hid
from iphonedesk.engine import Engine
from iphonedesk.inputs import INPUT_TTL, InputQueue
from tests.fixtures import app_screen

START = hid(0.5, 0.5, 0)
END = hid(0.5, 0.5 + 50 / 874, 0)


class DragTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.reports = []
        self.engine = Engine()
        self.engine.enabled = self.engine.running = True
        m = self.mirror = object.__new__(Mirror)
        m.cover = app_screen()
        self.now = time.monotonic()
        m.input_revision = m.cover.revision
        m.prepare_input = AsyncMock()
        m.s = NS(_ensure_hid=AsyncMock(), _uhs=NS(send_touchscreen=self.send), _touch_service_id=1)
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

    async def test_stale_while_waiting_to_move_only_lifts(self):
        self.enqueue("down", START)
        await self.drain()
        self.enqueue("up", END)
        self.now += INPUT_TTL - 0.001
        await self.drain()
        self.assertNotIn(END, [p for _, p, _ in self.reports])
        self.assertEqual(self.reports[-1][0], TOUCHSCREEN_STATE_RELEASE)
