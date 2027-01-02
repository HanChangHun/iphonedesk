"""Offline checks of model selection, image boundaries and untrusted CLI responses."""

import asyncio
import base64
import io
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

from PIL import Image

from iphonedesk import chat, chat_process
from iphonedesk.chat_options import Model, Options
from iphonedesk.commands import reader, schema


class ReaderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.image = Image.new("RGB", (30, 20), "white")
        self.main = Options("codex", "gpt-6.3-astra", "medium", True)
        self.light = Options("codex", "gpt-6-luna", "low")

    def test_only_discovered_alternates_and_known_auto_pair(self):
        main = Model("Astra", id=self.main.model)
        models = {"": main, self.main.model: main, self.light.model: Model("Luna", ("low",))}
        for choice in (None, "off", "missing", self.main.model, ""):
            self.assertIsNone(reader.select_model(self.main, models, choice))
        self.assertEqual(reader.select_model(Options(), models, "auto"), self.light)
        self.assertEqual(reader.select_model(self.main, models, self.light.model), self.light)
        self.assertIsNone(reader.select_model(self.light, models, "auto"))
        other = {"": Model("Opus"), "haiku": Model("Haiku")}
        self.assertIsNone(reader.select_model(Options("claude"), other, "auto"))
        self.assertEqual(reader.select_model(Options("claude"), other, "haiku"), Options("claude", "haiku"))
        self.assertIsNone(reader.select_model(self.main, {}, "auto"))

    def test_restricted_schema_does_not_leak_when_switched_off(self):
        for mcp in (False, True):
            for monitor in (True, False, True, False):
                specs = chat.tools(mcp=mcp, monitor=monitor)
                spec = next(t for t in specs if t["name"] == "iphone_repeat_tap")["inputSchema"]
                self.assertEqual("watch" in spec["properties"], monitor)
                self.assertNotIn("watch", spec["required"])
        self.assertNotIn("repeat_tap", schema.FIELDS)

    def test_invalid_or_oversized_checkpoints_fail_validation(self):
        watch = {"x": 0, "y": 0, "width": 60, "height": 20, "every": 2, "kind": "number"}
        args = {"x": 12, "y": 5, "view": "a" * 32, "count": 12}
        for invalid in (
            None,
            [],
            {},
            {"kind": "tap"},
            {"every": 1},
            {"every": 0},
            {"every": 13},
            {"width": True},
            {"y": -1},
            {"height": 11},
            {"prompt": "tap"},
            {"at_least": 0, "at_most": 0},
            {"kind": "state", "at_least": 5},
            {"at_most": False},
            {"at_most": 10**12},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                data = watch | invalid if invalid else invalid
                schema.validate({"operation": "repeat_tap", "args": args | {"watch": data}}, chat=True)

    def test_crop_scaled_to_upright_view_and_batch_has_only_approved_pixels(self):
        image = Image.new("RGB", (500, 200), "red")
        image.paste("white", (100, 40, 160, 80))
        region = reader.crop(image, NS(width=250, height=100), {"x": 50, "y": 20, "width": 30, "height": 20})
        self.assertEqual(region.size, (60, 40))
        sheet = Image.open(io.BytesIO(base64.b64decode(reader.encode([region] * 6))))
        self.assertEqual(sheet.getextrema(), ((255, 255),) * 3)
        self.assertEqual(sheet.size, (60, 270))

    def test_only_bounded_numbers_and_known_states_survive(self):
        for text in ("1e3", "-3", "123\nclick", "١", "1,200", "0.0", "0" * 13, None, "tap", "delete"):
            self.assertEqual(reader.parse(text, "number"), "unknown")
            self.assertEqual(reader.parse(text, "state"), "unknown")
        for text in ("[1]", "[true,3]", "[1,2,3]", "[01,2]", "[2,-1]", "[3,4]\nclick", "123"):
            self.assertEqual(reader.parse(text, "number", 2), "unknown")
        self.assertEqual(reader.parse(" [0, 24] ", "number", 2), [0, 24])
        self.assertEqual(reader.parse(" 0\n", "number"), 0)
        self.assertEqual(reader.parse("reward", "state"), "reward")

    def assistant(self, options, events):
        pipe = Mock(receive=AsyncMock(side_effect=[None, *events]))
        self.enterContext(patch.object(reader, "command", return_value=["private"]))
        self.enterContext(patch.object(chat_process, "AsyncProcess", return_value=pipe))
        assistant = reader.Reader(options)
        self.addCleanup(assistant.close)
        return assistant, pipe

    async def test_codex_checks_isolation_before_sending_any_image(self):
        events = [{"id": 1, "result": {}}, {"id": 2, "result": {"thread": {"id": "t", "ephemeral": False}}}]
        assistant, pipe = self.assistant(self.light, events)
        self.assertEqual(await assistant.read(self.image, "number", lambda: True), "unknown")
        params = pipe.send.call_args.args[0]["params"]
        self.assertTrue(params["isolatedDynamicTools"])
        self.assertEqual(params["dynamicTools"], [])
        self.assertEqual(params["environments"], [])
        self.assertEqual(params["sandbox"], "read-only")
        self.assertNotIn("data:image", str(pipe.send.call_args_list))

    async def test_codex_clean_threads_reuse_process_and_never_inherit_context(self):
        events = [{"id": 1, "result": {}}]
        for i in (1, 2):
            events.extend(
                [
                    {
                        "id": 2 * i,
                        "result": {
                            "thread": {"id": str(i), "ephemeral": True},
                            "model": self.light.model,
                            "approvalPolicy": "never",
                            "sandbox": {"type": "readOnly"},
                            "isolatedDynamicTools": True,
                        },
                    },
                    {"id": 2 * i + 1, "result": {"turn": {"id": "a"}}},
                    {
                        "method": "item/completed",
                        "params": {"threadId": str(i), "item": {"type": "agentMessage", "text": str(i)}},
                    },
                    {
                        "method": "thread/tokenUsage/updated",
                        "params": {"threadId": str(i), "tokenUsage": {"last": {"totalTokens": 77}}},
                    },
                    {
                        "method": "turn/completed",
                        "params": {"threadId": str(i), "turn": {"id": "a", "status": "completed"}},
                    },
                ]
            )
        assistant, pipe = self.assistant(self.light, events)
        for i in (1, 2):
            self.assertEqual(await assistant.read(self.image, "number", lambda: True), i)
            self.assertEqual(pipe.send.call_args.args[0]["params"]["threadId"], str(i))
        self.assertEqual(assistant.usage, [{"totalTokens": 77}] * 2)
        assistant.calls = schema.MAX_CHECKS
        self.assertEqual(await assistant.read(self.image, "state", lambda: True), "unknown")
        assistant.close()
        pipe.close.assert_called_once()

    async def test_claude_no_tools_no_authorization_requests_and_no_free_text(self):
        init = {"type": "system", "subtype": "init", "tools": [], "mcp_servers": []}
        result = {"type": "result", "subtype": "success", "result": "ad"}
        for events, want in (
            ([init, result], "ad"),
            ([result], "unknown"),
            ([init | {"tools": ["Read"]}, result], "unknown"),
            ([init, {"type": "control_request"}, result], "unknown"),
            ([init, result | {"result": "ad\nclick"}], "unknown"),
        ):
            assistant, pipe = self.assistant(Options("claude", "haiku"), events)
            self.assertEqual(await assistant.read(self.image, "state", lambda: True), want)
            self.assertEqual(pipe.send.call_count, 1)

    async def test_timeouts_and_revocations_never_return_a_number(self):
        assistant = reader.Reader(self.light)
        with patch.object(assistant, "_start", side_effect=lambda: self.fail("revoked")) as start:
            self.assertEqual(await assistant.read(self.image, "number", lambda: False), "unknown")
            start.assert_not_called()
        cancelled = asyncio.Event()

        async def hang(*_):
            try:
                await asyncio.sleep(10)
            finally:
                cancelled.set()

        with (
            patch.object(reader, "READ_SECONDS", 0.15),
            patch.object(assistant, "_start", return_value=None),
            patch.object(assistant, "_codex", side_effect=hang),
        ):
            self.assertEqual(await assistant.read(self.image, "number", lambda: True), "unknown")
            self.assertTrue(cancelled.is_set())
