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
