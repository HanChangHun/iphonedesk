"""Offline checks for clipboard transfers and restoration. The Windows clipboard and the phone are both test doubles."""

import asyncio
import struct
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

from pymobiledevice3.remote.core_device.pasteboard_service import data_item, text_item
from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QImage

from iphonedesk.device import clipboard as sync
from iphonedesk.device import wireless
from iphonedesk.device.link import Mirror, NotReady, device_hash
from iphonedesk.ui import picker as desk_picker
from tests.fixtures import WindowTestCase, app_screen, service_context, stop_task, video_frame


def snapshot(change, item=None, **flags):
    return {
        "pasteboard": {
            "items": [item or text_item("example")],
            "metadata": {"nonce": 31, "changeCount": change, **flags},
        }
    }


def promised(n, uti="public.utf8-plain-text", size=9):
    return snapshot(n, {"types": [uti], "data": {uti: {"isPromised": True, "size": size}}})


def encoded(fmt):
    image = QImage(17, 21, QImage.Format.Format_ARGB32)
    image.fill(0xFF443399)
    data = QByteArray()
    out = QBuffer(data)
    if not out.open(QIODevice.OpenModeFlag.WriteOnly) or not image.save(out, fmt):
        raise ValueError("Cannot encode test fixture")
    return bytes(data)


def clipboard(text, change):
    return {"pasteboard": {"items": [text_item(text)], "metadata": {"nonce": 1, "changeCount": change}}}


class ClipboardTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.m = object.__new__(Mirror)
        self.m.cover = app_screen()
        self.send = AsyncMock()
        self.m.s = NS(
            _ensure_keyboard=AsyncMock(), _kb_service_id=8, _rsd=None, _uhs=NS(send_keyboard=self.send)
        )
        self.ctx, self.pb = service_context()
        self.prev, self.ours = clipboard("before", 4), clipboard("한글 test", 5)
        self.pb.set_text.return_value = self.ours
        self.enterContext(patch("iphonedesk.device.link.PasteboardService", return_value=self.ctx))

    async def test_temporary_paste_never_resolves_or_replaces_protected_phone_content(self):
        private = promised(4)
        private["pasteboard"]["sourceMetadata"] = {"isLocalOnly": True}
        hidden = promised(4)
        hidden["pasteboard"]["items"][0]["data"]["org.nspasteboard.ConcealedType"] = {}
        for sample in (
            snapshot(4, localOnly=True),
            snapshot(4, expirationDate=123),
            {**promised(4), "sourceMetadata": {"concealed": True}},
            private,
            hidden,
        ):
            self.pb.get.reset_mock()
            self.pb.get.side_effect = [sample]
            with self.assertRaises(NotReady):
                await self.m.transfer("text", restore=True, typing=True)
            self.pb.get.assert_awaited_once()
        self.pb.get.side_effect = [self.prev, {**self.prev, "sourceMetadata": {"localOnly": True}}]
        with self.assertRaises(NotReady):
            await self.m.transfer("text", restore=True)
        self.pb.set_text.assert_not_awaited()
        self.pb.set.assert_not_awaited()
        self.send.assert_not_awaited()

    async def test_duplicate_content_with_new_version_cannot_be_pasted_or_restored(self):
        for replacement in (clipboard("third party", 6), clipboard("한글 test", 6)):
            self.send.reset_mock()
            self.pb.get.side_effect = [self.prev, self.prev, self.ours, replacement, replacement]
            with self.assertRaises(NotReady):
                await self.m.transfer("한글 test", restore=True, typing=True)
            self.assertEqual([c.args[1] for c in self.send.await_args_list], [(227,), ()])
            self.pb.set.assert_not_awaited()

    async def test_identical_new_copy_after_success_is_not_overwritten(self):
        self.pb.get.side_effect = [self.prev, self.prev, self.ours, self.ours, clipboard("한글 test", 6)]
        await self.m.transfer("한글 test", restore=True, typing=True)
        self.assertIn((227, 25), [c.args[1] for c in self.send.await_args_list])
        self.pb.set.assert_not_awaited()

    async def test_cancel_after_command_key_restores_original_and_releases_keyboard(self):
        keydown = asyncio.Event()
        self.send.side_effect = lambda *args: keydown.set()
        self.pb.get.side_effect = [self.prev, self.prev, self.ours, self.ours]
        task = asyncio.create_task(self.m.transfer("한글 test", restore=True, typing=True))
        await asyncio.wait_for(keydown.wait(), 1)
        await stop_task(task)
        self.assertEqual([c.args[1] for c in self.send.await_args_list], [(227,), ()])
        self.pb.set.assert_awaited_once_with([text_item("before")])

    async def test_no_write_after_source_changed_or_if_missing_metadata(self):
        for first, second in ((self.prev, clipboard("new", 5)), ({}, {})):
            self.pb.get.side_effect = [first, second]
            with self.assertRaises(NotReady):
                await self.m.transfer("한글 test", restore=True)
        self.pb.set_text.assert_not_awaited()
        self.send.assert_not_awaited()

    async def test_no_commit_when_dismissed_during_verification(self):
        active = True
        self.m.input_valid = lambda: active
        calls = 0

        async def read(**kwargs):
            nonlocal active, calls
            calls += 1
            if calls == 2:
                active = False
            return self.ours

        self.pb.get.side_effect = read
        with self.assertRaises(NotReady):
            await self.m.transfer("한글 test")
        self.assertEqual([c.args[1] for c in self.send.await_args_list], [(227,), ()])

    async def test_lock_while_opening_keyboard_revokes_action(self):
        self.m.input_revision = self.m.cover.revision
        self.m.s._ensure_keyboard.side_effect = lambda: self.m.cover.display({"backlightState": "off"})
        with self.assertRaises(NotReady):
            await self.m.transfer("한글 test")
        self.ctx.__aenter__.assert_not_awaited()
        self.pb.set_text.assert_not_awaited()
        self.send.assert_not_awaited()

    async def test_switch_before_reading_clipboard_contents_stops_after_metadata(self):
        active = True
        self.m.session_valid = lambda: active

        async def read(**kwargs):
            nonlocal active
            active = False
            return self.prev

        self.pb.get.side_effect = read
        with self.assertRaises(NotReady):
            await self.m.transfer("first", restore=True)
        self.pb.get.assert_awaited_once()
        self.pb.set_text.assert_not_awaited()
        self.ctx.__aexit__.assert_awaited_once()
        self.send.assert_not_awaited()

    async def test_revoked_after_write_restores_only_our_own_copy_without_opening_keyboard_again(self):
        active = True
        self.m.session_valid = lambda: active

        async def write(text):
            nonlocal active
            active = False
            return self.ours

        self.pb.set_text.side_effect = write
        self.pb.get.side_effect = [self.prev, self.prev, self.ours, self.ours]
        with self.assertRaises(NotReady):
            await self.m.transfer("한글 test", restore=True)
        self.pb.set.assert_awaited_once_with([text_item("before")])
        self.m.s._ensure_keyboard.assert_awaited_once()
        self.send.assert_not_awaited()

    async def test_invalid_payloads_never_open_device_clipboard(self):
        for payload in (b"", "", "가" * 180000, b"\0" * (8 * 1024 * 1024 + 1)):
            with self.assertRaises(NotReady):
                await self.m.transfer(payload)
        self.ctx.__aenter__.assert_not_awaited()


class ReceiverTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.cover = app_screen()
        self.token = object()
        self.delivery = Mock()
        self.warn = Mock()
        self.r = sync.Receiver(None, self.cover, lambda: self.token, self.delivery, self.warn)
        self.scope = self.r.scope()
        self.host = self.enterContext(patch.object(sync, "winclip"))
        self.host.GetClipboardSequenceNumber.return_value = 7
        ctx = AsyncMock()
        self.service = self.enterContext(patch.object(sync, "PasteboardService", return_value=ctx))
        self.pb = ctx.__aenter__.return_value
        self.proxy = self.enterContext(patch.object(sync, "NotificationProxyService"))

    async def baseline(self):
        self.pb.get.return_value = promised(1)
        await self.r.read(self.scope, baseline=True)
        self.pb.get.assert_awaited_once_with(data_policy=sync.POLICY_ALL_PROMISED)
        self.delivery.assert_not_called()
        self.host.GetClipboardSequenceNumber.assert_not_called()
        self.pb.get.reset_mock()

    async def test_old_and_repeated_content_stay_local_until_a_new_copy(self):
        await self.baseline()
        content = text_item("서울\nSeoul\nhttps://example.org/?q=walk")
        self.pb.get.side_effect = [promised(1), promised(2), snapshot(2, content), promised(2)]
        for _ in range(3):
            await self.r.read(self.scope)
        self.delivery.assert_called_once()
        item = self.delivery.call_args.args[0]
        self.assertEqual(item.text, "서울\r\nSeoul\r\nhttps://example.org/?q=walk")
        self.assertEqual((item.sequence, item.scope), (7, self.scope))
        self.assertNotIn("Seoul", repr(item))
        self.assertEqual(
            [call.kwargs["data_policy"] for call in self.pb.get.await_args_list],
            [sync.POLICY_ALL_PROMISED] * 2 + [sync.POLICY_PROMISE_SECONDARY, sync.POLICY_ALL_PROMISED],
        )
        self.pb.set.assert_not_awaited()
        self.pb.set_text.assert_not_awaited()

    async def test_primary_url_only_and_size_limits(self):
        for value, expected in (
            (data_item("public.url", b"https://example.org"), "https://example.org"),
            (data_item("public.url", b"file:///local.txt"), None),
            (text_item("A" * (sync.MAX_TEXT + 1)), None),
            (text_item("a\0b"), None),
            (data_item("public.utf8-plain-text", b"\xff"), None),
            (data_item("public.png", b"invalid"), None),
            (data_item("public.jpeg", b"0" * (sync.MAX_IMAGE + 1)), None),
        ):
            copy = await sync.make_copy(snapshot(2, value), self.scope, 7, 1.0)
            self.assertEqual(copy.text if copy else None, expected)

    async def test_image_copies_become_valid_dibs_and_never_load_rich_representations(self):
        for fmt, uti in (("PNG", "public.png"), ("JPEG", "public.jpeg")):
            value = data_item(uti, encoded(fmt))
            result = await sync.make_copy(snapshot(2, value), self.scope, 7, 1.0)
            self.assertFalse(result.text)
            self.assertEqual(struct.unpack_from("<ii", result.dib, 4), (17, 21))
            self.assertGreaterEqual(len(result.dib), 17 * 21 * 3)
        with patch.object(sync, "MAX_PIXELS", 20):
            self.assertIsNone(sync.decoded_image(encoded("PNG"), b"png"))

    async def test_private_unknown_or_oversize_copies_never_request_payload(self):
        await self.baseline()
        concealed = promised(2)
        concealed["pasteboard"]["items"][0]["types"].append("org.nspasteboard.ConcealedType")
        transient = promised(3)
        transient["pasteboard"]["items"][0]["data"]["org.nspasteboard.TransientType"] = {}
        local = promised(4)
        local["sourceMetadata"] = {"localOnly": True}
        multi = promised(5)
        multi["pasteboard"]["items"].append(text_item("another"))
        samples = [
            concealed,
            transient,
            local,
            multi,
            promised(6, "public.rtf"),
            promised(7, "com.apple.webarchive"),
            promised(8, size=sync.MAX_TEXT + 1),
            promised(9, "public.jpeg", sync.MAX_IMAGE + 1),
            snapshot(10, expirationDate=111),
            {"pasteboard": {"metadata": {}}},
        ]
        self.pb.get.side_effect = samples
        for _ in samples:
            await self.r.read(self.scope)
        self.assertTrue(
            all(c.kwargs["data_policy"] == sync.POLICY_ALL_PROMISED for c in self.pb.get.await_args_list)
        )
        self.delivery.assert_not_called()

    async def test_changes_during_read_revoke_payload(self):
        for action in ("locked", "sleep", "disabled", "new item", "outbound write"):
            self.cover.update({"lockScreenVisible": False})
            self.cover.display({"backlightState": "activeOn"})
            self.token = object()
            self.r.last = (31, 1)
            scope = self.r.scope()

            async def get(data_policy, action=action):
                if data_policy == sync.POLICY_ALL_PROMISED:
                    return promised(2)
                if action == "locked":
                    self.cover.update({"lockScreenVisible": True})
                    self.cover.update({"lockScreenVisible": False})
                if action == "sleep":
                    self.cover.display({"backlightState": "off"})
                    self.cover.display({"backlightState": "activeOn"})
                if action == "disabled":
                    self.token = None
                if action == "outbound write":
                    await self.r.write(AsyncMock(return_value=snapshot(3))())
                return snapshot(3 if action == "new item" else 2)

            self.pb.get.side_effect = get
            await self.r.read(scope)
            self.delivery.assert_not_called()

    async def test_echoes_from_pc_typing_and_restoration_are_ignored(self):
        await self.baseline()
        mirror = object.__new__(Mirror)
        mirror.receiver = self.r
        for revision in (2, 3, 4):
            await mirror.write_clipboard(AsyncMock(return_value=snapshot(revision))())
            self.pb.get.return_value = promised(revision)
            await self.r.read(self.scope)
        self.delivery.assert_not_called()
        self.pb.get.side_effect = [promised(5), snapshot(5, text_item("new on device"))]
        await self.r.read(self.scope)
        self.delivery.assert_called_once()
        self.assertEqual(self.delivery.call_args.args[0].text, "new on device")

    async def test_cancelled_write_releases_waiter_without_echo(self):
        await self.baseline()
        entered = asyncio.Event()

        async def pending():
            entered.set()
            await asyncio.Event().wait()

        task = asyncio.create_task(self.r.write(pending()))
        await asyncio.wait_for(entered.wait(), 1)
        read = asyncio.create_task(self.r.read(self.scope))
        self.pb.get.return_value = promised(2)
        await asyncio.sleep(0)
        self.assertFalse(read.done())
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await asyncio.wait_for(read, 1)
        self.delivery.assert_not_called()

    async def test_listener_starts_only_on_opt_in_and_rebaselines_on_unlock(self):
        self.token = None
        queue = asyncio.Queue()
        changes = asyncio.Queue()

        async def receive():
            while True:
                yield await queue.get()

        async def get(data_policy):
            changes.put_nowait(data_policy)
            return await items.get()

        items = asyncio.Queue()
        self.pb.get.side_effect = get
        ctx = AsyncMock()
        ctx.__aenter__.return_value.receive_notification = receive
        self.proxy.return_value = ctx
        worker = asyncio.create_task(self.r.run())
        try:
            async with asyncio.timeout(3):
                await asyncio.sleep(0)
                self.proxy.assert_not_called()
                self.token = object()
                self.r.changed.set()
                items.put_nowait(promised(1))
                self.assertEqual(await changes.get(), sync.POLICY_ALL_PROMISED)
                queue.put_nowait({"Name": "unrelated"})
                queue.put_nowait({"Name": sync.PASTEBOARD_CHANGED_NOTIFICATION})
                items.put_nowait(promised(2))
                items.put_nowait(snapshot(2))
                self.assertEqual(await changes.get(), sync.POLICY_ALL_PROMISED)
                self.assertEqual(await changes.get(), sync.POLICY_PROMISE_SECONDARY)
                while not self.delivery.called:
                    await asyncio.sleep(0)
                self.cover.update({"lockScreenVisible": True})
                while not ctx.__aexit__.called:
                    await asyncio.sleep(0)
                self.assertIsNone(self.r.scope())
                self.cover.update({"lockScreenVisible": False})
                items.put_nowait(promised(4))
                self.assertEqual(await changes.get(), sync.POLICY_ALL_PROMISED)
                self.delivery.assert_called_once()
                self.assertEqual(self.proxy.call_count, 2)
                self.warn.assert_not_called()
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
        self.assertIsNone(self.cover.on_change)

    async def test_clipboard_failure_does_not_end_the_listener_or_expose_an_error(self):
        self.proxy.side_effect = ConnectionError("sensitive details")
        task = asyncio.create_task(self.r.run())
        try:
            async with asyncio.timeout(2):
                while not self.warn.called:
                    await asyncio.sleep(0)
            self.warn.assert_called_once_with(self.scope)
            self.assertFalse(task.done())
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


class WindowsCopyTests(unittest.TestCase):
    def setUp(self):
        error = sync.winclip.error
        self.api = self.enterContext(patch.object(sync, "winclip"))
        self.api.error = error
        self.api.GetClipboardSequenceNumber.return_value = 33
        self.api.RegisterClipboardFormat.side_effect = lambda name: 501 if name.startswith("Exclude") else 502

    def test_screenshot_publishes_original_size_pixels_excluded_from_history(self):
        self.assertTrue(sync.publish_screenshot(encoded("PNG"), 12, 33, lambda: True))
        self.api.OpenClipboard.assert_called_once_with(12)
        writes = self.api.SetClipboardData.call_args_list
        self.assertEqual(writes[0].args, (501, b"\0" * 4))
        fmt, dib = writes[1].args
        self.assertEqual(fmt, self.api.CF_DIB)
        self.assertEqual(struct.unpack_from("<ii", dib, 4), (17, 21))
        self.api.SetClipboardText.assert_not_called()
        self.api.GetClipboardData.assert_not_called()
        self.api.CloseClipboard.assert_called_once()

    def test_invalid_screenshot_and_newer_pc_copy_leave_clipboard_intact(self):
        self.assertFalse(sync.publish_screenshot(b"invalid", 12, 33, lambda: True))
        self.assertFalse(sync.publish_screenshot(encoded("PNG"), 12, 33, lambda: False))
        self.api.OpenClipboard.assert_not_called()
        self.assertFalse(sync.publish_screenshot(encoded("PNG"), 12, 32, lambda: True))
        self.api.EmptyClipboard.assert_not_called()
        self.api.SetClipboardData.assert_not_called()
        self.api.CloseClipboard.assert_called_once()

    def test_screenshot_retries_busy_clipboard_without_redecoding(self):
        self.api.OpenClipboard.side_effect = [self.api.error(5, "OpenClipboard", "busy"), None]
        with (
            patch.object(sync.time, "sleep") as wait,
            patch.object(sync, "decoded_image", wraps=sync.decoded_image) as decode,
        ):
            self.assertTrue(sync.publish_screenshot(encoded("PNG"), 12, 33, lambda: True))
        decode.assert_called_once()
        wait.assert_called_once()
        self.api.EmptyClipboard.assert_called_once()

    def test_screenshot_retry_keeps_request_sequence_and_checks_revocation(self):
        for changed in ("clipboard", "share"):
            self.api.reset_mock()
            self.api.GetClipboardSequenceNumber.return_value = 33
            self.api.OpenClipboard.side_effect = [self.api.error(5, "OpenClipboard", "busy"), None]
            valid = Mock(return_value=True)

            def change(_delay, changed=changed, valid=valid):
                if changed == "clipboard":
                    self.api.GetClipboardSequenceNumber.return_value = 34
                else:
                    valid.return_value = False

            with patch.object(sync.time, "sleep", side_effect=change):
                self.assertFalse(sync.publish_screenshot(encoded("PNG"), 12, 33, valid))
            self.assertEqual(self.api.OpenClipboard.call_count, 2 if changed == "clipboard" else 1)
            self.api.EmptyClipboard.assert_not_called()

    def test_screenshot_gives_up_on_busy_clipboard_and_never_retries_partial_write(self):
        self.api.OpenClipboard.side_effect = self.api.error(5, "OpenClipboard", "busy")
        with patch.object(sync.time, "sleep") as wait:
            self.assertFalse(sync.publish_screenshot(encoded("PNG"), 12, 33, lambda: True))
        self.assertEqual(wait.call_count, 3)
        self.api.EmptyClipboard.assert_not_called()
        self.api.OpenClipboard.side_effect = None
        self.api.SetClipboardData.side_effect = self.api.error(5, "SetClipboardData", "failed")
        with self.assertRaises(self.api.error):
            sync.publish_screenshot(encoded("PNG"), 12, 33, lambda: True)
        self.api.EmptyClipboard.assert_called_once()
        self.api.CloseClipboard.assert_called_once()

    def test_sequence_check_is_inside_clipboard_lock_and_wins_over_late_arrival(self):
        for seq in (0, 32):
            self.assertFalse(sync.publish(sync.Copy((), seq, 1, text="old"), 12))
        self.api.EmptyClipboard.assert_not_called()
        self.assertEqual(self.api.CloseClipboard.call_count, 2)

    def test_history_exclusion_precedes_text_and_dib(self):
        for payload, last in (
            ({"text": "예시"}, "SetClipboardText"),
            ({"dib": b"sample"}, "SetClipboardData"),
        ):
            self.api.reset_mock()
            self.assertTrue(sync.publish(sync.Copy((), 33, 1, **payload), 12))
            self.api.RegisterClipboardFormat.assert_called_once_with(
                "ExcludeClipboardContentFromMonitorProcessing"
            )
            self.assertEqual(
                [c[0] for c in self.api.mock_calls],
                [
                    "RegisterClipboardFormat",
                    "OpenClipboard",
                    "GetClipboardSequenceNumber",
                    "EmptyClipboard",
                    "SetClipboardData",
                    last,
                    "CloseClipboard",
                ],
            )
            self.assertEqual(self.api.SetClipboardData.call_args_list[0].args, (501, b"\0" * 4))
            self.api.GetClipboardData.assert_not_called()


class PreferenceTests(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.stored = {}
        self.settings.value.side_effect = lambda key, *a, **kw: self.stored.get(key, False)
        self.settings.setValue.side_effect = self.stored.__setitem__
        self.open_window()
        self.window.set_language("ko")
        self.a = device_hash("phoneA")
        self.b = device_hash("phoneB")
        self.send = self.enterContext(patch.object(sync, "publish"))

    def live(self, digest, view_only=False):
        self.engine.change(True, "usb", digest, view_only=view_only)
        self.engine.running = True
        self.cover = app_screen()
        self.engine.receiver = sync.Receiver(
            None, self.cover, lambda: self.engine.receiving(self.engine.generation), Mock(), Mock()
        )
        self.window.status("live", "USB")

    def test_setting_belongs_to_one_phone_and_never_to_view_only(self):
        self.live(self.a)
        self.assertIsNone(self.engine.receive_token)
        menu = self.window.settings_actions()
        option = next(action for action in menu.actions() if action.text() == "iPhone → PC 자동 복사")
        self.assertTrue(option.isCheckable())
        self.assertFalse(option.isChecked())
        option.trigger()
        menu.deleteLater()
        self.assertIsNotNone(self.engine.receive_token)
        self.assertIs(self.stored["receiveClipboard/" + self.a], True)
        self.live(self.b)
        self.assertIsNone(self.engine.receive_token)
        self.live(self.a, view_only=True)
        self.assertIsNone(self.engine.receive_token)
        self.live(self.a)
        self.assertIsNotNone(self.engine.receive_token)
        self.window.set_receiving(False)
        self.live(self.a)
        self.assertIsNone(self.engine.receive_token)

    def test_control_pauses_auto_copy_and_queued_copy_does_not_survive_release(self):
        from iphonedesk.commands.control import Commands

        self.live(self.a)
        e = self.engine
        c = e.control = Commands(e, NS(view_only=False, closed=False, cover=self.cover), e.generation)
        self.addCleanup(c.close)
        self.window.set_receiving(True)
        original = e.receiver.scope()
        self.assertIsNotNone(original)
        old = sync.Copy(original, 10, time.monotonic(), text="before access")
        e.receiver.latest = old.started
        screen = c.grant_chat(None, control=False)
        self.assertEqual(e.receiver.scope(), original)
        self.assertIsNotNone(c.grant_chat(screen, control=True))
        self.assertIsNone(e.receiver.scope())
        self.assertFalse(self.window.accepts_copy(None))
        self.window.receive_copy(old)
        menu = self.window.settings_actions()
        self.assertTrue(any(a.isChecked() and "자동 복사 (일시 중지)" in a.text() for a in menu.actions()))
        menu.deleteLater()
        c.disable()
        # A copy started by the last automated tap may still be on its way.
        self.assertIsNone(e.receiver.scope())
        with patch("iphonedesk.engine.time.monotonic", return_value=time.monotonic() + 3):
            self.assertIsNotNone(e.receiver.scope())
            self.assertNotEqual(e.receiver.scope(), original)
        self.assertTrue(self.stored["receiveClipboard/" + self.a])
        self.window.receive_copy(old)
        self.send.assert_not_called()
        self.assertIsNotNone(c.grant_chat(None, control=True))
        self.window.set_receiving(False)
        c.disable()
        self.assertIsNone(e.receiver.scope())

    def test_open_settings_track_pauses_without_switching_auto_copy_off(self):
        from PySide6.QtWidgets import QCheckBox

        from iphonedesk.commands.control import Commands

        self.live(self.a)
        e = self.engine
        c = e.control = Commands(e, NS(view_only=False, closed=False, cover=self.cover), e.generation)
        self.addCleanup(c.close)
        self.window.set_receiving(True)
        grant = c.grant_chat(None, control=False)
        self.window.show_preferences()
        tabs = self.window.preferences.tabs
        tabs.setCurrentIndex(tabs.count() - 2)  # Input, right before AI.
        for paused in (False, True, False):
            grant = c.grant_chat(grant, control=paused)
            self.assertIsNotNone(grant)
            self.window.update_brand()
            self.app.processEvents()
            switch = next(
                box for box in tabs.currentWidget().findChildren(QCheckBox) if "자동 복사" in box.text()
            )
            self.assertTrue(switch.isEnabled() and switch.isChecked())
            self.assertEqual("일시 중지" in switch.text(), paused)

    def test_paused_video_keeps_auto_copy_on_and_drops_copies_from_before_the_pause(self):
        from PySide6.QtWidgets import QCheckBox

        self.live(self.a)
        e = self.engine
        self.window.set_receiving(True)
        original = e.receiver.scope()
        old = sync.Copy(original, 10, time.monotonic(), text="before the pause")
        e.receiver.latest = old.started
        self.window.show_preferences()
        tabs = self.window.preferences.tabs
        tabs.setCurrentIndex(tabs.count() - 2)  # Input, right before AI.
        e.pause_video(e.generation)
        self.app.processEvents()
        self.assertIsNone(e.receiver.scope())
        self.window.receive_copy(old)
        self.assertTrue(e.running and e.paused)
        e._publish_frame(e.generation, "27", Mock(), video_frame(), self.cover.revision, 0)
        self.app.processEvents()
        self.assertFalse(e.paused)
        self.assertIsNotNone(e.receiver.scope())
        self.assertNotEqual(e.receiver.scope(), original)
        self.window.receive_copy(old)
        self.send.assert_not_called()
        switch = next(
            box for box in tabs.currentWidget().findChildren(QCheckBox) if "자동 복사" in box.text()
        )
        self.assertTrue(switch.isEnabled() and switch.isChecked())
        self.assertIs(self.stored["receiveClipboard/" + self.a], True)
        new = sync.Copy(e.receiver.scope(), 11, time.monotonic(), text="after the pause")
        e.receiver.latest = new.started
        self.window.receive_copy(new)
        self.send.assert_called_once()

    def test_paused_video_never_switches_auto_copy_on(self):
        self.live(self.a)
        e = self.engine
        e.pause_video(e.generation)
        e._publish_frame(e.generation, "27", Mock(), video_frame(), self.cover.revision, 0)
        self.assertIsNone(e.receive_token)
        self.assertIsNone(e.receiver.scope())

    def test_real_worker_resumes_clipboard_after_unlock_and_pause_and_stops_on_close(self):
        from types import SimpleNamespace

        from PySide6.QtTest import QTest

        e, w = self.engine, self.window
        app = SimpleNamespace(n=1)
        events = asyncio.Queue()
        mirror = SimpleNamespace(
            cover=app_screen(),
            owned=True,
            closed=False,
            point=None,
            start=AsyncMock(),
            close=AsyncMock(return_value=True),
        )

        async def session(gen):
            await e.stream(None, gen, "27")

        async def video(*args):
            e.running = True
            e.say("live", "Wi-Fi")
            await asyncio.Event().wait()

        async def awake(*args):
            await asyncio.Event().wait()

        async def notifications():
            while True:
                yield await events.get()

        async def get(data_policy):
            return promised(app.n) if data_policy == sync.POLICY_ALL_PROMISED else snapshot(app.n)

        def wait_until(check):
            deadline = time.monotonic() + 4
            while not check() and time.monotonic() < deadline:
                QTest.qWait(10)
                time.sleep(0.002)
            self.assertTrue(check())

        def copy(n):
            app.n = n
            events.put_nowait({"Name": sync.PASTEBOARD_CHANGED_NOTIFICATION})

        def lock(value):
            mirror.cover.update({"lockScreenVisible": value})

        e.pump, e.awake, e.session = video, awake, session
        e.finished.disconnect(w.done)
        seen = AsyncMock()
        seen.__aenter__.return_value.receive_notification = notifications
        service = AsyncMock()
        service.__aenter__.return_value.get.side_effect = get
        device = wireless.Phone(self.a, "Test", wifi=True, ip="192.0.2.5")
        offline = wireless.Phone(self.a, "Test", wifi=True)
        with (
            patch("iphonedesk.device.link.Mirror", return_value=mirror),
            patch.object(desk_picker, "REDISCOVERY_MS", (20, 40)),
            patch.object(
                wireless,
                "discover",
                side_effect=[
                    ([offline], wireless.OFFLINE, wireless.Scan()),
                    ([device], "", wireless.Scan()),
                    ([device], "", wireless.Scan()),
                ],
            ) as discover,
            patch.object(sync, "NotificationProxyService", return_value=seen) as subscribe,
            patch.object(sync, "PasteboardService", return_value=service),
            patch.object(sync, "winclip") as api,
            patch("iphonedesk.commands.control.COPY_SETTLE", 0.5),
        ):
            api.GetClipboardSequenceNumber.return_value = 4
            e.thread.start()
            try:
                wait_until(w.picker.wifi_btn.isEnabled)
                self.assertEqual(discover.await_count, 2)
                self.assertFalse(e.enabled)
                w.picker.wifi_btn.click()
                wait_until(lambda: w.state == "live")
                subscribe.assert_not_called()
                w.set_receiving(True)
                wait_until(lambda: e.receiver and e.receiver.last == (31, 1))
                e.loop.call_soon_threadsafe(copy, 2)
                wait_until(lambda: self.send.call_count == 1)
                self.assertEqual(self.send.call_args.args[0].text, "example")
                e.loop.call_soon_threadsafe(lock, True)
                wait_until(lambda: seen.__aexit__.await_count == 1)
                app.n = 3
                e.loop.call_soon_threadsafe(lock, False)
                wait_until(lambda: e.receiver and e.receiver.last == (31, 3))
                self.assertEqual(self.send.call_count, 1)
                e.loop.call_soon_threadsafe(copy, 4)
                wait_until(lambda: self.send.call_count == 2)
                e.loop.call_soon_threadsafe(e.pause_video, e.generation)
                wait_until(lambda: seen.__aexit__.await_count == 2)
                app.n = 5
                resume = e.generation, "27", Mock(), video_frame(), mirror.cover.revision, 0
                e.loop.call_soon_threadsafe(e._publish_frame, *resume)
                wait_until(lambda: e.receiver and e.receiver.last == (31, 5))
                QTest.qWait(150)
                self.assertEqual(self.send.call_count, 2)
                e.loop.call_soon_threadsafe(copy, 6)
                wait_until(lambda: self.send.call_count == 3)
                # A pause ends AI control. What its last tap copies must stay on the iPhone.
                self.assertIsNotNone(e.control.grant_chat(None, control=True))
                wait_until(lambda: seen.__aexit__.await_count == 3)
                e.loop.call_soon_threadsafe(e.pause_video, e.generation)
                e.loop.call_soon_threadsafe(e._publish_frame, *resume)
                e.loop.call_soon_threadsafe(e.loop.call_later, 0.2, copy, 7)
                wait_until(lambda: e.receiver and e.receiver.last == (31, 7))
                QTest.qWait(150)
                self.assertFalse(e.paused or e.control.permission)
                self.assertEqual(self.send.call_count, 3)
                e.loop.call_soon_threadsafe(copy, 8)
                wait_until(lambda: self.send.call_count == 4)
                w.showMinimized()  # Copies still arrive.
                e.loop.call_soon_threadsafe(copy, 9)
                wait_until(lambda: self.send.call_count == 5)
                w.showNormal()
                self.send_to_tray()
                wait_until(lambda: e.minimized and w.state == "pause")
                self.assertFalse(e.enabled or e.running)
                self.assertIsNone(e.receiver)
                self.assertIsNone(e.receive_token)
                self.assertEqual(seen.__aexit__.await_count, 4)
                mirror.close.assert_awaited_once()
                w.restore_window()
                wait_until(lambda: not e.minimized and w.picker.wifi_btn.isEnabled())
                self.assertFalse(e.enabled or e.running)
                self.assertIsNone(e.receiver)
                self.assertEqual(self.send.call_count, 5)
            finally:
                e.closing = True
                e.change(False)
                # The thread first finishes loading the tunnel code, which takes seconds on a busy PC.
                e.thread.join(30)
                self.assertFalse(e.thread.is_alive())
                self.app.processEvents()

    def test_latest_copy_wins_when_gui_delivery_or_retry_is_delayed(self):
        self.live(self.a)
        self.window.set_receiving(True)
        old = sync.Copy(self.engine.receiver.scope(), 1, time.monotonic() - 1, text="old")
        new = sync.Copy(self.engine.receiver.scope(), 1, time.monotonic(), text="new")
        self.engine.receiver.latest = new.started
        self.window.receive_copy(old, attempt=1)
        self.window.receive_copy(new)
        self.send.assert_called_once()
        self.assertEqual(self.send.call_args.args[0].text, "new")

    def test_closing_to_the_tray_revokes_queued_clipboard_copies_even_after_restore(self):
        self.live(self.a)
        self.window.set_receiving(True)
        sample = sync.Copy(self.engine.receiver.scope(), 12, time.monotonic(), text="new")
        self.engine.receiver.latest = sample.started
        self.assertTrue(self.window.accepts_copy(sample.scope))
        self.send_to_tray()
        self.app.processEvents()
        self.assertTrue(self.engine.minimized)
        self.assertIsNone(self.engine.receive_token)
        self.engine.phone_copy.emit(sample)
        self.window.restore_window()
        self.app.processEvents()
        self.engine.phone_copy.emit(sample)
        self.send.assert_not_called()

    def test_only_fresh_unlocked_copies_pass_in_the_current_share(self):
        self.live(self.a)
        self.window.set_receiving(True)
        sample = sync.Copy(self.engine.receiver.scope(), 12, time.monotonic(), text="new")
        self.engine.receiver.latest = sample.started
        self.engine.phone_copy.emit(sample)
        self.send.assert_called_once()
        self.send.reset_mock()
        self.cover.display({"backlightState": "off"})
        self.engine.phone_copy.emit(sample)
        self.cover.display({"backlightState": "activeOn"})
        self.engine.phone_copy.emit(sample)
        self.window.set_receiving(False)
        self.window.set_receiving(True)
        self.engine.phone_copy.emit(sample)
        old = sync.Copy(self.engine.receiver.scope(), 10, time.monotonic() - 10, text="old")
        self.engine.phone_copy.emit(old)
        self.live(self.b)
        self.engine.phone_copy.emit(sample)
        self.send.assert_not_called()
