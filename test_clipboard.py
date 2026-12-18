"""Offline checks for incoming copies. The Windows clipboard and the phone are both test doubles."""

import asyncio
import struct
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch

from pymobiledevice3.remote.core_device.pasteboard_service import data_item, text_item
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage

import desk
import phone_clipboard as sync
import wireless
from engine import Engine
from link import Mirror, device_hash
from test_desk import app_screen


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
        self.api = self.enterContext(patch.object(sync, "winclip"))
        self.api.GetClipboardSequenceNumber.return_value = 33
        self.api.RegisterClipboardFormat.side_effect = lambda name: 501 if name.startswith("Exclude") else 502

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


class PreferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = desk.QApplication.instance() or desk.QApplication([])
        cls.app.setStyle("Fusion")

    def setUp(self):
        self.enterContext(patch.object(wireless, "registered", return_value=False))
        self.settings = self.enterContext(patch.object(desk, "QSettings")).return_value
        self.settings.contains.return_value = False
        self.stored = {}
        self.settings.value.side_effect = lambda key, *a, **kw: self.stored.get(key, False)
        self.settings.setValue.side_effect = self.stored.__setitem__
        self.e = Engine()
        self.w = desk.Window(self.e)
        self.w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.w.show()
        self.w.set_language("ko")
        self.a = device_hash("phoneA")
        self.b = device_hash("phoneB")
        self.send = self.enterContext(patch.object(sync, "publish"))

    def tearDown(self):
        self.w.hide()
        self.w.deleteLater()
        self.app.processEvents()

    def live(self, digest, view_only=False):
        self.e.change(True, "usb", digest, view_only=view_only)
        self.e.running = True
        self.cover = app_screen()
        self.e.receiver = sync.Receiver(
            None, self.cover, lambda: self.e.receiving(self.e.generation), Mock(), Mock()
        )
        self.w.status("live", "USB")

    def test_setting_belongs_to_one_phone_and_never_to_view_only(self):
        self.live(self.a)
        self.assertIsNone(self.e.receive_token)
        menu = self.w.make_menu()
        controls = next(action.menu() for action in menu.actions() if action.text() == "입력 설정")
        option = next(action for action in controls.actions() if action.text() == "iPhone → PC 자동 복사")
        self.assertTrue(option.isCheckable())
        self.assertFalse(option.isChecked())
        option.trigger()
        menu.deleteLater()
        self.assertIsNotNone(self.e.receive_token)
        self.assertIs(self.stored["receiveClipboard/" + self.a], True)
        self.live(self.b)
        self.assertIsNone(self.e.receive_token)
        self.live(self.a, view_only=True)
        self.assertIsNone(self.e.receive_token)
        self.live(self.a)
        self.assertIsNotNone(self.e.receive_token)
        self.w.set_receiving(False)
        self.live(self.a)
        self.assertIsNone(self.e.receive_token)

    def test_real_worker_and_qt_timer_recover_then_sync_through_minimize_and_lock(self):
        from types import SimpleNamespace

        from PySide6.QtTest import QTest

        e, w = self.e, self.w
        app = SimpleNamespace(n=1)
        events = asyncio.Queue()
        mirror = SimpleNamespace(
            cover=app_screen(), owned=True, point=None, start=AsyncMock(), close=AsyncMock(return_value=True)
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
            patch("engine.Mirror", return_value=mirror),
            patch.object(desk, "REDISCOVERY_MS", (20, 40)),
            patch.object(
                wireless,
                "discover",
                side_effect=[([offline], wireless.OFFLINE), ([device], ""), ([device], "")],
            ) as discover,
            patch.object(sync, "NotificationProxyService", return_value=seen) as subscribe,
            patch.object(sync, "PasteboardService", return_value=service),
            patch.object(sync, "winclip") as api,
        ):
            api.GetClipboardSequenceNumber.return_value = 4
            e.thread.start()
            try:
                wait_until(w.wifi_btn.isEnabled)
                self.assertEqual(discover.await_count, 2)
                self.assertFalse(e.enabled)
                w.wifi_btn.click()
                wait_until(lambda: w.state == "live")
                subscribe.assert_not_called()
                w.set_receiving(True)
                wait_until(lambda: e.receiver and e.receiver.last == (31, 1))
                w.showMinimized()
                wait_until(lambda: e.minimized)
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
                w.showNormal()
                w.toggle()
                wait_until(lambda: w.state == "pause")
                self.assertIsNone(e.receiver)
                self.assertIsNone(e.receive_token)
                self.assertEqual(seen.__aexit__.await_count, 2)
                mirror.close.assert_awaited_once()
            finally:
                e.closing = True
                e.change(False)
                e.thread.join(4)
                self.assertFalse(e.thread.is_alive())
                self.app.processEvents()

    def test_latest_copy_wins_when_gui_delivery_or_retry_is_delayed(self):
        self.live(self.a)
        self.w.set_receiving(True)
        old = sync.Copy(self.e.receiver.scope(), 1, time.monotonic() - 1, text="old")
        new = sync.Copy(self.e.receiver.scope(), 1, time.monotonic(), text="new")
        self.e.receiver.latest = new.started
        self.w.receive_copy(old, attempt=1)
        self.w.receive_copy(new)
        self.send.assert_called_once()
        self.assertEqual(self.send.call_args.args[0].text, "new")

    def test_only_fresh_unlocked_copies_pass_even_while_minimized(self):
        self.live(self.a)
        self.w.set_receiving(True)
        self.w.showMinimized()
        self.app.processEvents()
        self.assertTrue(self.e.minimized)
        sample = sync.Copy(self.e.receiver.scope(), 12, time.monotonic(), text="new")
        self.e.receiver.latest = sample.started
        self.e.phone_copy.emit(sample)
        self.send.assert_called_once()
        self.send.reset_mock()
        self.cover.display({"backlightState": "off"})
        self.e.phone_copy.emit(sample)
        self.cover.display({"backlightState": "activeOn"})
        self.e.phone_copy.emit(sample)
        self.w.set_receiving(False)
        self.w.set_receiving(True)
        self.e.phone_copy.emit(sample)
        old = sync.Copy(self.e.receiver.scope(), 10, time.monotonic() - 10, text="old")
        self.e.phone_copy.emit(old)
        self.live(self.b)
        self.e.phone_copy.emit(sample)
        self.send.assert_not_called()
