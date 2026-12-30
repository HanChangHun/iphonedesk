"""In-app dynamic tools with synthetic frames and a fake input queue consumer."""

import asyncio
import json
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

from iphonedesk.commands import chat, cli, local_pipe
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

    def test_six_functions_share_the_command_schemas_and_need_no_pipe(self):
        specs = chat.tools()
        self.assertEqual(len(specs), 6)
        for tool, original in zip(specs, cli.tools(), strict=True):
            self.assertEqual(set(tool), {"type", "name", "description", "inputSchema"})
            self.assertEqual(tool["type"], "function")
            self.assertEqual(tool["name"], original["name"])
            self.assertEqual(tool["inputSchema"], original["inputSchema"])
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
