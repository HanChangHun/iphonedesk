"""Exercise the chat controller with Qt signals, no child process or phone."""

import json
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from iphonedesk import chat
from iphonedesk.chat_options import Options
from iphonedesk.commands.control import Commands
from iphonedesk.engine import Engine


def isolated():
    return {
        "thread": {"id": "thread", "ephemeral": True},
        "isolatedDynamicTools": True,
        "approvalPolicy": "never",
        "sandbox": {"type": "readOnly"},
    }


def image():
    return {"success": True, "contentItems": [{"type": "inputImage", "imageUrl": "private-pixels"}]}


class FakeProcess(QObject):
    started = Signal()
    message = Signal(dict)
    stopped = Signal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.sent = []
        self.closed = False
        self.writable = True

    def start(self):
        self.started.emit()

    def send(self, value):
        self.sent.append(value)
        return self.writable and not self.closed

    def close(self):
        self.closed = True
        self.stopped.emit("closed")

    def respond(self, result):
        self.message.emit({"id": self.sent[-1]["id"], "result": result})

    def notify(self, method, **fields):
        params = {"threadId": "thread", "turnId": "turn", **fields}
        self.message.emit({"method": method, "params": params})

    def tool(self, request=100, **fields):
        params = {
            "threadId": "thread",
            "turnId": "turn",
            "tool": "iphone_screen",
            "arguments": {},
            "callId": str(request),
            **fields,
        }
        self.message.emit({"id": request, "method": "item/tool/call", "params": params})


class ChatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.enterContext(patch.object(chat, "ChatProcess", FakeProcess))
        engine = Engine()
        engine.enabled = engine.running = True
        engine.control = Commands(engine, NS(view_only=False, closed=False), engine.generation)
        self.chat = chat.Chat(engine)
        self.addCleanup(self.chat.deleteLater)
        self.addCleanup(self.chat.stop)
        self.progress, self.answers, self.finished = [], [], []
        self.chat.progress.connect(self.progress.append)
        self.chat.answer.connect(self.answers.append)
        self.chat.finished.connect(lambda text, reason: self.finished.append((text, reason)))

    def initialize(self, history=()):
        self.chat.ask("지금 뭐가 보여요?", history)
        server = self.chat.process
        self.assertEqual(server.sent[-1]["method"], "initialize")
        server.respond({})
        self.assertEqual([x["method"] for x in server.sent], ["initialize", "initialized", "account/read"])
        self.assertFalse(server.sent[-1]["params"]["refreshToken"])
        server.respond({"requiresOpenaiAuth": True, "account": {"type": "chatgpt"}})
        self.assertEqual(server.sent[-1]["method"], "thread/start")
        return server

    def start_turn(self):
        server = self.initialize()
        server.respond(isolated())
        self.assertEqual(server.sent[-1]["method"], "turn/start")
        server.respond({"turn": {"id": "turn"}})
        return server

    def test_start_is_opt_in_and_only_uses_isolated_tools_and_recent_text(self):
        self.chat.ask("  ", [])
        self.assertIsNone(self.chat.process)
        self.assertEqual(self.chat.access.mode, "off")
        history = [("user", "old" + "a" * 13000), ("system", "private"), ("assistant", "이전 답변")]
        server = self.initialize(history)
        params = server.sent[-1]["params"]
        self.assertTrue(params["ephemeral"] and params["isolatedDynamicTools"])
        self.assertEqual(params["environments"], [])
        self.assertTrue(params["developerInstructions"] and params["baseInstructions"])
        self.assertEqual(params["sandbox"], "read-only")
        self.assertEqual(params["approvalPolicy"], "never")
        self.assertEqual(params["dynamicTools"], chat.tools())
        server.respond(isolated())
        text = server.sent[-1]["params"]["input"][0]["text"]
        self.assertNotIn("old", text)
        self.assertNotIn("private", text)
        self.assertIn("이전 답변", text)
        self.assertTrue(text.endswith("지금 뭐가 보여요?"))
        server.respond({"turn": {"id": "turn"}})
        server.tool(tool="iphone_status")
        self.app.processEvents()
        reply = server.sent[-1]["result"]
        self.assertFalse(json.loads(reply["contentItems"][0]["text"])["access"])
        self.assertEqual(self.chat.access.mode, "off")

    def test_missing_isolation_stops_without_sending_prompt_or_grant(self):
        for change in (
            {"thread": {"id": "thread"}},
            {"isolatedDynamicTools": False},
            {"approvalPolicy": "on-request"},
            {"sandbox": {"type": "workspaceWrite"}},
        ):
            with self.subTest(change=change):
                self.assertTrue(self.chat.access.grant("control"))
                server = self.initialize()
                server.respond({**isolated(), **change})
                self.assertTrue(server.closed)
                self.assertNotIn("지금 뭐가 보여요?", repr(server.sent))
                self.assertEqual(self.finished[-1], ("", "unsupported"))
                self.assertEqual(self.chat.access.mode, "off")

    def test_stream_replaces_partial_items_ignores_other_turns_and_reuses_live_thread(self):
        server = self.start_turn()
        self.chat.ask("do not overlap", [])
        self.assertIs(self.chat.process, server)
        server.notify("item/agentMessage/delta", itemId="a", delta="ignored", turnId="old")
        server.notify("item/agentMessage/delta", itemId="a", delta="안")
        server.notify("item/agentMessage/delta", itemId="a", delta="녕")
        server.notify("item/completed", item={"id": "a", "type": "agentMessage", "text": "안녕하세요."})
        server.notify("item/agentMessage/delta", itemId="b", delta="둘째\x00 문단")
        server.notify("turn/completed", turn={"id": "turn", "status": "completed"})
        self.assertEqual(self.answers, ["안", "안녕", "안녕하세요.", "안녕하세요.\n\n둘째 문단"])
        self.assertEqual(self.finished, [(self.answers[-1], "done")])
        self.assertFalse(self.chat.busy or self.chat.watchdog.isActive())
        self.chat.ask("다음 질문", [("user", "already sent")])
        self.assertIs(self.chat.process, server)
        self.assertEqual(server.sent[-1]["params"]["input"], [{"type": "text", "text": "다음 질문"}])

    def test_unknown_requests_wrong_session_and_duplicate_tool_calls_cannot_run(self):
        server = self.start_turn()
        with patch.object(self.chat.access, "begin") as begin:
            server.message.emit({"id": 90, "method": "item/commandExecution/requestApproval"})
            server.tool(91, threadId="other")
            server.tool(92, turnId="other")
            server.tool(93, namespace="other")
            self.assertEqual([x["error"]["code"] for x in server.sent[-4:]], [-32601] * 4)
            begin.assert_not_called()
            server.tool(94, callId="first")
            server.tool(95, callId="first")
            begin.assert_called_once()
            self.assertEqual(self.finished, [("", "failed")])

    def test_queued_image_needs_the_exact_same_grant_at_delivery(self):
        server = self.start_turn()
        self.assertTrue(self.chat.access.grant("screen"))
        with patch.object(self.chat.access, "begin") as begin:
            server.tool()
            begin.call_args.args[2](image())
            self.assertNotIn("private-pixels", repr(server.sent))
            self.chat.access.revoke()
            self.assertTrue(self.chat.access.grant("screen"))
            self.app.processEvents()
            self.assertFalse(server.sent[-1]["result"]["success"])
            self.assertNotIn("private-pixels", repr(server.sent))
            server.tool(101)
            begin.call_args.args[2](image())
            self.app.processEvents()
            self.assertEqual(server.sent[-1], {"id": 101, "result": image()})

    def test_pause_and_stop_revoke_immediately_and_ignore_late_events_even_with_reused_ids(self):
        for reason in ("paused", "stopped"):
            with self.subTest(reason=reason), patch.object(self.chat.access, "begin") as begin:
                old = self.start_turn()
                self.assertTrue(self.chat.access.grant("control"))
                old.tool()
                done = begin.call_args.args[2]
                self.chat.stop(reason)
                self.assertTrue(old.closed)
                self.assertEqual(old.sent[-1]["method"], "turn/interrupt")
                self.assertEqual(self.finished[-1], ("", reason))
                self.assertEqual(self.chat.access.mode, "off")
                new = self.start_turn()
                old.stopped.emit("failed")
                old.tool(102)
                old.notify("item/agentMessage/delta", itemId="a", delta="stale")
                done(image())
                self.app.processEvents()
                begin.assert_called_once()
                self.assertIs(new, self.chat.process)
                self.assertTrue(self.chat.busy)
                self.assertFalse(self.answers)
                self.assertEqual(new.sent[-1]["method"], "turn/start")
                self.chat.stop()

    def test_missing_login_launch_failure_and_timeout_end_the_request(self):
        self.chat.ask("first", [])
        self.chat.process.stopped.emit("missing")
        self.chat.ask("second", [])
        self.chat.process.respond({})
        self.chat.process.respond({"requiresOpenaiAuth": True, "account": None})
        self.chat.ask("third", [])
        self.chat.process.writable = False
        self.chat.process.respond({})
        self.chat.ask("fourth", [])
        self.chat.watchdog.timeout.emit()
        self.assertEqual(self.finished, [("", x) for x in ("missing", "login", "failed", "timeout")])
        self.assertFalse(self.chat.busy or self.chat.watchdog.isActive())

    def test_nonrecoverable_error_only_returns_the_partial_answer(self):
        server = self.start_turn()
        server.notify("item/agentMessage/delta", itemId="a", delta="partial")
        server.notify("error", willRetry=True)
        self.assertTrue(self.chat.busy)
        server.notify("error", willRetry=False, error={"message": "private diagnostics"})
        self.assertEqual(self.finished, [("partial", "failed")])
        self.assertTrue(server.closed)

    def test_discover_from_local_models_does_not_send_a_turn(self):
        self.chat.discover()
        server = self.chat.process
        server.respond({})
        server.respond({"requiresOpenaiAuth": False})
        self.assertEqual(server.sent[-1]["params"]["serviceTier"], "default")
        server.respond({**isolated(), "model": "current"})
        self.assertEqual(server.sent[-1]["method"], "model/list")
        server.respond({"data": [{"model": "hidden", "hidden": True}], "nextCursor": "next"})
        self.assertEqual(server.sent[-1]["params"]["cursor"], "next")
        server.respond(
            {
                "data": [
                    {"model": "text", "inputModalities": ["text"]},
                    {
                        "model": "current",
                        "supportedReasoningEfforts": [{"reasoningEffort": "high"}],
                        "serviceTiers": [{"id": "priority"}],
                    },
                ]
            }
        )
        self.assertEqual(set(self.chat.models), {"", "current"})
        self.assertTrue(self.chat.models[""].fast)
        self.assertEqual(self.chat.models[""].efforts, ("high",))
        self.assertFalse(any(m.get("method") == "turn/start" for m in server.sent))
        self.assertTrue(server.closed)
        self.assertEqual(self.finished, [("", "done")])

    def test_send_explicit_effort_and_fast_and_recheck_every_new_session(self):
        self.chat.configure(Options("codex", "vision", "xhigh", True))
        server = self.initialize()
        params = server.sent[-1]["params"]
        self.assertEqual((params["model"], params["serviceTier"]), ("vision", "priority"))
        server.respond({**isolated(), "model": "vision", "serviceTier": "priority"})
        server.respond(
            {
                "data": [
                    {
                        "model": "vision",
                        "additionalSpeedTiers": ["fast"],
                        "supportedReasoningEfforts": [{"reasoningEffort": "xhigh"}],
                    }
                ]
            }
        )
        self.assertEqual(server.sent[-1]["method"], "turn/start")
        params = server.sent[-1]["params"]
        self.assertEqual((params["effort"], params["serviceTier"]), ("xhigh", "priority"))
        server.respond({"turn": {"id": "turn"}})
        server.notify("turn/completed", turn={"id": "turn", "status": "completed"})
        self.chat.configure(Options("codex", "vision", "low", False))
        self.assertTrue(server.closed)
        new = self.initialize()
        new.respond({**isolated(), "model": "vision", "serviceTier": "default"})
        new.respond({"data": [{"model": "vision"}]})
        self.assertNotIn("지금 뭐가 보여요?", repr(new.sent))
        self.assertEqual(self.finished[-1], ("", "options"))

    def test_no_unrequested_fast_or_silent_model_substitution(self):
        for options, actual in [
            (Options(), {"serviceTier": "priority"}),
            (Options("codex", "selected"), {"model": "other"}),
            (Options("codex", fast=True), {"serviceTier": "default"}),
        ]:
            self.chat.configure(options)
            server = self.initialize()
            server.respond({**isolated(), **actual})
            self.assertNotIn("지금 뭐가 보여요?", repr(server.sent))
            self.assertEqual(self.finished[-1], ("", "options"))

    def test_live_grant_is_announced_even_after_earlier_denial(self):
        server = self.start_turn()
        server.notify("turn/completed", turn={"id": "turn", "status": "completed"})
        self.assertTrue(self.chat.access.grant("control"))
        self.chat.ask("try again", [])
        text = server.sent[-1]["params"]["input"][0]["text"]
        self.assertIn("access: control", text)
        self.assertTrue(text.endswith("try again"))

    def test_invalid_final_item_cannot_poison_the_transcript(self):
        server = self.start_turn()
        server.notify("item/agentMessage/delta", itemId="a", delta="safe")
        server.notify("item/completed", item={"id": "a", "type": "agentMessage", "text": None})
        self.assertEqual(self.finished, [("safe", "failed")])
