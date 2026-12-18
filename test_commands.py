"""All tests use synthetic pixels and a fake phone, never a user's command endpoint."""

import asyncio
import base64
import contextlib
import io
import json
import struct
import time
import unittest
import uuid
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock, patch

import av
import pywintypes
import win32security
from PySide6.QtGui import QImage

import desk
import deskctl
import local_pipe
from engine import Engine
from link import CoverState, Mirror, hid
from phone_commands import Commands, image_data
from picture import Picture, scale_rgb


def random_endpoint():
    return r"\\.\pipe\iPhoneDesk-tests-" + uuid.uuid4().hex


def frame(angle=0):
    f = av.VideoFrame(240, 480, "yuv420p")
    for p, c in zip(f.planes, (92, 164, 72), strict=True):
        p.update(bytes([c]) * p.buffer_size)
    return Picture(f, scale_rgb(f, (60, 120))), 240, 480, angle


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
        names = {t["name"] for t in replies[2]["result"]["tools"]}
        self.assertEqual(
            names, {"iphone_" + k for k in ("status", "screen", "tap", "swipe", "type", "button")}
        )
        parts = replies[3]["result"]["content"]
        self.assertNotIn("dGVzdA", parts[0]["text"])
        self.assertEqual(parts[1]["mimeType"], "image/png")
        self.assertIn("error", replies[5])
        self.assertTrue(replies[6]["result"]["isError"])
        self.assertEqual(replies[7]["result"], {})
        self.assertEqual(replies[8]["error"]["code"], -32700)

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
        status = deskctl.request("status", {})
        self.assertTrue(status["ok"])
        self.assertFalse(status["access"] or status["ready"])
        self.assertFalse(deskctl.request("screen", {})["ok"])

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

        def dispatch(body):
            seen.append(body["id"])
            return {"ok": True, "body": "x" * body["size"]}

        listener = local_pipe.Listener(dispatch)
        listener.start()
        try:
            for i, size in enumerate((1, 1, 320000, 12345, 1)):
                reply = local_pipe.call({"id": i, "size": size})
                self.assertEqual(len(reply["body"]), size)
            self.assertEqual(seen, list(range(5)))
        finally:
            listener.close()
            listener.thread.join(2)
        self.assertFalse(listener.thread.is_alive())
        self.assertFalse(deskctl.request("status", {})["access"])

    def test_bounded_request_and_reject_wrong_server(self):
        with (
            patch.object(local_pipe, "read_exact", return_value=struct.pack("<I", 65536)),
            self.assertRaises(local_pipe.PipeError),
        ):
            local_pipe.receive(None, local_pipe.MAX_REQUEST, None, 1)
        with (
            patch("local_pipe.win32pipe.GetNamedPipeServerProcessId", return_value=123),
            patch("local_pipe.psutil.Process") as proc,
        ):
            proc.return_value.exe.return_value = r"C:\Other\unrelated.exe"
            with self.assertRaises(local_pipe.PipeError):
                local_pipe.check_server(None)


class FakePhone:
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

    ensure_current = Mirror.ensure_current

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
        self.e.available = asyncio.Event()
        self.e.frame_time = time.monotonic()
        self.e.idle_frame = NS(confirmed=lambda _: True)
        self.m = FakePhone()
        self.c = self.e.control = Commands(self.e, self.m, self.e.generation)
        self.c.observe(frame(), False, self.m.cover.revision)
        self.worker = asyncio.create_task(self.e.inputs(self.m))
        self.assertTrue(self.c.enable())
        self.listener = self.c.listener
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

    async def view(self):
        response = await self.command("screen")
        self.assertTrue(response.get("png"))
        return response["view"]

    async def test_real_local_pipe_minimized_tap_and_type_no_desktop_use(self):
        self.e.set_minimized(True)
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        with (
            patch("phone_clipboard.publish") as publish,
            patch("desk.pc_content") as clipboard,
            patch.object(self.e, "send") as local,
        ):
            status = await asyncio.to_thread(deskctl.request, "status", {})
            self.assertTrue(status["ready"] and status["minimized"])
            current = await asyncio.to_thread(deskctl.request, "screen", {})
            self.assertEqual((current["width"], current["height"]), (240, 480))
            point = {"view": current["view"], "x": 50, "y": 90}
            tap = await asyncio.to_thread(deskctl.request, "tap", point)
            self.assertTrue(tap["ok"])
            self.assertFalse((await asyncio.to_thread(deskctl.request, "tap", point))["ok"])
            expected = hid(50.5 / 240, 90.5 / 480)
            self.assertEqual(self.m.trace, [(expected, True), (expected, False)])
            typed = await self.command("type", view=await self.view(), text="서울")
            self.assertTrue(typed["ok"])
            self.m.transfer.assert_awaited_once_with("서울", restore=True, typing=True)
            publish.assert_not_called()
            clipboard.assert_not_called()
            local.assert_not_called()
        self.assertTrue(self.e.minimized)
        self.assertFalse(self.e.can_control(self.e.generation))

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
                with patch("phone_commands.time", NS(monotonic=lambda: self.c.view.expires + 1)):
                    self.assertFalse(self.c.current(self.c.view))
                self.c.changed()
            if kind == "manual":
                self.e.enqueue(self.e.generation, "home", (), time.monotonic())
                await asyncio.sleep(0.01)
            if kind == "rotation":
                self.c.observe(frame(90), False, self.m.cover.revision)
            self.assertFalse(
                (await self.command("tap", view=view, x=240 if kind == "bounds" else 5, y=13))["ok"]
            )
        self.assertFalse(self.m.trace)

    async def test_screen_retries_only_the_read_and_never_across_cover_changes(self):
        async def animate(_func, item):
            self.c.observe(frame(90), True, self.m.cover.revision)
            return image_data(item)

        with patch("phone_commands.asyncio.to_thread", side_effect=animate) as convert:
            stale = await self.command("screen")
            self.assertFalse(stale["ok"])
            self.assertEqual(convert.await_count, 3)
            self.assertIsNone(self.c.view)
        self.c.observe(frame(), True, self.m.cover.revision)
        with patch("phone_commands.asyncio.to_thread") as convert:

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

        with patch("phone_commands.asyncio.to_thread", side_effect=relock) as convert:
            self.assertFalse((await self.command("screen"))["ok"])
            self.assertEqual(convert.await_count, 1)
            self.assertIsNone(self.c.view)

    async def test_no_action_during_manual_input_or_late_pasteboard_change(self):
        view = await self.view()
        with patch.object(self.e, "manual_active", True):
            self.assertFalse((await self.command("screen"))["ok"])
            self.assertFalse((await self.command("tap", view=view, x=10, y=10))["ok"])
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
        cls.app = desk.QApplication.instance() or desk.QApplication([])
        cls.app.setStyle("Fusion")

    def test_user_approval_required_and_indicator_not_persisted(self):
        with (
            patch("desk.QSettings") as prefs,
            patch("wireless.registered", return_value=False),
            patch("language.windows_language", return_value="ko"),
        ):
            prefs.return_value.value.return_value = False
            prefs.return_value.contains.return_value = False
            e = Engine()
            w = desk.Window(e)
            w.setAttribute(desk.Qt.WidgetAttribute.WA_DontShowOnScreen)
            w.show()
            try:
                e.running = e.enabled = True
                e.control = MagicMock()
                e.control.enabled = False
                w.status("live", "USB")
                menu = w.make_menu()
                controls = next(a.menu() for a in menu.actions() if a.text() == "입력 설정")
                action = next(a for a in controls.actions() if "MCP" in a.text())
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
                e.control.enabled = False
                w.set_commands(False)
                e.control.disable.assert_called_once()
                self.assertNotIn("MCP", w.brand.text())
                self.assertFalse(
                    any("command" in a.args[0].lower() for a in prefs.return_value.setValue.call_args_list)
                )
                e.view_only = True
                w.status("live", "USB")
                self.assertFalse(any("MCP" in a.text() for a in w.make_menu().actions()))
                menu.deleteLater()
            finally:
                w.hide()
                w.deleteLater()
                self.app.processEvents()
