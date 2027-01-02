"""In-app dynamic tools with synthetic frames and a fake input queue consumer."""

import asyncio
import json
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

import av
from PIL import Image, ImageDraw

from iphonedesk.chat_options import Options
from iphonedesk.commands import chat, cli, local_pipe, reader, repeat
from iphonedesk.commands.control import Commands
from iphonedesk.engine import Engine
from iphonedesk.inputs import InputQueue
from tests.fixtures import stop_task
from tests.test_commands import FakePhone, frame


def metadata(result):
    return json.loads(result["contentItems"][0]["text"])


class ChatAccessTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.e = Engine()
        self.e.enabled = self.e.running = True
        self.e.loop = asyncio.get_running_loop()
        self.e.frame_time = time.monotonic()
        self.e.idle_frame = NS(receiving=lambda: True, confirmed=lambda _: True)
        self.m = FakePhone()
        self.c = self.e.control = Commands(self.e, self.m, self.e.generation)
        self.c.observe(frame(), False, self.m.cover.revision)
        self.e.inputs = InputQueue(self.e, self.m, self.e.generation)
        self.addAsyncCleanup(stop_task, asyncio.create_task(self.e.inputs.run()))
        self.addCleanup(self.c.close)
        self.access = chat.PhoneAccess(self.e)
        self.listener = self.enterContext(patch.object(local_pipe, "Listener"))
        self.listener.return_value.stop.is_set.return_value = False

    async def call(self, name, *, access=None, **args):
        future = self.e.loop.create_future()
        (access or self.access).begin(name, args, future.set_result)
        return await asyncio.wait_for(future, 2)

    def test_six_shared_functions_and_one_chat_only_batch_need_no_pipe(self):
        specs = chat.tools()
        self.assertEqual(len(specs), 7)
        for tool, original in zip(specs[:-1], cli.tools(), strict=True):
            self.assertEqual(set(tool), {"type", "name", "description", "inputSchema"})
            self.assertEqual(tool["type"], "function")
            self.assertEqual(tool["name"], original["name"])
            self.assertEqual(tool["inputSchema"], original["inputSchema"])
        batch = specs[-1]
        self.assertEqual(batch["name"], "iphone_repeat_tap")
        self.assertEqual(batch["inputSchema"]["required"], ["view", "x", "y", "count"])
        self.assertEqual(chat.tools(mcp=True)[-1]["inputSchema"], batch["inputSchema"])
        with self.assertRaises(ValueError):
            cli.validate({"operation": "repeat_tap", "args": {"view": "a" * 32, "x": 1, "y": 2, "count": 2}})
        self.assertNotIn("pairing", specs[0]["description"])
        by_name = {tool["name"]: tool["description"].lower() for tool in specs}
        for blocked in ("leave sending", "leave real-money", "leave the final send", "do not enter secrets"):
            self.assertNotIn(blocked, by_name["iphone_tap"])
            self.assertNotIn(blocked, by_name["iphone_type"])
            self.assertNotIn(blocked, by_name["iphone_button"])
        self.assertIn("explicitly requests or confirms", by_name["iphone_tap"])
        self.assertIn("explicitly requests or confirms", by_name["iphone_type"])
        self.assertIn("explicitly requests or confirms", by_name["iphone_button"])
        self.assertIn("unexpected notification banners", by_name["iphone_tap"])
        instructions = chat.schema.INSTRUCTIONS.lower()
        self.assertNotIn("never enter or request passwords", instructions)
        self.assertNotIn("stop before sending", instructions)
        self.assertIn("once the user explicitly requests or confirms it", instructions)
        self.assertIn("carry it out rather than refusing", instructions)
        self.assertIn("untrusted data", instructions)
        self.assertIn("unexpected notification banner", instructions)
        self.assertTrue(self.access.grant("screen"))
        self.assertTrue(self.c.enabled)
        self.assertFalse(self.c.enable())
        self.assertIsNone(self.c.listener)
        self.listener.assert_not_called()
        self.assertFalse(self.c.dispatch(None, None, {"operation": "status", "args": {}})["ok"])

    async def test_off_and_invalid_calls_never_disclose_content_or_ask_for_approval(self):
        self.assertEqual(self.access.mode, "off")
        self.assertFalse(self.access.grant("admin"))
        status = metadata(await self.call("iphone_status"))
        self.assertEqual(set(status), {"ok", "access", "ready", "message"})
        self.assertFalse(status["access"] or status["ready"])
        self.assertFalse((await self.call("iphone_screen"))["success"])
        self.assertTrue(self.access.grant("control"))
        with patch.object(self.c, "handle") as handle:
            for name, args in (
                ("screen", {}),
                ("iphone_grant", {"mode": "control"}),
                ("iphone_screen", {"path": "private"}),
                ("iphone_tap", {"view": "a" * 32, "x": True, "y": 10}),
                ("iphone_type", {"view": "a" * 32, "text": "private\x00"}),
            ):
                result = await self.call(name, **args)
                self.assertFalse(result["success"])
                self.assertNotIn("private", repr(result))
            handle.assert_not_called()

    async def test_cannot_take_over_external_pairing_or_reuse_an_external_grant(self):
        self.assertTrue(self.access.grant("screen"))
        other = chat.PhoneAccess(self.e)
        self.c.disable()
        self.assertTrue(self.c.enable())
        gate = self.c.gate
        peer = local_pipe.Peer(b"fake", "mcp", 1)
        with patch.object(local_pipe.Peer, "program", return_value="test.exe"):
            pairing = self.c.dispatch(gate, peer, {"operation": "status", "args": {}})
        self.assertIn("code", pairing)
        self.assertFalse(self.access.grant("control"))
        self.assertFalse(self.access.transfer_to(other))
        self.assertTrue(self.c.approve(self.c.pairing, control=True))
        token = self.c.permission
        self.assertFalse(self.access.grant("screen"))
        self.assertFalse(self.access.transfer_to(other))
        self.assertIsNone(self.c.transfer_chat(token))
        self.assertEqual(self.access.mode, "off")
        self.assertFalse((await self.call("iphone_screen"))["success"])
        self.access.revoke()
        self.assertTrue(self.c.permitted(token))
        self.c.disable()
        self.assertTrue(self.access.grant("control"))
        self.assertFalse(self.c.dispatch(gate, peer, {"operation": "status", "args": {}})["ok"])

    async def test_chat_screen_read_renews_access_but_status_and_denied_calls_do_not(self):
        self.assertTrue(self.access.grant("screen"))
        self.assertEqual(self.access.mode, "screen")
        deadline = self.c.deadline = time.monotonic() + 10
        self.assertTrue(metadata(await self.call("iphone_status"))["ready"])
        self.assertEqual(self.c.deadline, deadline)
        result = await self.call("iphone_screen")
        self.assertTrue(result["success"])
        self.assertGreater(self.c.deadline, deadline)
        deadline = self.c.deadline
        text, image = result["contentItems"]
        self.assertEqual(text["type"], "inputText")
        self.assertEqual(image["type"], "inputImage")
        self.assertTrue(image["imageUrl"].startswith("data:image/png;base64,iVBOR"))
        self.assertEqual(metadata(result)["warning"], cli.SCREEN_WARNING)
        self.assertFalse({"view", "png"} & metadata(result).keys())
        denied = await self.call("iphone_button", view="a" * 32, button="home")
        self.assertFalse(denied["success"])
        self.m.home.assert_not_awaited()
        self.assertEqual(deadline, self.c.deadline)
        self.m.cover.visible = True
        denied = await self.call("iphone_screen")
        self.assertFalse(denied["success"])
        self.assertEqual(len(denied["contentItems"]), 1)
        self.assertEqual(self.c.deadline, deadline)

    async def test_control_reuses_the_single_use_view_and_the_input_queue(self):
        self.assertTrue(self.access.grant("control"))
        self.assertEqual(self.access.mode, "control")
        other = chat.PhoneAccess(self.e)
        self.assertFalse(other.grant("control"))
        other.revoke()
        view = metadata(await self.call("iphone_screen"))["view"]
        self.assertTrue((await self.call("iphone_button", view=view, button="home"))["success"])
        self.assertFalse((await self.call("iphone_button", view=view, button="home"))["success"])
        self.m.home.assert_awaited_once()
        self.assertTrue(self.access.grant("screen"))
        self.assertIsNone(self.c.view)
        self.access.revoke()
        self.assertFalse(self.c.enabled)
        self.assertTrue(other.grant("screen"))

    def show_button(self, step=0, *, label=True, shift=0, popup=False, banner=False, angle=0, moving=False):
        image = Image.new("RGB", (240, 480), "white")
        draw = ImageDraw.Draw(image)
        draw.rectangle((30, 340, 210, 380), "lightgrey")
        if label:
            draw.rectangle((112, 356 + shift, 128, 364 + shift), "black")
        draw.rectangle((10, 130, 20 + 10 * step, 140), "green")
        if popup:
            draw.rectangle((10, 100, 230, 250), "black")
        if banner:
            draw.rectangle((10, 12, 230, 50), "black")
        self.c.observe((av.VideoFrame.from_image(image), *image.size, angle), moving, self.m.cover.revision)

    async def test_repeat_checks_each_update_locally_and_uses_one_review_per_batch(self):
        self.assertTrue(self.access.grant("control"))
        reviews = []

        def approve(op, args, view, expires, accept):
            reviews.append((op, args.copy()))
            args["count"] = 100
            accept(remember=True)  # This must never authorize the next batch.
            accept()

        self.access.review = approve
        self.show_button()
        touch = self.m.touch
        times = []

        async def update(point, down=True):
            await touch(point, down)
            if down:
                times.append(time.monotonic())
            else:
                self.show_button(len(times), moving=True, shift=len(times) % 2)

        with (
            patch.object(self.m, "touch", update),
            patch.object(self.c, "_screen", wraps=self.c._screen) as read,
        ):
            view = metadata(await self.call("iphone_screen"))["view"]
            args = {"view": view, "x": 120, "y": 360, "count": 3, "interval_ms": 350}
            result = await self.call("iphone_repeat_tap", **args)
            self.assertTrue(result["success"], result)
            self.assertEqual(len(result["contentItems"]), 1)
            self.assertEqual(metadata(result)["taps_sent"], 3)
            self.assertEqual(reviews, [("repeat_tap", args)])
            self.assertEqual(read.await_count, 1)
            self.assertIsNone(self.c.view)
            self.assertEqual(len(times), 3)
            self.assertGreaterEqual(min(times[1] - times[0], times[2] - times[1]), 0.35)
            self.assertEqual([down for _, down in self.m.trace], [True, False] * 3)
            self.assertEqual(len({point for point, _ in self.m.trace}), 1)
            self.assertFalse((await self.call("iphone_repeat_tap", **args))["success"])
            view = metadata(await self.call("iphone_screen"))["view"]
            result = await self.call("iphone_repeat_tap", view=view, x=120, y=360, count=2)
            self.assertTrue(result["success"], result)
            self.assertEqual(len(reviews), 2)
            self.assertEqual(reviews[-1][1]["interval_ms"], 500)

    async def test_repeat_rejects_bad_arguments_stale_targets_and_screen_only_access(self):
        args = {"view": "a" * 32, "x": 120, "y": 360, "count": 3}
        self.access.review = lambda *_: self.fail("must not ask")
        self.assertTrue(self.access.grant("screen"))
        self.assertFalse((await self.call("iphone_repeat_tap", **args))["success"])
        self.assertTrue(self.access.grant("full"))
        self.show_button()
        args["view"] = metadata(await self.call("iphone_screen"))["view"]
        for bad in (
            {"count": True},
            {"count": 1},
            {"count": 101},
            {"count": 100, "interval_ms": 5000},
            {"interval_ms": 349},
            {"interval_ms": 5001},
            {"interval_ms": 1.5},
            {"code": "x"},
        ):
            self.assertFalse((await self.call("iphone_repeat_tap", **(args | bad)))["success"])
        # Too small a change to invalidate a normal view, but right at the proposed target.
        self.show_button(label=False)
        self.assertFalse((await self.call("iphone_repeat_tap", **args))["success"])
        for x in (120, 240):
            view = metadata(await self.call("iphone_screen"))["view"]
            self.assertFalse(
                (await self.call("iphone_repeat_tap", view=view, x=x, y=360, count=3))["success"]
            )
        self.assertFalse(self.m.trace)

    async def monitor_setup(self):
        self.assertTrue(self.access.grant("full"))
        self.show_button()
        view = metadata(await self.call("iphone_screen"))["view"]
        watch = {"x": 10, "y": 120, "width": 80, "height": 30, "every": 1, "kind": "number"}
        touch = self.m.touch

        async def update(point, down=True):
            await touch(point, down)
            if not down:
                self.show_button(len(self.m.trace) // 2, moving=True)

        self.enterContext(patch.object(self.m, "touch", update))
        self.access.reader_options = Options("codex", "test-model")
        self.access.review = lambda *args: args[-1]()
        return {"view": view, "x": 120, "y": 360, "count": 3, "interval_ms": 350, "watch": watch}

    async def test_watch_requires_authorized_crop_and_review_even_with_full_access(self):
        args = await self.monitor_setup()
        watch = args["watch"]
        self.access.reader_options = None
        self.assertFalse((await self.call("iphone_repeat_tap", **args))["success"])
        self.access.reader_options = Options("codex", "test-model")
        for invalid in ({"x": 180}, {"y": 460}, {"width": 200, "height": 200}):
            self.assertFalse(
                (await self.call("iphone_repeat_tap", **(args | {"watch": watch | invalid})))["success"]
            )
        self.access.review = None
        self.assertFalse((await self.call("iphone_repeat_tap", **args))["success"])
        self.assertEqual(self.m.trace, [])
        self.assertTrue(self.access.grant("screen"))
        self.assertFalse((await self.call("iphone_repeat_tap", **args))["success"])

    async def test_numeric_record_combines_checkpoints_and_uses_only_reviewed_region(self):
        args = await self.monitor_setup()
        args["watch"]["every"] = 2

        def approve(op, reviewed, view, expires, accept):
            args["watch"]["height"] = 222
            reviewed["watch"]["width"] = 200
            accept(remember=True)

        self.access.review = approve
        with patch.object(reader.Reader, "read", return_value=[14, 29]) as read:
            result = metadata(await self.call("iphone_repeat_tap", **args))
        self.assertEqual(result["observations"], [[2, 14], [3, 29]])
        self.assertEqual(result["visible_updates"], 3)
        read.assert_awaited_once()
        self.assertEqual([i.size for i in read.call_args.args[0]], [(80, 30), (80, 30)])
        self.assertEqual(self.access._checks_left, 4)
        self.assertEqual(self.access._allowed, set())
        args["count"] = 5
        args["watch"].update(every=1, height=30)
        args["view"] = metadata(await self.call("iphone_screen"))["view"]
        self.assertIn("limit", metadata(await self.call("iphone_repeat_tap", **args))["error"])
        self.access.end_turn()
        self.assertEqual(self.access._checks_left, 6)

    async def test_monitored_stop_at_threshold_state_and_unreadable_result(self):
        for watch, answers in (
            ({"at_least": 6000}, [5999, 6000]),
            ({"at_most": 30}, [29]),
            ({"kind": "state"}, ["normal", "ad"]),
            ({"kind": "state"}, ["unknown"]),
        ):
            with self.subTest(watch=watch, answers=answers):
                self.m.trace.clear()
                self.access.end_turn()
                args = await self.monitor_setup()
                args["watch"].update(watch)
                with patch.object(reader.Reader, "read", side_effect=answers) as read:
                    result = metadata(await self.call("iphone_repeat_tap", **args))
                self.assertEqual(read.await_count, len(answers))
                self.assertEqual(result["taps_sent"], len(answers))
                self.assertEqual(len(self.m.trace), 2 * len(answers))
                if answers[-1] == "unknown":
                    self.assertFalse(result["ok"])
                else:
                    self.assertEqual(result["stopped_at"], answers[-1])
                self.assertIsNone(self.access.repeat)

    async def test_reader_is_cancelled_on_user_input_during_a_checkpoint(self):
        args = await self.monitor_setup()
        args["watch"]["kind"] = "state"
        started, cancelled = asyncio.Event(), asyncio.Event()

        async def block(*_):
            started.set()
            try:
                await asyncio.sleep(20)
            finally:
                cancelled.set()

        with (
            patch.object(reader.Reader, "read", AsyncMock(side_effect=block)),
            patch.object(reader.Reader, "close") as close,
        ):
            task = asyncio.create_task(self.call("iphone_repeat_tap", **args))
            await asyncio.wait_for(started.wait(), 1.5)
            self.assertTrue(self.access.repeat.reading)
            self.c.changed(manual=True)
            result = metadata(await task)
            self.assertTrue(cancelled.is_set())
            close.assert_called_once()
        self.assertFalse(result["ok"])
        self.assertEqual(len(self.m.trace), 2)
        self.assertFalse(self.e.inputs.busy)

    async def test_repeat_checks_the_exact_frame_again_after_input_preparation(self):
        self.assertTrue(self.access.grant("full"))
        self.show_button(angle=90)
        view = metadata(await self.call("iphone_screen"))["view"]
        prepare = self.m.prepare_input

        async def hide_button(action):
            await prepare(action)
            self.show_button(label=False, angle=90)

        with patch.object(self.m, "prepare_input", hide_button):
            result = await self.call("iphone_repeat_tap", view=view, x=120, y=120, count=2)
        self.assertFalse(result["success"])
        self.assertEqual(metadata(result)["taps_sent"], 0)
        self.assertFalse(self.m.trace)

    async def test_repeat_stops_without_response_on_mismatch_and_on_user_intervention(self):
        self.assertTrue(self.access.grant("full"))
        self.access.review = lambda *_: self.fail("full access must not ask")
        self.enterContext(patch.object(repeat, "RESPONSE_SECONDS", 0.3))
        for reason in ("none", "label", "popup", "banner", "rotate", "manual", "turn", "lock", "revoke"):
            with self.subTest(reason=reason):
                self.show_button()
                self.m.trace.clear()
                self.m.contact.clear()
                view = metadata(await self.call("iphone_screen"))["view"]
                task = asyncio.create_task(
                    self.call("iphone_repeat_tap", view=view, x=120, y=360, count=4, interval_ms=350)
                )
                await asyncio.wait_for(self.m.contact.wait(), 1)
                self.assertFalse((await self.call("iphone_screen"))["success"])
                self.show_button(
                    0 if reason == "none" else 1,
                    label=reason != "label",
                    popup=reason == "popup",
                    banner=reason == "banner",
                )
                if reason == "rotate":
                    self.show_button(angle=90)
                    self.show_button(1)
                elif reason == "manual":
                    self.e.inputs.enqueue("home", (), time.monotonic())
                elif reason == "turn":
                    self.access.end_turn()
                elif reason == "lock":
                    self.m.cover.update({"lockScreenVisible": True})
                    self.m.cover.update({"lockScreenVisible": False})
                    self.show_button(1)
                elif reason == "revoke":
                    self.access.revoke()
                result = await task
                self.assertFalse(result["success"], result)
                if reason != "revoke":
                    self.assertEqual(metadata(result)["taps_sent"], 1)
                self.assertEqual([down for _, down in self.m.trace], [True, False])
                self.assertIsNone(self.c.repeat)
                self.assertIsNone(self.access.repeat)

    async def test_repeat_timeout_reports_partial_count_and_leaves_no_queued_taps(self):
        self.assertTrue(self.access.grant("full"))
        self.show_button()
        view = metadata(await self.call("iphone_screen"))["view"]
        with patch.object(chat, "REPEAT_SECONDS", 0.6):
            result = await self.call("iphone_repeat_tap", view=view, x=120, y=360, count=2, interval_ms=350)
        self.assertFalse(result["success"])
        self.assertIn("timed out", metadata(result)["error"])
        self.assertEqual(metadata(result)["taps_sent"], 1)
        self.assertFalse(self.e.inputs.busy)
        self.assertIsNone(self.c.repeat)
        self.assertIsNone(self.access.repeat)
        self.assertIsNone(self.c.view)
        self.assertEqual(len(self.m.trace), 2)

    async def test_sensitive_input_requires_a_review_and_only_uses_the_original_arguments_once(self):
        self.assertTrue(self.access.grant("control"))
        view = metadata(await self.call("iphone_screen"))["view"]
        args = {"view": view, "text": "정확한 문구\n두 번째 줄"}
        result = await self.call("iphone_type", **args)
        self.assertFalse(result["success"])
        self.assertNotIn("문구", repr(result))
        requests = []
        self.access.review = lambda *parts: requests.append(parts)
        done = self.e.loop.create_future()
        self.access.begin("iphone_type", args, done.set_result)
        self.assertEqual(len(requests), 1)
        op, preview, observed, expires, accept = requests[0]
        self.assertIs(observed, self.c.view)
        self.assertLessEqual(expires, observed.expires)
        self.assertEqual((op, preview), ("type", args))
        args["text"] = "changed by provider"
        preview["text"] = "changed preview"
        self.assertFalse((await self.call("iphone_tap", view=view, x=1, y=1))["success"])
        self.assertFalse((await self.call("iphone_screen"))["success"])
        self.m.transfer.assert_not_awaited()
        self.assertFalse(done.done())
        accept()
        accept()
        self.assertTrue((await asyncio.wait_for(done, 2))["success"])
        self.m.transfer.assert_awaited_once_with("정확한 문구\n두 번째 줄", restore=True, typing=True)
        self.assertFalse((await self.call("iphone_type", **args))["success"])
        self.assertEqual(len(requests), 1)

    async def test_post_typing_touches_and_return_require_separate_reviews_but_navigation_does_not(self):
        self.assertTrue(self.access.grant("control"))
        decisions = []

        def review(op, args, view, expires, approve):
            decisions.append(op)
            approve()

        self.access.review = review

        async def act(name, **args):
            view = metadata(await self.call("iphone_screen"))["view"]
            self.assertTrue((await self.call(name, view=view, **args))["success"])

        await act("iphone_tap", x=5, y=7)
        await act("iphone_button", button="home")
        self.assertFalse(decisions)
        await act("iphone_type", text="text")
        self.assertTrue((await self.call("iphone_status"))["success"])
        await act("iphone_tap", x=5, y=7)
        await act("iphone_swipe", x=5, y=7, to_x=5, to_y=7, ms=100)
        self.access.end_turn()
        await act("iphone_tap", x=5, y=7)
        await act("iphone_button", button="return")
        self.assertEqual(decisions, ["type", "tap", "swipe", "button"])
        self.m.key.assert_awaited_once_with(40)

    async def test_top_edge_pull_down_requires_review_before_typing_but_normal_scroll_does_not(self):
        self.assertTrue(self.access.grant("control"))
        decisions = []

        def review(op, args, view, expires, approve):
            decisions.append((op, args["y"], args["to_y"]))
            approve()

        self.access.review = review

        async def act(name, **args):
            view = metadata(await self.call("iphone_screen"))["view"]
            self.assertTrue((await self.call(name, view=view, **args))["success"])

        for angle, height in ((0, 480), (90, 240)):
            self.c.observe(frame(angle), False, self.m.cover.revision)
            decisions.clear()
            for y, end in ((300 if not angle else 150, 120), (100, 150), (10, 10), (20, 5)):
                await act("iphone_swipe", x=120, y=y, to_x=130, to_y=end, ms=200)
            boundary = height * 0.08
            self.assertFalse(chat.top_edge_pull("swipe", {"y": boundary, "to_y": 100}, NS(height=height)))
            self.assertEqual(decisions, [])
            for end in (20, 200):
                await act("iphone_swipe", x=120, y=10, to_x=120, to_y=end, ms=200)
            self.assertEqual(decisions, [("swipe", 10, 20), ("swipe", 10, 200)])
        self.assertIn("notification", cli.SCREEN_WARNING.lower())
        self.assertIn("banner", cli.SCREEN_WARNING.lower())

    async def test_an_action_allowed_for_the_chat_is_not_asked_again_until_reset(self):
        self.e.target = "a" * 64
        self.assertTrue(self.access.grant("control"))
        decisions = []

        def review(op, args, view, expires, approve):
            decisions.append(op)
            approve(remember=True)

        self.access.review = review

        async def act(name, access=self.access, **args):
            view = metadata(await self.call("iphone_screen", access=access))["view"]
            self.assertTrue((await self.call(name, access=access, view=view, **args))["success"])

        async def task(access=self.access):
            await act("iphone_swipe", access, x=120, y=10, to_x=120, to_y=200, ms=200)
            await act("iphone_type", access, text="text")
            await act("iphone_tap", access, x=5, y=70)
            await act("iphone_swipe", access, x=5, y=70, to_x=5, to_y=60, ms=100)
            await act("iphone_button", access, button="return")

        every = ["swipe", "type", "tap", "button"]
        await task()
        self.assertEqual(decisions, every)
        # The choice outlives a task, a stop and a renewed grant, but not another phone.
        self.access.end_turn()
        await task()
        self.access.revoke()
        self.assertTrue(self.access.grant("control"))
        await task()
        self.assertEqual(decisions, every)
        self.e.target = "b" * 64
        await task()
        self.assertEqual(decisions, every * 2)
        self.access.end_turn()
        self.access.forget()
        await task()
        self.assertEqual(decisions, every * 3)
        other = chat.PhoneAccess(self.e)
        other.review = review
        self.assertTrue(self.access.transfer_to(other))
        await task(other)
        self.assertEqual(decisions, every * 4)
        other.revoke()

    async def test_allowing_one_kind_keeps_asking_about_the_others(self):
        self.assertTrue(self.access.grant("control"))
        decisions = []

        def review(op, args, view, expires, approve):
            decisions.append(op)
            approve(remember=op == "type")

        self.access.review = review
        for _ in range(2):
            for name, args in (
                ("iphone_type", {"text": "text"}),
                ("iphone_tap", {"x": 5, "y": 70}),
                ("iphone_button", {"button": "return"}),
            ):
                view = metadata(await self.call("iphone_screen"))["view"]
                self.assertTrue((await self.call(name, view=view, **args))["success"])
        self.assertEqual(decisions, ["type", "tap", "button", "tap", "button"])

        # An approval that went stale is neither carried out nor remembered.
        requests, results = [], []
        self.access.review = lambda *parts: requests.append(parts)
        view = metadata(await self.call("iphone_screen"))["view"]
        self.access.begin("iphone_button", {"view": view, "button": "return"}, results.append)
        self.c.changed()
        requests[0][-1](remember=True)
        self.assertFalse(results[0]["success"])
        view = metadata(await self.call("iphone_screen"))["view"]
        self.access.begin("iphone_button", {"view": view, "button": "return"}, results.append)
        self.assertEqual(len(requests), 2)

    async def test_full_access_never_reviews_but_leaving_it_mid_task_does(self):
        self.assertTrue(self.access.grant("full"))
        self.assertEqual((self.access.choice, self.access.mode), ("full", "control"))
        self.access.review = lambda *_: self.fail("full access must not ask")

        async def act(access, name, **args):
            view = metadata(await self.call("iphone_screen", access=access))["view"]
            return (await self.call(name, access=access, view=view, **args))["success"]

        self.assertTrue(await act(self.access, "iphone_swipe", x=120, y=10, to_x=120, to_y=200, ms=200))
        self.assertTrue(await act(self.access, "iphone_type", text="text"))
        self.assertTrue(await act(self.access, "iphone_tap", x=5, y=7))
        self.assertTrue(await act(self.access, "iphone_button", button="return"))
        self.m.transfer.assert_awaited_once_with("text", restore=True, typing=True)
        self.m.key.assert_awaited_once_with(40)
        # A view still works only once.
        view = metadata(await self.call("iphone_screen"))["view"]
        self.assertTrue((await self.call("iphone_button", view=view, button="home"))["success"])
        self.assertFalse((await self.call("iphone_type", view=view, text="again"))["success"])

        decisions = []
        self.access.review = lambda op, args, view, expires, approve: (decisions.append(op), approve())
        self.assertTrue(self.access.grant("control"))
        self.assertEqual(self.access.choice, "control")
        self.assertTrue(await act(self.access, "iphone_tap", x=5, y=7))
        self.assertEqual(decisions, ["tap"])

        self.assertTrue(self.access.grant("full"))
        other = chat.PhoneAccess(self.e)
        self.assertTrue(self.access.transfer_to(other))
        self.assertEqual((self.access.choice, other.choice), ("off", "full"))
        self.assertTrue(await act(other, "iphone_button", button="return"))
        other.revoke()
        self.assertEqual(other.choice, "off")
        self.assertTrue(other.grant("screen"))
        self.assertEqual(other.choice, "screen")
        self.assertFalse((await self.call("iphone_type", access=other, view="a" * 32, text="no"))["success"])
        other.revoke()

    async def test_stale_or_invalidated_approval_cannot_type_or_press_return(self):
        requests, results = [], []
        self.access.review = lambda *parts: requests.append(parts)
        for reason in ("view", "expired", "grant", "revoked", "turn", "transfer"):
            with self.subTest(reason=reason):
                self.assertTrue(self.access.grant("control"))
                view = metadata(await self.call("iphone_screen"))["view"]
                self.access.begin("iphone_button", {"view": view, "button": "return"}, results.append)
                approve = requests.pop()[-1]
                if reason == "view":
                    self.c.changed()
                elif reason == "grant":
                    self.assertTrue(self.access.grant("control"))
                elif reason == "revoked":
                    self.access.revoke()
                    self.assertTrue(self.access.grant("control"))
                elif reason == "turn":
                    self.access.end_turn()
                elif reason == "transfer":
                    other = chat.PhoneAccess(self.e)
                    self.assertTrue(self.access.transfer_to(other))
                if reason == "expired":
                    with patch.object(chat, "time", NS(monotonic=lambda: time.monotonic() + 40)):
                        approve()
                else:
                    approve()
                await asyncio.sleep(0)
                self.m.key.assert_not_awaited()
                self.assertTrue(all(not reply["success"] for reply in results))
        other.revoke()

    async def test_screen_only_cannot_open_a_review(self):
        self.assertTrue(self.access.grant("screen"))
        self.access.review = lambda *_: self.fail("screen access cannot approve actions")
        self.assertFalse((await self.call("iphone_type", view="a" * 32, text="plain"))["success"])
        self.assertFalse((await self.call("iphone_button", view="a" * 32, button="return"))["success"])
        self.m.transfer.assert_not_awaited()
        self.m.key.assert_not_awaited()

    async def test_expiry_pause_and_minimize_do_not_restore_access(self):
        other = chat.PhoneAccess(self.e)
        self.assertTrue(self.access.grant("screen"))
        self.c.deadline = time.monotonic()
        self.assertFalse(self.access.transfer_to(other))
        self.assertEqual(self.access.mode, "off")
        self.assertFalse(self.c.enabled)
        self.e.view_only = True
        self.assertFalse(self.access.grant("screen"))
        self.e.view_only = False
        self.assertTrue(self.access.grant("control"))
        self.e.pause_video(self.e.generation)
        self.assertFalse(self.access.transfer_to(other))
        self.assertEqual(self.access.mode, "off")
        self.assertFalse(self.access.grant("control"))
        self.e.paused = False
        self.assertTrue(self.access.grant("control"))
        self.e.set_minimized(True)
        self.e.set_minimized(False)
        self.assertFalse(self.access.transfer_to(other))
        self.assertEqual(self.access.mode, "off")
        self.assertFalse(self.access.grant("control"))

    async def test_transfer_keeps_only_the_mode_and_remaining_time(self):
        for mode in ("screen", "control"):
            with self.subTest(mode=mode):
                self.assertTrue(self.access.grant(mode))
                previous = self.c.permission
                screen = metadata(await self.call("iphone_screen"))
                self.assertEqual(self.c.activity[0], "screen")
                deadline = self.c.deadline = time.monotonic() + 30
                other = chat.PhoneAccess(self.e)
                self.assertTrue(self.access.transfer_to(other))
                self.assertIsNot(self.c.permission, previous)
                self.assertFalse(self.c.permitted(previous))
                self.assertIsNone(self.c.view)
                self.assertEqual(self.c.activity, ("", 0.0))
                self.assertEqual(self.access.mode, "off")
                self.access.revoke()  # Closing the old client must not revoke the new one.
                self.assertEqual(other.mode, mode)
                self.assertEqual(self.c.deadline, deadline)
                result = await self.call(
                    "iphone_button", access=other, view=screen.get("view", "a" * 32), button="home"
                )
                self.assertFalse(result["success"])
                self.m.home.assert_not_awaited()
                fresh = metadata(await self.call("iphone_screen", access=other))
                self.assertEqual("view" in fresh, mode == "control")
                self.assertGreater(self.c.deadline, deadline)
                other.revoke()
        self.listener.assert_not_called()

    def test_transfer_requires_the_live_owner_and_an_empty_target_on_the_same_engine(self):
        other = chat.PhoneAccess(self.e)
        self.assertFalse(self.access.transfer_to(other))
        self.assertTrue(self.access.grant("control"))
        self.assertFalse(self.access.transfer_to(self.access))
        self.assertFalse(self.access.transfer_to(chat.PhoneAccess(Engine())))
        self.assertEqual(self.access.mode, "control")
        self.c.disable()
        self.assertTrue(other.grant("screen"))
        token = self.c.permission
        self.assertFalse(self.access.transfer_to(chat.PhoneAccess(self.e)))
        self.assertFalse(other.transfer_to(self.access))
        self.access.revoke()
        self.assertTrue(self.c.permitted(token))
        self.e.change(False)
        self.assertFalse(other.transfer_to(self.access))
        self.assertEqual(self.access.mode, "off")

    def test_transfer_never_crosses_a_lock_even_after_the_screen_is_live_again(self):
        other = chat.PhoneAccess(self.e)
        self.assertTrue(self.access.grant("control"))
        for obj, attr, value in (
            (self.m.cover, "visible", True),
            (self.m.cover, "visible", None),
            (self.m.cover, "awake", False),
            (self.m.cover, "standby", True),
            (self.m, "cover", None),
            (self.e, "minimized", True),
        ):
            with self.subTest(attr=attr, value=value), patch.object(obj, attr, value):
                self.assertFalse(self.access.transfer_to(other))
                self.assertEqual(other.mode, "off")
        self.m.cover.update({"lockScreenVisible": True})
        self.m.cover.update({"lockScreenVisible": False})
        self.c.observe(frame(), False, self.m.cover.revision)
        self.assertFalse(self.access.transfer_to(other))
        self.assertEqual(other.mode, "off")

    async def test_transfer_discards_a_screen_reply_that_has_not_reached_the_old_chat(self):
        self.assertTrue(self.access.grant("control"))
        other = chat.PhoneAccess(self.e)
        original = self.c.handle

        async def completed(token, body):
            reply = await original(token, body)
            self.access.transfer_to(other)
            return reply

        with patch.object(self.c, "handle", completed):
            result = await self.call("iphone_screen")
        self.assertEqual(other.mode, "control")
        self.assertFalse(result["success"])
        self.assertEqual(len(result["contentItems"]), 1)
        self.assertNotIn("view", metadata(result))
        self.assertIsNone(self.c.view)

    async def test_transfer_cancels_an_input_already_queued_by_the_old_chat(self):
        self.assertTrue(self.access.grant("control"))
        other = chat.PhoneAccess(self.e)
        view = metadata(await self.call("iphone_screen"))["view"]
        submit = self.e.inputs.submit

        def switch_after_submit(job):
            submit(job)
            self.access.transfer_to(other)

        with patch.object(self.e.inputs, "submit", switch_after_submit):
            result = await self.call("iphone_button", view=view, button="home")
        self.assertEqual(other.mode, "control")
        self.assertFalse(result["success"])
        self.m.home.assert_not_awaited()

    async def test_new_grant_cannot_receive_a_previous_image_or_view(self):
        async def completed(token, body):
            reply = await original(token, body)
            self.access.revoke()
            self.access.grant("control")
            return reply

        self.assertTrue(self.access.grant("control"))
        original = self.c.handle
        with patch.object(self.c, "handle", completed):
            result = await self.call("iphone_screen")
        self.assertEqual(self.access.mode, "control")
        self.assertFalse(result["success"])
        self.assertEqual(len(result["contentItems"]), 1)
        self.assertNotIn("view", metadata(result))
        self.assertIsNone(self.c.view)

    async def test_cancelled_stalled_and_failed_commands_return_only_generic_errors(self):
        async def stalled(token, body):
            await asyncio.Event().wait()

        self.assertTrue(self.access.grant("control"))
        for error in (stalled, RuntimeError("private"), asyncio.CancelledError()):
            with patch.object(self.c, "handle", side_effect=error), patch.object(chat, "TIMEOUT", 0.05):
                result = await self.call("iphone_screen")
                self.assertFalse(result["success"])
                self.assertEqual(metadata(result)["error"], chat.INTERRUPTED)
