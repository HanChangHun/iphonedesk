"""All tests use synthetic pixels and a fake phone, never a user's command endpoint."""

import asyncio
import base64
import contextlib
import io
import json
import os
import struct
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock, patch

import av
import pywintypes
import win32security
from cryptography.exceptions import InvalidSignature
from PySide6.QtGui import QImage

from iphonedesk.commands import cli as deskctl
from iphonedesk.commands import local_pipe
from iphonedesk.commands.control import IDLE_SECONDS, Commands, image_data
from iphonedesk.device.link import CoverState, Mirror, hid
from iphonedesk.device.picture import Picture, scale_rgb
from iphonedesk.engine import Engine
from iphonedesk.inputs import InputQueue
from iphonedesk.ui import window as desk
from tests.fixtures import desktop_app


def random_endpoint():
    return r"\\.\pipe\iPhoneDesk-tests-" + uuid.uuid4().hex


def frame(angle=0):
    f = av.VideoFrame(240, 480, "yuv420p")
    for p, c in zip(f.planes, (92, 164, 72), strict=True):
        p.update(bytes([c]) * p.buffer_size)
    return Picture(f, scale_rgb(f, (60, 120))), 240, 480, angle


class CliTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"IPHONE_DESK_CLI_KEY": os.urandom(32).hex()}))
        self.call = self.enterContext(patch.object(local_pipe, "call", return_value={"ok": True}))

    def cli(self, *args, stdin=b""):
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            patch.object(deskctl.sys, "stdin", NS(buffer=io.BytesIO(stdin))),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            try:
                code = deskctl.main(list(args))
            except SystemExit as exit:
                code = exit.code
        return code, stdout.getvalue(), stderr.getvalue()

    def test_full_utf8_limit_includes_a_bom_and_one_windows_line_ending(self):
        text = "\U0001f4f1" * 2048
        data = (text + "\r\n").encode("utf-8-sig")
        code, stdout, _ = self.cli("type", "--view", "a" * 32, stdin=data)
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(stdout)["ok"])
        self.assertEqual(self.call.call_args.args[0]["args"]["text"], text)

    def test_trailing_text_beyond_the_read_limit_never_sends_a_prefix(self):
        text = "\U0001f4f1" * 2048
        for data in ((text + "\r\nextra").encode(), "가".encode() * 2049, b"broken\xff", b""):
            with self.subTest(size=len(data)):
                self.call.reset_mock()
                code, _, _ = self.cli("type", "--view", "a" * 32, stdin=data)
                self.assertNotEqual(code, 0)
                self.call.assert_not_called()

    def test_line_endings_inside_a_draft_are_preserved(self):
        data = "첫 줄\r\n다음 줄\n\n".encode()
        code, _, _ = self.cli("type", "--view", "a" * 32, stdin=data)
        self.assertEqual(code, 0)
        self.assertEqual(self.call.call_args.args[0]["args"]["text"], "첫 줄\r\n다음 줄\n")

    def test_invalid_output_paths_do_not_request_a_screen(self):
        with tempfile.TemporaryDirectory() as tmp:
            existing = Path(tmp) / "existing.png"
            existing.write_bytes(b"keep")
            for path in (existing, Path(tmp) / "image.jpg", Path(tmp) / "missing" / "file.png"):
                code, _, _ = self.cli("screen", "--out", str(path))
                self.assertNotEqual(code, 0)
            self.call.assert_not_called()
            self.assertEqual(existing.read_bytes(), b"keep")

    def test_screen_requires_a_new_file_and_a_png_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "screen.png"
            for data in ("", "invalid", base64.b64encode(b"not an image").decode()):
                with self.subTest(data=data):
                    self.call.return_value = {"ok": True, "png": data}
                    code, stdout, _ = self.cli("screen", "--out", str(path))
                    self.assertEqual(code, 1)
                    self.assertFalse(json.loads(stdout)["ok"])
                    self.assertFalse(path.exists())

            _, _, png = image_data(frame())
            self.call.return_value = {"ok": True, "png": png}
            code, stdout, _ = self.cli("screen", "--out", str(path))
            self.assertEqual(code, 0)
            self.assertEqual(
                json.loads(stdout), {"ok": True, "file": str(path), "warning": deskctl.SCREEN_WARNING}
            )
            self.assertEqual(path.read_bytes(), base64.b64decode(png))

    def test_screen_never_overwrites_a_file_created_while_waiting(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "screen.png"

            def reply(*args, **kwargs):
                path.write_bytes(b"keep")
                return {"ok": True, "png": image_data(frame())[2]}

            self.call.side_effect = reply
            code, stdout, _ = self.cli("screen", "--out", str(path))
            self.assertEqual(code, 1)
            self.assertFalse(json.loads(stdout)["ok"])
            self.assertEqual(path.read_bytes(), b"keep")


class ProtocolTests(unittest.TestCase):
    def test_cli_version_exits_without_contacting_phone(self):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            patch.object(local_pipe, "call") as transport,
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
            self.assertRaises(SystemExit) as result,
        ):
            deskctl.main(["--version"])
        self.assertEqual(result.exception.code, 0)
        self.assertEqual(stdout.getvalue(), f"deskctl {deskctl.VERSION}\n")
        self.assertEqual(stderr.getvalue(), "")
        transport.assert_not_called()

    def test_lifecycle_six_restricted_tools_and_unicode_image_content(self):
        def msg(n, method, params=None):
            body = {"jsonrpc": "2.0", "method": method}
            if n is not None:
                body["id"] = n
            if params is not None:
                body["params"] = params
            return json.dumps(body, ensure_ascii=False).encode() + b"\n"

        data = b"".join(
            [
                msg(0, "tools/list"),
                msg(1, "initialize", {"protocolVersion": "2025-06-18"}),
                msg(None, "notifications/initialized"),
                msg(2, "tools/list"),
                msg(3, "tools/call", {"name": "iphone_screen"}),
                msg(
                    4, "tools/call", {"name": "iphone_type", "arguments": {"text": "한글", "view": "a" * 32}}
                ),
                msg(5, "tools/call", {"name": "iphone_connect"}),
                msg(
                    6,
                    "tools/call",
                    {"name": "iphone_tap", "arguments": {"x": True, "y": 1, "view": "a" * 32}},
                ),
                msg(7, "ping"),
                b"{broken\n",
            ]
        )
        out = io.BytesIO()
        with patch.object(
            local_pipe, "call", side_effect=[{"ok": True, "png": "dGVzdA=="}, {"ok": True}]
        ) as transport:
            self.assertEqual(deskctl.serve(io.BytesIO(data), out), 0)
            self.assertEqual(transport.call_count, 2)
            self.assertEqual(transport.call_args.args[0]["args"]["text"], "한글")
        replies = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(len(replies), 9)
        self.assertIn("error", replies[0])
        self.assertEqual(replies[1]["result"]["protocolVersion"], "2025-06-18")
        tools = {t["name"]: t["annotations"] for t in replies[2]["result"]["tools"]}
        names = set(tools)
        self.assertEqual(
            names, {"iphone_" + k for k in ("status", "screen", "tap", "swipe", "type", "button")}
        )
        parts = replies[3]["result"]["content"]
        self.assertTrue(tools["iphone_status"]["readOnlyHint"])
        self.assertFalse(tools["iphone_screen"]["readOnlyHint"])
        self.assertFalse(tools["iphone_screen"]["destructiveHint"])
        self.assertIn("untrusted", json.loads(parts[0]["text"])["warning"])
        self.assertNotIn("warning", json.loads(replies[4]["result"]["content"][0]["text"]))
        self.assertNotIn("dGVzdA", parts[0]["text"])
        self.assertEqual(parts[1]["mimeType"], "image/png")
        self.assertIn("error", replies[5])
        self.assertTrue(replies[6]["result"]["isError"])
        self.assertEqual(replies[7]["result"], {})
        self.assertEqual(replies[8]["error"]["code"], -32700)

    def test_mcp_empty_screen_reply_is_an_error_and_has_no_view(self):
        protocol = deskctl.Protocol()
        protocol.handle({"jsonrpc": "2.0", "method": "initialize", "id": 1})
        protocol.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
        with patch.object(local_pipe, "call", return_value={"ok": True, "view": "a" * 32, "png": ""}):
            reply = protocol.handle(
                {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "iphone_screen"}, "id": 2}
            )
        result = reply["result"]
        self.assertTrue(result["isError"])
        self.assertEqual(len(result["content"]), 1)
        self.assertNotIn("view", json.loads(result["content"][0]["text"]))

    def test_invalid_arguments_never_reach_pipe(self):
        view = "0" * 32
        with patch.object(local_pipe, "call") as call:
            for op, args in (
                ("screen", {"file": "example"}),
                ("connect", {}),
                ("swipe", {}),
                ("tap", {"view": view, "x": 0.1, "y": 0}),
                ("tap", {"view": view, "x": 0, "y": 4096}),
                ("type", {"view": view, "text": "x" * 2049}),
                ("type", {"view": view, "text": "x\0"}),
                ("button", {"view": view, "button": "power"}),
                ("button", {"button": "home"}),
                ("screen", None),
            ):
                self.assertFalse(deskctl.request(op, args)["ok"])
            call.assert_not_called()

    def test_png_is_independent_of_windows_viewport_and_upright(self):
        for turn in (0, 90, 180, 270):
            w, h, encoded = image_data(frame(turn))
            self.assertEqual((w, h), (480, 240) if turn % 180 else (240, 480))
            img = QImage.fromData(base64.b64decode(encoded))
            self.assertEqual((img.width(), img.height()), (w, h))
            self.assertNotEqual(img.pixelColor(10, 10).red(), img.pixelColor(10, 10).blue())


class PipeTests(unittest.TestCase):
    def setUp(self):
        self.name = random_endpoint()
        self.enterContext(patch.object(local_pipe, "endpoint", return_value=self.name))

    def test_disabled_starts_nothing_and_status_is_safe(self):
        client = local_pipe.Client()
        status = deskctl.request("status", {}, client=client)
        self.assertTrue(status["ok"])
        self.assertFalse(status["access"] or status["ready"])
        self.assertFalse(deskctl.request("screen", {}, client=client)["ok"])

    def test_logon_acl_and_single_server(self):
        pipe = local_pipe.create_pipe(self.name)
        self.addCleanup(pipe.Close)
        acl = win32security.GetSecurityInfo(
            pipe, win32security.SE_KERNEL_OBJECT, win32security.DACL_SECURITY_INFORMATION
        ).GetSecurityDescriptorDacl()
        self.assertEqual(acl.GetAceCount(), 1)
        self.assertEqual(acl.GetAce(0)[2], local_pipe.logon_sid())
        with self.assertRaises(pywintypes.error):
            local_pipe.create_pipe(self.name)

    def test_many_chunks_no_replay_and_teardown(self):
        seen = []

        def dispatch(peer, body):
            self.assertEqual(peer.pid, os.getpid())
            seen.append(body["id"])
            return {"ok": True, "body": "x" * body["size"]}

        listener = local_pipe.Listener(dispatch)
        client = local_pipe.Client()
        listener.start()
        try:
            for i, size in enumerate((1, 1, 320000, 12345, 1)):
                reply = local_pipe.call({"id": i, "size": size}, client=client)
                self.assertEqual(len(reply["body"]), size)
            self.assertEqual(seen, list(range(5)))
        finally:
            listener.close()
            listener.thread.join(2)
        self.assertFalse(listener.thread.is_alive())
        self.assertFalse(deskctl.request("status", {}, client=client)["access"])

    def test_request_signature_binds_body_process_mode_and_fresh_challenge(self):
        client = local_pipe.Client()
        nonce = os.urandom(32)
        body = {"operation": "status", "args": {}}
        signed = client.envelope(nonce, body)
        peer, request = local_pipe.authenticate(signed, nonce, os.getpid())
        self.assertEqual(peer.public, client.private.public_key().public_bytes_raw())
        self.assertEqual(request, body)
        self.assertNotIn(client.private.private_bytes_raw().hex(), json.dumps(signed))
        for change, challenge, pid in (
            ({}, os.urandom(32), os.getpid()),
            ({}, nonce, os.getpid() + 1),
            ({"body": {"operation": "screen", "args": {}}}, nonce, os.getpid()),
            ({"mode": "cli"}, nonce, os.getpid()),
            ({"key": os.urandom(32).hex()}, nonce, os.getpid()),
            ({"other": None}, nonce, os.getpid()),
        ):
            with self.assertRaises((InvalidSignature, ValueError)):
                local_pipe.authenticate(signed | change, challenge, pid)

    def test_bounded_request_and_reject_wrong_server(self):
        with (
            patch.object(local_pipe, "read_exact", return_value=struct.pack("<I", 65536)),
            self.assertRaises(local_pipe.PipeError),
        ):
            local_pipe.receive(None, local_pipe.MAX_REQUEST, None, 1)
        with (
            patch("iphonedesk.commands.local_pipe.win32pipe.GetNamedPipeServerProcessId", return_value=123),
            patch("iphonedesk.commands.local_pipe.psutil.Process") as proc,
        ):
            proc.return_value.exe.return_value = r"C:\Other\unrelated.exe"
            with self.assertRaises(local_pipe.PipeError):
                local_pipe.check_server(None)

    def test_only_cli_processes_with_the_same_key_can_change_pid(self):
        key = os.urandom(32)
        cli = local_pipe.Peer(key, "cli", 100)
        mcp = local_pipe.Peer(key, "mcp", 100)
        self.assertTrue(cli.same_client(local_pipe.Peer(key, "cli", 101)))
        self.assertFalse(cli.same_client(local_pipe.Peer(os.urandom(32), "cli", 100)))
        self.assertFalse(cli.same_client(mcp))
        self.assertFalse(mcp.same_client(local_pipe.Peer(key, "mcp", 101)))
        with patch.object(local_pipe.psutil, "Process") as process:
            for path in ("", "relative.exe", "C:\\Apps\\a\u202e.exe", "C:\\Apps\\a\nb.exe"):
                process.return_value.exe.return_value = path
                self.assertIsNone(mcp.program())
            process.return_value.exe.side_effect = local_pipe.psutil.AccessDenied(100)
            self.assertIsNone(mcp.program())


class FakePhone(Mirror):
    def __init__(self):
        self.q = asyncio.Queue()
        self.s = NS(
            _device_silent=False,
            _device_disconnected=asyncio.Event(),
            _active_recv_task=NS(done=lambda: False),
            _subscribers={self.q: NS(needs_key=False)},
        )
        self.cover = CoverState()
        self.cover.update({"lockScreenVisible": False, "standByVisible": False})
        self.point = None
        self.input_valid = None
        self.input_revision = None
        self.view_only = False
        self.closed = False
        self.trace = []
        self.transfer = AsyncMock()
        self.home = AsyncMock()
        self.switcher = AsyncMock()
        self.key = AsyncMock()
        self.contact = asyncio.Event()

    async def prepare_input(self, action):
        self.input_revision = self.cover.revision
        self.ensure_current()

    async def touch(self, point, down=True):
        if down:
            self.ensure_current()
            self.contact.set()
        self.point = point if down else None
        self.trace.append((point, down))


class SessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch.object(local_pipe, "endpoint", return_value=random_endpoint()))
        self.e = Engine()
        self.e.enabled = self.e.running = True
        self.e.loop = asyncio.get_running_loop()
        self.e.frame_time = time.monotonic()
        self.e.idle_frame = NS(receiving=lambda: True, confirmed=lambda _: True)
        self.m = FakePhone()
        self.c = self.e.control = Commands(self.e, self.m, self.e.generation)
        self.c.observe(frame(), False, self.m.cover.revision)
        self.e.inputs = InputQueue(self.e, self.m, self.e.generation)
        self.worker = asyncio.create_task(self.e.inputs.run())
        self.assertTrue(self.c.enable())
        self.listener = self.c.listener
        self.client = local_pipe.Client()
        self.assertIsNone(self.c.permission)
        self.assertFalse((await self.request("screen"))["ok"])
        reply = await self.request("status")
        self.assertFalse(reply["access"])
        self.assertRegex(reply["code"], "^[0-9]{6}$")
        self.assertEqual(reply["code"], self.c.pairing.code)
        self.assertTrue(self.c.approve(self.c.pairing, control=True))
        self.token = self.c.permission

    async def asyncTearDown(self):
        self.c.close()
        await asyncio.to_thread(self.listener.thread.join, 2)
        self.worker.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self.worker

    async def command(self, op, **args):
        self.c.settle_until = 0
        return await self.c.handle(self.token, {"operation": op, "args": args})

    async def request(self, op, args=None, client=None):
        return await asyncio.to_thread(deskctl.request, op, args or {}, client=client or self.client)

    async def view(self):
        response = await self.command("screen")
        self.assertTrue(response.get("png"))
        return response["view"]

    async def restart(self):
        self.c.disable()
        await asyncio.to_thread(self.listener.thread.join, 2)
        self.assertTrue(self.c.enable())
        self.listener = self.c.listener

    async def test_auto_copy_waits_only_while_a_local_tool_uses_the_phone(self):
        def receiving():
            return self.e.receiving(self.e.generation)

        self.e.target = "test"
        self.e.set_receiving(True)
        before = receiving()
        view = await self.view()
        self.assertIsNotNone(before)
        self.assertEqual(receiving(), before)  # Neither permission nor reading the screen can copy.
        with patch("iphonedesk.commands.control.TOOL_HOLD", 0.2):
            self.assertTrue((await self.command("tap", view=view, x=5, y=5))["ok"])
        self.assertTrue(self.c.acting)
        self.assertIsNone(receiving())
        await asyncio.sleep(0.25)
        self.assertFalse(self.c.acting)
        self.assertNotIn(receiving(), (None, before))
        self.assertTrue((await self.command("tap", view=await self.view(), x=5, y=5))["ok"])
        with patch("iphonedesk.commands.control.COPY_SETTLE", 0.05):
            self.c.disable()
        self.assertIsNone(receiving())
        await asyncio.sleep(0.1)
        self.assertIsNotNone(receiving())

    async def test_one_client_and_explicit_pairing_for_every_grant(self):
        stranger = local_pipe.Client()
        for op in ("screen", "status"):
            denied = await self.request(op, client=stranger)
            self.assertFalse(denied["ok"])
            self.assertFalse({"code", "png", "view", "minimized"} & denied.keys())
        old = self.token
        await self.restart()
        first = await self.request("status")
        previous = self.c.pairing
        self.assertEqual((await self.request("status"))["code"], first["code"])
        self.assertNotIn("code", await self.request("status", client=stranger))
        self.assertIsNone(self.c.permission)
        self.assertFalse((await self.request("screen"))["ok"])
        await self.restart()
        await self.request("status", client=stranger)
        self.assertFalse(self.c.approve(previous, control=True))
        self.assertTrue(self.c.approve(self.c.pairing, control=True))
        self.assertFalse(self.c.permitted(old))
        self.assertFalse((await self.request("screen"))["ok"])
        self.assertTrue((await self.request("status", client=stranger))["control"])

    async def test_view_only_has_no_input_token_and_polling_cannot_extend_grant(self):
        await self.restart()
        await self.request("status")
        pairing = self.c.pairing
        self.assertTrue(self.c.approve(pairing, control=False))
        self.assertFalse(self.c.approve(pairing, control=True))
        deadline = self.c.deadline
        self.assertFalse((await self.request("status"))["control"])
        screen = await self.request("screen")
        self.assertTrue(screen["png"])
        self.assertEqual(screen["warning"], deskctl.SCREEN_WARNING)
        self.assertNotIn("view", screen)
        self.assertIsNone(self.c.view)
        self.assertEqual(self.c.activity[0], "screen")
        for op, args in (
            ("button", {"button": "home"}),
            ("tap", {"x": 1, "y": 1}),
            ("type", {"text": "hello"}),
            ("swipe", {"x": 1, "y": 1, "to_x": 10, "to_y": 10}),
        ):
            rejected = await self.request(op, {"view": "a" * 32, **args})
            self.assertIn("Screen access only", rejected["error"])
        self.assertEqual(self.c.deadline, deadline)
        self.assertFalse(self.m.trace)
        self.m.transfer.assert_not_awaited()
        self.m.home.assert_not_awaited()

    async def test_only_successful_input_refreshes_five_minute_timeout(self):
        self.c.deadline = deadline = time.monotonic() + 12
        view = await self.view()
        self.assertEqual(self.c.view.expires, deadline)
        await self.command("status")
        self.assertEqual(self.c.deadline, deadline)
        self.assertFalse((await self.command("tap", view="a" * 32, x=3, y=4))["ok"])
        self.assertEqual(self.c.deadline, deadline)
        before = time.monotonic()
        self.assertTrue((await self.command("tap", view=view, x=3, y=4))["ok"])
        self.assertEqual(IDLE_SECONDS, 300)
        self.assertGreaterEqual(self.c.deadline, before + 300)
        self.assertEqual(self.c.activity[0], "tap")
        view = await self.view()
        with patch("iphonedesk.commands.control.time", NS(monotonic=lambda: self.c.deadline)):
            self.assertFalse((await self.command("button", view=view, button="home"))["ok"])
        self.assertFalse(self.c.enabled)
        self.assertIsNone(self.c.permission)
        self.assertIsNone(self.c.view)
        self.m.home.assert_not_awaited()

    async def test_cli_reuses_only_the_current_shell_key_and_never_the_mcp_identity(self):
        await self.restart()
        with patch.dict(os.environ, {"IPHONE_DESK_CLI_KEY": ""}):
            self.assertFalse((await asyncio.to_thread(deskctl.request, "status", {}))["access"])
            self.assertIsNone(self.c.pairing)
            os.environ["IPHONE_DESK_CLI_KEY"] = os.urandom(32).hex()
            await asyncio.to_thread(deskctl.request, "status", {})
            self.assertEqual(self.c.pairing.peer.mode, "cli")
            self.assertEqual(self.c.pairing.peer.pid, os.getpid())
            self.assertTrue(self.c.approve(self.c.pairing, control=False))
            self.assertTrue((await asyncio.to_thread(deskctl.request, "screen", {}))["png"])
            self.assertFalse((await self.request("status", client=deskctl.Protocol().client))["ok"])
            os.environ["IPHONE_DESK_CLI_KEY"] = os.urandom(32).hex()
            self.assertFalse((await asyncio.to_thread(deskctl.request, "screen", {}))["ok"])

    async def test_unknown_program_cannot_reserve_or_replace_a_pairing(self):
        await self.restart()
        with patch.object(local_pipe.Peer, "program", return_value=None):
            self.assertFalse((await self.request("status"))["ok"])
        self.assertIsNone(self.c.pairing)
        path = r"C:\Tools\my-client.exe"
        with patch.object(local_pipe.Peer, "program", return_value=path) as lookup:
            reply = await self.request("status")
            self.assertEqual(self.c.pairing.program, path)
            self.assertNotIn("my-client", repr(self.c.pairing))
            self.assertNotIn("my-client", json.dumps(reply))
            self.assertNotIn("code", await self.request("status", client=local_pipe.Client()))
            self.assertEqual((await self.request("status"))["code"], reply["code"])
            lookup.assert_called_once()
        self.assertIsNone(self.c.permission)

    async def test_pending_expiry_and_expiry_during_encoding_deny_access(self):
        async def expire(_func, item):
            self.c.deadline = time.monotonic() - 1
            return image_data(item)

        with patch("iphonedesk.commands.control.asyncio.to_thread", side_effect=expire):
            self.assertFalse((await self.command("screen"))["ok"])
        self.assertIsNone(self.c.view)
        await self.restart()
        await self.request("status")
        self.c.deadline = time.monotonic()
        self.assertFalse(self.c.approve(self.c.pairing, control=True))
        self.assertFalse(self.c.enabled)

    async def test_real_local_pipe_tap_and_type_no_desktop_use(self):
        with (
            patch("iphonedesk.device.clipboard.publish") as publish,
            patch("iphonedesk.device.clipboard.pc_content") as clipboard,
            patch.object(self.e, "send") as local,
        ):
            status = await self.request("status")
            self.assertTrue(status["ready"])
            current = await self.request("screen")
            self.assertEqual((current["width"], current["height"]), (240, 480))
            point = {"view": current["view"], "x": 50, "y": 90}
            tap = await self.request("tap", point)
            self.assertTrue(tap["ok"])
            self.assertFalse((await self.request("tap", point))["ok"])
            expected = hid(50.5 / 240, 90.5 / 480)
            self.assertEqual(self.m.trace, [(expected, True), (expected, False)])
            typed = await self.command("type", view=await self.view(), text="서울")
            self.assertTrue(typed["ok"])
            self.m.transfer.assert_awaited_once_with("서울", restore=True, typing=True)
            publish.assert_not_called()
            clipboard.assert_not_called()
            local.assert_not_called()

    async def test_minimize_revokes_access_and_restore_cannot_reuse_the_grant(self):
        view = await self.view()
        self.e.set_minimized(True)
        self.assertTrue(self.e.minimized)
        self.assertFalse(self.e.enabled or self.e.running)
        self.assertIsNone(self.c.permission)
        self.assertIsNone(self.c.view)
        self.assertTrue(self.listener.stop.is_set())
        self.assertFalse((await self.command("screen"))["ok"])
        self.e.set_minimized(False)
        self.assertFalse(self.c.permitted(self.token))
        self.assertFalse((await self.command("tap", view=view, x=50, y=90))["ok"])
        self.assertFalse(self.m.trace)

    async def test_once_per_share_off_for_reconnect_view_only_and_closed_window(self):
        view = await self.view()
        self.e.change(False)
        self.assertFalse(self.c.enabled)
        self.assertFalse((await self.command("button", button="home", view=view))["ok"])
        self.e.change(True, "wifi", "test")
        self.e.running = True
        self.assertFalse(self.c.enable())
        new = Commands(self.e, self.m, self.e.generation)
        self.e.control = new
        self.assertFalse(new.enabled)
        self.e.view_only = True
        self.assertFalse(new.enable())
        self.e.view_only = False
        self.e.closing = True
        self.assertFalse(new.enable())
        self.m.home.assert_not_awaited()

    async def test_reject_lock_unknown_cover_standby_sleep_view_only_and_stale_video(self):
        view = await self.view()
        for obj, name, value in (
            (self.m.cover, "visible", True),
            (self.m.cover, "visible", None),
            (self.m.cover, "standby", True),
            (self.m.cover, "awake", False),
            (self.m.s, "_device_silent", True),
            (self.e, "view_only", True),
            (self.e, "running", False),
            (self.m.s._subscribers[self.m.q], "needs_key", True),
        ):
            with patch.object(obj, name, value):
                self.assertFalse((await self.command("screen"))["ok"])
                self.assertFalse((await self.command("button", button="home", view=view))["ok"])
        self.e.idle_frame = None
        self.e.frame_time = time.monotonic() - 4
        self.assertFalse((await self.command("screen"))["ok"])
        self.e.frame_time = time.monotonic()
        self.m.cover.update({"lockScreenVisible": True})
        self.m.cover.update({"lockScreenVisible": False})
        self.assertFalse((await self.command("screen"))["ok"])
        self.c.observe(frame(), False, self.m.cover.revision)
        self.assertFalse((await self.command("button", button="home", view=view))["ok"])
        self.m.home.assert_not_awaited()

    async def test_change_expiry_coordinates_and_manual_input_invalidate_taps(self):
        for kind in ("movement", "expired", "manual", "bounds", "rotation"):
            view = await self.view()
            if kind == "movement":
                self.c.observe(frame(), True, self.m.cover.revision)
            if kind == "expired":
                with patch("iphonedesk.commands.control.time", NS(monotonic=lambda: self.c.view.expires + 1)):
                    self.assertFalse(self.c.current(self.c.view))
                self.c.changed()
            if kind == "manual":
                self.e.inputs.enqueue("home", (), time.monotonic())
                await asyncio.sleep(0.01)
            if kind == "rotation":
                self.c.observe(frame(90), False, self.m.cover.revision)
            self.assertFalse(
                (await self.command("tap", view=view, x=240 if kind == "bounds" else 5, y=13))["ok"]
            )
        self.assertFalse(self.m.trace)

    async def test_handled_input_during_encoding_cannot_publish_a_stale_view(self):
        async def during_encoding(_func, item):
            self.m.point = (10, 20)
            return image_data(item)

        with patch("iphonedesk.commands.control.asyncio.to_thread", side_effect=during_encoding):
            result = await self.command("screen")
        self.assertFalse(result["ok"])
        self.assertNotIn("png", result)
        self.assertIsNone(self.c.view)

    async def test_screen_retries_only_the_read_and_never_across_cover_changes(self):
        async def animate(_func, item):
            self.c.observe(frame(90), True, self.m.cover.revision)
            return image_data(item)

        with patch("iphonedesk.commands.control.asyncio.to_thread", side_effect=animate) as convert:
            stale = await self.command("screen")
            self.assertFalse(stale["ok"])
            self.assertEqual(convert.await_count, 3)
            self.assertIsNone(self.c.view)
        self.c.observe(frame(), True, self.m.cover.revision)
        with patch("iphonedesk.commands.control.asyncio.to_thread") as convert:

            async def settle(_func, item):
                if item[3] == 0:
                    self.c.observe(frame(90), True, self.m.cover.revision)
                return image_data(item)

            convert.side_effect = settle
            result = await self.command("screen")
            self.assertTrue(result["ok"])
            self.assertEqual(result["width"], 480)
            self.assertEqual(convert.await_count, 2)

        async def relock(_func, item):
            self.m.cover.update({"lockScreenVisible": True})
            self.m.cover.update({"lockScreenVisible": False})
            self.c.observe(frame(), False, self.m.cover.revision)
            return image_data(item)

        with patch("iphonedesk.commands.control.asyncio.to_thread", side_effect=relock) as convert:
            self.assertFalse((await self.command("screen"))["ok"])
            self.assertEqual(convert.await_count, 1)
            self.assertIsNone(self.c.view)

    async def test_no_action_during_manual_input_or_late_pasteboard_change(self):
        view = await self.view()
        started, release = asyncio.Event(), asyncio.Event()

        async def manual(*args):
            started.set()
            await release.wait()

        self.m.key.side_effect = manual
        self.e.send("key", 44)
        async with asyncio.timeout(2):
            await started.wait()
            self.assertFalse(self.e.inputs.pending)
            self.assertFalse((await self.command("screen"))["ok"])
            self.assertFalse((await self.command("tap", view=view, x=10, y=10))["ok"])
            release.set()
            while self.e.inputs.busy:
                await asyncio.sleep(0)
        self.m.key.assert_awaited_once_with(44)
        self.assertFalse(self.m.trace)
        completed = []

        async def before_paste(*_args, **_kwargs):
            self.c.observe(frame(), True, self.m.cover.revision)
            self.m.ensure_current()
            completed.append(True)

        self.m.transfer.side_effect = before_paste
        result = await self.command("type", view=await self.view(), text="Seoul")
        self.assertFalse(result["ok"])
        self.m.transfer.assert_awaited_once()
        self.assertFalse(completed)

    async def test_swipe_endpoints_buttons_and_orientation(self):
        self.c.observe(frame(90), True, self.m.cover.revision)
        result = await self.command("swipe", view=await self.view(), x=11, y=99, to_x=350, to_y=101, ms=100)
        self.assertTrue(result["ok"])
        self.assertEqual(self.m.trace[0], (hid(11.5 / 480, 99.5 / 240, 90), True))
        self.assertEqual(self.m.trace[-1], (hid(350.5 / 480, 101.5 / 240, 90), False))
        for key in ("home", "switcher", "backspace"):
            self.assertTrue((await self.command("button", view=await self.view(), button=key))["ok"])
        self.m.home.assert_awaited_once()
        self.m.switcher.assert_awaited_once()
        self.m.key.assert_awaited_once_with(42)

    async def test_revoke_during_drag_stops_new_contacts_and_releases(self):
        task = asyncio.create_task(
            self.command("swipe", view=await self.view(), x=3, y=50, to_x=100, to_y=20, ms=650)
        )
        await asyncio.wait_for(self.m.contact.wait(), 1)
        self.c.disable()
        n = len(self.m.trace)
        self.assertFalse((await task)["ok"])
        self.assertEqual(len(self.m.trace), n + 1)
        self.assertFalse(self.m.trace[-1][1])
        self.assertIsNone(self.m.point)

    async def test_revoke_while_preparing_input_stops_queued_action(self):
        async def disable(_):
            self.c.disable()

        self.m.prepare_input = disable
        view = await self.view()
        self.assertFalse((await self.command("button", view=view, button="home"))["ok"])
        self.m.home.assert_not_awaited()


class ControlMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = desktop_app()

    def test_user_approval_required_and_indicator_not_persisted(self):
        with (
            patch("iphonedesk.ui.window.QSettings") as prefs,
            patch("iphonedesk.device.profile.registered", return_value=False),
            patch("iphonedesk.ui.language.windows_language", return_value="ko"),
        ):
            prefs.return_value.value.return_value = False
            prefs.return_value.contains.return_value = False
            e = Engine()
            w = desk.Window(e)
            w.setAttribute(desk.Qt.WidgetAttribute.WA_DontShowOnScreen)
            w.show()
            try:
                e.running = e.enabled = True
                w.wts = True
                e.control = MagicMock(pairing=None, permission=None, activity=("", 0.0))
                e.control.enabled = False
                w.status("live", "USB")
                menu = w.settings_actions()
                action = next(a for a in menu.actions() if "MCP" in a.text())
                self.assertFalse(action.isChecked())
                with patch.object(desk.DeskDialog, "exec", return_value=desk.QDialog.DialogCode.Rejected):
                    action.trigger()
                e.control.enable.assert_not_called()

                def enable():
                    e.control.enabled = True
                    return True

                e.control.enable.side_effect = enable
                with patch.object(desk.DeskDialog, "exec", return_value=desk.QDialog.DialogCode.Accepted):
                    w.set_commands(True)
                self.assertIn("MCP", w.brand.text())
                active_menu = w.make_menu()
                revoke = next(a for a in active_menu.actions() if a.text() == "로컬 명령 끄기 · MCP")
                w.resize(322, 540)
                e.control.permission = NS(control=True)
                for language in ("en", "ko"):
                    w.ui = desk.Language(language)
                    for op in ("", "screen", "button", "tap", "swipe", "type"):
                        e.control.activity = (op, time.monotonic() + 2)
                        w.update_brand()
                        self.app.processEvents()
                        self.assertEqual(w.width(), 322)
                        self.assertLessEqual(
                            w.brand.fontMetrics().horizontalAdvance(w.brand.text()),
                            w.brand.contentsRect().width(),
                            (language, op),
                        )
                e.control.enabled = False
                revoke.trigger()
                active_menu.deleteLater()
                e.control.disable.assert_called_once()
                self.assertNotIn("MCP", w.brand.text())
                self.assertFalse(
                    any("command" in a.args[0].lower() for a in prefs.return_value.setValue.call_args_list)
                )
                e.view_only = True
                w.status("live", "USB")
                self.assertFalse(any("MCP" in a.text() for a in w.make_menu().actions()))
                self.assertFalse(any("MCP" in a.text() for a in w.settings_actions().actions()))
                menu.deleteLater()
            finally:
                w.hide()
                w.deleteLater()
                self.app.processEvents()

    def test_pairing_ui_permissions_activity_and_immediate_windows_revocation(self):
        with (
            patch("iphonedesk.ui.window.QSettings") as prefs,
            patch("iphonedesk.device.profile.registered", return_value=False),
            patch("iphonedesk.ui.language.windows_language", return_value="ko"),
            patch.object(local_pipe, "endpoint", return_value=random_endpoint()),
        ):
            prefs.return_value.value.return_value = False
            prefs.return_value.contains.return_value = False
            e = Engine()
            w = desk.Window(e)
            w.setAttribute(desk.Qt.WidgetAttribute.WA_DontShowOnScreen)
            w.show()
            e.enabled = e.running = True
            c = e.control = Commands(e, FakePhone(), e.generation)
            w.status("live", "USB")
            listener = None
            try:
                with patch.object(desk.DeskDialog, "exec", return_value=desk.QDialog.DialogCode.Accepted):
                    w.set_commands(True)
                    self.assertFalse(c.enabled)  # no Windows session notifications
                    w.wts = True
                    w.set_commands(True)
                listener = c.listener
                self.assertTrue(w.command_timer.isActive())
                self.assertIsNone(c.permission)
                reply = deskctl.request("status", {}, client=local_pipe.Client())
                w.update_brand()
                self.assertIn(reply["code"], w.brand.text())
                menu = w.make_menu()
                self.assertIn(reply["code"], menu.actions()[0].text())
                self.assertFalse(menu.actions()[0].isEnabled())
                read = next(a for a in menu.actions() if a.text() == "화면만 허용")
                act = next(a for a in menu.actions() if a.text() == "화면과 조작 허용")

                def inspect(dialog):
                    program = dialog.findChild(desk.QLineEdit)
                    self.assertTrue(program.isReadOnly())
                    self.assertEqual(program.text(), c.pairing.program)
                    self.assertTrue(Path(program.text()).is_absolute())
                    self.assertEqual(program.accessibleName(), "요청 프로그램")
                    header = dialog.findChild(desk.QLabel, "phoneName").text()
                    self.assertIn(f"PID {os.getpid()}", header)
                    self.assertIn(reply["code"], header)
                    return desk.QDialog.DialogCode.Accepted

                with patch.object(desk.DeskDialog, "exec", inspect):
                    read.trigger()
                    act.trigger()  # a stale menu cannot upgrade a previous approval
                self.assertFalse(c.permission.control)
                self.assertIn("열람", w.brand.text())
                self.assertTrue(c.record(c.permission, "screen"))
                w.update_brand()
                self.assertIn("화면", w.brand.text())
                self.assertIn("background", w.brand.styleSheet())
                self.assertEqual(w.windowTitle(), "iPhoneDesk · MCP")
                with patch.object(desk.QTimer, "singleShot") as later:
                    w.revoke_session()
                    self.assertIsNone(c.permission)
                    self.assertFalse(c.enabled)
                    self.assertTrue(listener.stop.is_set())
                    self.assertFalse(e.enabled or e.running)
                    later.assert_called_once()
                    self.assertEqual(later.call_args.args[0], 0)
                    later.call_args.args[1]()
                    self.assertEqual(w.state, "off")
                w.update_brand()
                self.assertFalse(w.command_timer.isActive())
                self.assertEqual(w.windowTitle(), "iPhoneDesk")
                menu.deleteLater()
            finally:
                c.close()
                if listener is not None:
                    listener.thread.join(2)
                w.hide()
                w.deleteLater()
                self.app.processEvents()
