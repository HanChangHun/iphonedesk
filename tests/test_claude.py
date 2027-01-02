"""Recorded protocol shapes with synthetic account, stream and private MCP messages."""

import json
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication

from iphonedesk import claude
from iphonedesk.attachments import File
from iphonedesk.chat_options import Model, Options
from iphonedesk.commands.control import Commands, View
from iphonedesk.engine import Engine
from tests.test_chat import FakeProcess
from tests.test_commands import frame

MODELS = [
    {"value": "default", "resolvedModel": "default-vision", "supportedEffortLevels": ["high"]},
    {
        "value": "opus",
        "resolvedModel": "opus-vision",
        "supportedEffortLevels": ["high", "max"],
        "supportsFastMode": True,
    },
]


class ClaudeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.factory = self.enterContext(
            patch.object(
                claude, "ChatProcess", side_effect=lambda parent, command_factory: FakeProcess(parent)
            )
        )
        self.engine = Engine()
        self.engine.enabled = self.engine.running = True
        self.engine.control = Commands(self.engine, NS(view_only=False, closed=False), self.engine.generation)
        self.chat = claude.ClaudeChat(self.engine)
        self.addCleanup(self.chat.deleteLater)
        self.addCleanup(self.chat.stop)
        self.finished, self.answers, self.accepted = [], [], []
        self.chat.finished.connect(lambda text, reason: self.finished.append((text, reason)))
        self.chat.answer.connect(self.answers.append)
        self.chat.accepted.connect(lambda: self.accepted.append(True))

    def ask(self):
        self.chat.ask("private question", [("user", "prior user question"), ("assistant", "private history")])
        self.p = self.chat.process
        self.assertEqual(self.p.sent[0]["request"]["subtype"], "initialize")

    def initialize(self, **changes):
        info = {"models": MODELS, "current_permission_mode": "dontAsk", "fast_mode_state": "off", **changes}
        self.p.message.emit(
            {
                "type": "control_response",
                "response": {
                    "subtype": "success",
                    "request_id": "init",
                    "response": info,
                },
            }
        )

    def request(self, method, *, server="iphonedesk", serial=2, **params):
        msg = {"jsonrpc": "2.0", "method": method, "params": params}
        if serial is not None:
            msg["id"] = serial
        self.p.message.emit(
            {
                "type": "control_request",
                "request_id": f"req-{serial}",
                "request": {"subtype": "mcp_message", "server_name": server, "message": msg},
            }
        )

    def list_tools(self):
        self.request("initialize", serial=0, protocolVersion="2025-11-25")
        self.request("notifications/initialized", serial=None)
        self.request("tools/list", serial=1)

    def event(self, kind, **data):
        self.p.message.emit({"type": kind, "session_id": "session", **data})

    def live(self):
        self.ask()
        self.initialize()
        self.list_tools()
        self.connected()

    def connected(self):
        self.event(
            "system",
            subtype="init",
            tools=list(claude.NAMES),
            mcp_servers=[{"name": "iphonedesk", "status": "connected"}],
        )

    def call(self, name="iphone_status", ident="call", *, announce=True, server="iphonedesk", **args):
        if announce:
            self.event(
                "assistant",
                message={
                    "content": [
                        {"type": "tool_use", "id": ident, "name": claude.PREFIX + name, "input": args}
                    ]
                },
            )
        self.request(
            "tools/call", server=server, name=name, arguments=args, _meta={"claudecode/toolUseId": ident}
        )

    def reply(self):
        return self.p.sent[-1]["response"]["response"]["mcp_response"]

    def test_isolated_native_command_uses_only_explicit_settings_and_phone_tools(self):
        with patch.object(claude, "executable", return_value=Path("claude.exe")):
            argv = claude.command(Options("claude", "opus", "high", True))
            default = claude.command(Options("claude"))
        for flag in (
            "--safe-mode",
            "--restricted",
            "--disable-slash-commands",
            "--strict-mcp-config",
            "--no-session-persistence",
            "--replay-user-messages",
        ):
            self.assertIn(flag, argv)
        for flag, value in (
            ("--tools", ""),
            ("--permission-mode", "dontAsk"),
            ("--permission-prompts", "none"),
            ("--model", "opus"),
            ("--effort", "high"),
        ):
            self.assertEqual(argv[argv.index(flag) + 1], value)
        self.assertEqual(set(argv[argv.index("--allowedTools") + 1].split(",")), claude.NAMES)
        self.assertEqual(len(claude.NAMES), 13)
        self.assertIn(claude.PREFIX + "iphone_repeat_tap", claude.NAMES)
        servers = json.loads(argv[argv.index("--mcp-config") + 1])["mcpServers"]
        self.assertEqual(servers, {"iphonedesk": {"type": "sdk", "name": "iphonedesk"}})
        self.assertTrue(json.loads(argv[argv.index("--settings") + 1])["fastMode"])
        self.assertFalse(json.loads(default[default.index("--settings") + 1])["fastMode"])
        self.assertNotIn("--model", default)
        self.assertNotIn("--effort", default)
        with patch.object(claude, "executable", return_value=None):
            self.assertIsNone(claude.command(Options("claude")))

    def test_discovery_and_login_failure_never_submit_a_prompt(self):
        self.chat.discover()
        self.p = self.chat.process
        self.initialize()
        self.assertEqual(self.finished, [("", "done")])
        self.assertTrue(self.p.closed)
        self.assertEqual(self.chat.models["opus"].efforts, ("high", "max"))
        self.assertFalse(self.chat.models[""].fast)
        self.assertTrue(self.chat.models["opus"].fast)
        self.assertFalse(any(m["type"] == "user" for m in self.p.sent))
        self.ask()
        self.initialize(account={"apiProvider": "firstParty", "tokenSource": "none"})
        self.assertEqual(self.finished[-1], ("", "login"))
        self.assertFalse(any(m["type"] == "user" for m in self.p.sent))

    def test_validate_fast_effort_and_policy_before_use(self):
        for options, changes, reason in [
            (Options("claude", "opus", "max", True), {}, "options"),
            (Options("claude", "opus", "medium"), {}, "options"),
            (Options("claude", "unknown"), {}, "options"),
            (Options("claude"), {"current_permission_mode": "manual"}, "unsupported"),
            (Options("claude"), {"fast_mode_state": "on"}, "options"),
        ]:
            self.chat.configure(options)
            self.ask()
            self.list_tools()
            self.initialize(**changes)
            self.assertTrue(self.p.closed)
            self.assertEqual(self.finished[-1], ("", reason))
            self.assertFalse(any(m["type"] == "user" for m in self.p.sent))

    def test_model_support_does_not_override_cli_restrictions(self):
        for reason in ("sdk_opt_in_required", "extra_usage_disabled", "free", "unknown", "disabled_by_env"):
            with self.subTest(reason=reason):
                self.chat.discover()
                self.p = self.chat.process
                self.initialize(fast_mode_disabled_reason=reason)
                self.assertFalse(self.chat.models["opus"].fast)
                self.assertEqual(self.chat.models["opus"].check_fast, reason == "sdk_opt_in_required")
                self.assertFalse(self.chat.models[""].check_fast)
                self.assertEqual(self.finished[-1], ("", "done"))
                self.assertFalse(any(m["type"] == "user" for m in self.p.sent))
        self.chat.discover()
        self.p = self.chat.process
        self.initialize(fast_mode_state="cooldown")
        self.assertFalse(self.chat.models["opus"].fast)
        self.assertFalse(self.chat.models["opus"].check_fast)

    def test_ask_for_fast_only_in_explicit_capability_probe_without_sending_a_turn(self):
        self.chat.configure(Options("claude", "opus", fast=True))
        for state, expected in (("off", "fast_unavailable"), ("on", "done")):
            self.chat.discover()
            self.p = self.chat.process
            self.initialize(fast_mode_state=state)
            self.assertEqual(self.finished[-1], ("", expected))
            self.assertTrue(self.p.closed)
            self.assertFalse(any(m["type"] == "user" for m in self.p.sent))
        self.ask()
        self.list_tools()
        self.initialize(fast_mode_state="on", fast_mode_disabled_reason="extra_usage_disabled")
        self.assertEqual(self.finished[-1], ("", "options"))
        self.assertFalse(any(m["type"] == "user" for m in self.p.sent))

    def test_default_uses_resolved_label_without_inheriting_other_models_options(self):
        self.chat.discover()
        self.p = self.chat.process
        self.initialize(
            models=[
                {"value": "default", "resolvedModel": "vision", "displayName": "Default (recommended)"},
                {**MODELS[1], "resolvedModel": "vision", "displayName": "Vision 3", "supportsEffort": False},
            ]
        )
        self.assertEqual(self.chat.models[""].name, "Vision 3")
        self.assertEqual(self.chat.models["opus"].name, "Vision 3")
        self.assertFalse(self.chat.models[""].fast)
        self.assertTrue(self.chat.models["opus"].fast)
        self.assertEqual(self.chat.models["opus"].efforts, ())

    def test_handshake_runs_in_either_order_and_streams_without_duplication(self):
        self.chat.configure(Options("claude", "opus", "max", True))
        self.ask()
        self.list_tools()
        self.assertFalse(any(m["type"] == "user" for m in self.p.sent))
        tools = self.reply()["result"]["tools"]
        self.assertEqual({claude.PREFIX + tool["name"] for tool in tools}, claude.NAMES)
        self.initialize(fast_mode_state="on")
        sent = self.p.sent[-1]
        self.assertEqual(sent["type"], "user")
        self.assertIn("prior user question", sent["message"]["content"])
        self.assertIn('{"assistant":"private history"}', sent["message"]["content"])
        self.assertEqual(self.accepted, [])
        self.event(
            "system",
            subtype="init",
            tools=list(claude.NAMES),
            mcp_servers=[{"name": "iphonedesk", "status": "connected"}],
        )
        self.event("stream_event", event={"type": "content_block_start"})
        self.event(
            "stream_event",
            event={"type": "content_block_delta", "delta": {"type": "text_delta", "text": "안녕"}},
        )
        self.event("assistant", message={"content": [{"type": "text", "text": "안녕하세요."}]})
        self.event("result", subtype="success", result="안녕하세요.")
        self.assertEqual(self.answers, ["안녕", "안녕하세요."])
        self.assertEqual(self.finished, [("안녕하세요.", "done")])
        self.chat.ask("new", [("assistant", "do not replay")])
        self.assertIs(self.chat.process, self.p)
        self.assertEqual(self.p.sent[-1]["message"]["content"], "new")
        self.event("result", session_id="another", subtype="success", result="wrong")
        self.assertTrue(self.chat.busy)
        self.event("result", subtype="success", result="new response")
        self.assertEqual(self.finished[-1], ("new response", "done"))
        self.assertEqual(len(self.accepted), 2)

    def test_unknown_tools_extra_servers_and_external_permission_requests_fail_closed(self):
        self.live()
        self.p.message.emit(
            {
                "type": "control_request",
                "request_id": "test",
                "request": {"subtype": "can_use_tool", "tool_name": "Bash"},
            }
        )
        self.assertEqual(self.p.sent[-1]["response"]["subtype"], "error")
        with patch.object(self.chat.access, "begin") as begin:
            self.call("iphone_screen", announce=False)
            self.assertIn("error", self.reply())
            self.call("iphone_status", server="other")
            self.assertEqual(self.p.sent[-1]["response"]["subtype"], "error")
            self.call("unknown")
            self.assertIn("error", self.reply())
            begin.assert_not_called()
            self.call()
            self.call(announce=False)
            begin.assert_called_once()
            self.assertIn("error", self.reply())
        self.event("system", subtype="init", tools=[*claude.NAMES, "Bash"], mcp_servers=[])
        self.assertEqual(self.finished[-1], ("", "unsupported"))

    def test_first_turn_uses_the_latest_access_after_tool_negotiation(self):
        self.assertTrue(self.chat.access.grant("control"))
        self.ask()
        self.initialize()
        self.assertTrue(self.chat.access.grant("screen"))
        self.list_tools()
        text = self.p.sent[-1]["message"]["content"]
        self.assertIn("access: screen", text)
        self.assertNotIn("access: control", text)
        self.assertTrue(text.endswith("private question"))

    def test_queued_off_status_does_not_override_a_new_grant(self):
        self.live()
        self.call()
        self.assertTrue(self.chat.access.grant("screen"))
        self.app.processEvents()
        result = self.reply()["result"]
        self.assertTrue(result["isError"])
        self.assertIn("iphone_status", result["content"][0]["text"])
        self.assertNotIn("access is off", repr(result))

    def test_private_mcp_type_waits_for_review_and_cannot_replay_when_stopped(self):
        self.live()
        self.assertTrue(self.chat.access.grant("control"))
        control = self.engine.control
        control.observe(frame(), False, 1)
        control.view = View("a" * 32, control.epoch, 1, 0, 240, 480, time.monotonic() + 45)
        requests = []
        self.chat.access.review = lambda *parts: requests.append(parts)
        with (
            patch.object(self.engine, "loop", Mock(is_running=lambda: True, is_closed=lambda: False)),
            patch.object(self.chat.access, "_run") as run,
        ):
            self.call("iphone_type", "type", view=control.view.token, text="sample draft")
            self.assertEqual(requests[0][0], "type")
            self.assertEqual(requests[0][1]["text"], "sample draft")
            run.assert_not_called()
            self.chat.stop()
            requests[0][-1]()
            run.assert_not_called()
            self.assertEqual(self.chat.access.mode, "off")

    def test_screen_image_is_only_returned_for_the_current_grant(self):
        self.live()
        self.call()
        self.app.processEvents()
        content = self.reply()["result"]["content"]
        self.assertFalse(json.loads(content[0]["text"])["access"])
        self.assertTrue(self.chat.access.grant("screen"))
        result = {
            "success": True,
            "contentItems": [
                {"type": "inputText", "text": "ok"},
                {"type": "inputImage", "imageUrl": "data:image/png;base64,private"},
            ],
        }
        with patch.object(self.chat.access, "begin") as begin:
            self.call("iphone_screen", "one")
            begin.call_args.args[2](result)
            self.chat.access.revoke()
            self.assertTrue(self.chat.access.grant("screen"))
            self.app.processEvents()
            self.assertTrue(self.reply()["result"]["isError"])
            self.assertNotIn("private", repr(self.reply()))
            self.call("iphone_screen", "two")
            begin.call_args.args[2](result)
            self.app.processEvents()
            self.assertEqual(
                self.reply()["result"]["content"][1],
                {"type": "image", "mimeType": "image/png", "data": "private"},
            )

    def text(self, text):
        self.event("stream_event", event={"type": "content_block_start"})
        self.event("assistant", message={"content": [{"type": "text", "text": text}]})

    def test_an_added_message_joins_this_turn_or_the_reply_right_after_it(self):
        self.ask()
        self.initialize()
        self.list_tools()
        self.assertEqual(self.chat.steer("too early"), "")
        self.live()
        delivered = []
        self.chat.delivered.connect(lambda ident, reply: delivered.append((ident, reply)))
        self.text("동굴을 확인합니다.")
        first = self.chat.steer("탐험부터")
        sent = self.p.sent[-1]
        self.assertEqual((sent["type"], sent["uuid"]), ("user", first))
        self.assertEqual(sent["message"]["content"], "탐험부터")
        # Our original prompt and tool results are also user events.
        self.event("user", uuid=self.chat.turn, isReplay=True, message={"content": "private question"})
        self.event("user", uuid=first, message={"content": []})
        self.assertEqual(delivered, [])
        self.event("user", uuid=first, isReplay=True, message={"content": "탐험부터"})
        self.assertEqual(delivered, [(first, "동굴을 확인합니다.")])
        self.text("탐험을 보냈습니다.")
        # Too late for this reply: Claude Code answers in another one before going idle.
        second = self.chat.steer("보상도")
        third = self.chat.steer("노트에 기록")
        self.event("result", subtype="success", result="탐험을 보냈습니다.")
        self.assertTrue(self.chat.busy)
        self.assertEqual(self.finished, [])
        self.event("user", uuid=second, isReplay=True, message={"content": "보상도"})
        self.assertEqual(delivered[-1], (second, "탐험을 보냈습니다."))
        self.event("user", uuid=third, isReplay=True, message={"content": "보상도\n노트에 기록"})
        self.assertEqual(delivered[-1], (third, ""))
        self.call("iphone_status", "later")
        self.app.processEvents()
        self.assertFalse(self.reply()["result"]["isError"])
        self.text("모두 끝났습니다.")
        self.event("result", subtype="success", result="모두 끝났습니다.")
        self.assertEqual(self.finished, [("모두 끝났습니다.", "done")])

    def confirm(self, change, **response):
        response = {"subtype": "success", "request_id": change, "response": {}, **response}
        self.p.message.emit({"type": "control_response", "response": response})

    def test_another_model_or_effort_keeps_the_running_session(self):
        self.live()
        self.event("result", subtype="success", result="답")
        for options, model, effort in (
            (Options("claude", "opus", "max"), {"model": "opus"}, "max"),
            (Options("claude", "opus"), {"model": "opus"}, None),
            (Options("claude"), {}, None),
        ):
            with self.subTest(options=options):
                self.chat.configure(options)
                self.p.sent.clear()
                self.chat.ask("다음", [("user", "prior"), ("assistant", "answer")])
                self.assertIs(self.chat.process, self.p)
                self.assertEqual(
                    [sent["request"] for sent in self.p.sent],
                    [
                        {"subtype": "set_model", **model},
                        {"subtype": "apply_flag_settings", "settings": {"effortLevel": effort}},
                    ],
                )
                self.confirm("apply_flag_settings")
                self.assertEqual(len(self.p.sent), 2)  # Never answer with the previous model.
                self.confirm("set_model")
                self.assertEqual(self.p.sent[-1]["message"]["content"][-2:], "다음")
                self.assertNotIn("prior", self.p.sent[-1]["message"]["content"])
                self.event("result", subtype="success", result="답")
                self.assertFalse(self.p.closed)
        # The options are already in place, so nothing is sent before the next message.
        self.p.sent.clear()
        self.chat.ask("또", [])
        self.assertEqual([sent["type"] for sent in self.p.sent], ["user"])
        self.chat.stop()

    def test_only_a_fresh_session_gets_the_opening_and_recent_messages(self):
        history = [("user", "Plan a trip to Kyoto"), ("assistant", "Start at the station.")]
        history += [("user", "what next?"), ("assistant", "walk")] * 20
        for _ in range(2):
            self.chat.ask("continue", history)
            self.p = self.chat.process
            self.initialize()
            self.list_tools()
            content = self.p.sent[-1]["message"]["content"]
            self.assertIn("Plan a trip to Kyoto", content)
            self.assertIn("walk", content)
            self.connected()
            self.event("result", subtype="success", result="ok")
            self.chat.ask("Kyoto", history)
            self.assertEqual(self.p.sent[-1]["message"]["content"], "Kyoto")
            self.event("result", subtype="success", result="ok")
            self.chat.reset_context()

    def test_a_refused_change_starts_a_new_session_with_the_conversation(self):
        self.live()
        self.event("result", subtype="success", result="답")
        old = self.p
        self.chat.configure(Options("claude", "opus", "max"))
        self.chat.ask("다음", [("user", "prior"), ("assistant", "answer")])
        self.confirm("set_model", subtype="error", error="unknown request")
        self.assertTrue(old.closed and self.chat.busy)
        self.p = self.chat.process
        self.assertIsNot(self.p, old)
        self.assertEqual(self.factory.call_args.kwargs["command_factory"].args, (self.chat.options,))
        self.initialize()
        self.list_tools()
        content = self.p.sent[-1]["message"]["content"]
        self.assertIn('[{"user":"prior"},{"assistant":"answer"}]', content)
        self.assertTrue(content.endswith("다음"))
        self.assertEqual(len(self.finished), 1)
        # The model list comes from a session without Fast. It must not undo what this one reported.
        self.chat.stop()
        self.chat.configure(Options("claude", "opus", "", True))
        self.ask()
        self.initialize(fast_mode_state="on")
        self.list_tools()
        self.event(
            "system",
            subtype="init",
            tools=list(claude.NAMES),
            mcp_servers=[{"name": "iphonedesk", "status": "connected"}],
        )
        self.event("result", subtype="success", result="답")
        listed = {"opus": Model("Opus", ("high", "max"), check_fast=True)}
        self.chat.configure(Options("claude", "opus", "high", True), listed)
        self.assertFalse(self.p.closed)
        self.chat.configure(Options("claude"))
        # Fast needs a new session too, which checks that it is really on.
        self.chat.stop()
        self.live()
        self.event("result", subtype="success", result="답")
        self.chat.configure(Options("claude", "opus", "max", True))
        self.assertTrue(self.p.closed)

    def test_stopping_drops_messages_claude_never_read(self):
        self.live()
        delivered = []
        self.chat.delivered.connect(lambda ident, reply: delivered.append(ident))
        ident = self.chat.steer("추가")
        self.chat.stop()
        self.event("user", uuid=ident, isReplay=True, message={"content": "추가"})
        self.assertEqual((delivered, self.chat.steers), ([], {}))
        self.assertEqual(self.finished, [("", "stopped")])

    def test_attachments_follow_the_text_and_a_refused_one_does_not_end_the_chat(self):
        picture = File("a.png", "cGl4ZWxz", "image/png")
        self.chat.ask("무엇이 보여?", [], [picture, File("b.txt", "메모")])
        self.p = self.chat.process
        self.initialize()
        self.list_tools()
        text, image = self.p.sent[-1]["message"]["content"]
        self.assertTrue(text["text"].endswith("Current request:\n무엇이 보여?"))
        self.assertIn('{"name":"b.txt","text":"메모"}', text["text"])
        source = {"type": "base64", "media_type": "image/png", "data": "cGl4ZWxz"}
        self.assertEqual(image, {"type": "image", "source": source})
        self.connected()
        self.chat.steer("글만", [File("c.txt", "글")])
        self.assertIsInstance(self.p.sent[-1]["message"]["content"], str)
        # Claude Code takes the picture out, asks again by itself and goes on.
        refused = [{"type": "text", "text": "API Error: an image could not be processed"}]
        self.event("assistant", error="invalid_request", message={"content": refused})
        self.assertTrue(self.chat.busy)
        self.assertEqual(self.answers, [])

    def test_stop_and_api_errors_revoke_and_keep_diagnostics_out_of_transcript(self):
        self.live()
        self.assertTrue(self.chat.access.grant("control"))
        self.chat.stop("paused")
        self.assertTrue(self.p.closed)
        self.assertEqual(self.p.sent[-1]["request"]["subtype"], "interrupt")
        self.assertEqual(self.chat.access.mode, "off")
        self.event("result", subtype="success", result="stale")
        self.assertEqual(self.finished, [("", "paused")])
        self.live()
        self.event(
            "assistant",
            error="authentication_failed",
            message={"content": [{"type": "text", "text": "private"}]},
        )
        self.assertEqual(self.finished[-1], ("", "login"))
        self.assertEqual(self.answers, [])
