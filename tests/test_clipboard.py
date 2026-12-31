"""Offline checks for clipboard transfers and restoration. The Windows clipboard and the phone are both test doubles."""

import asyncio
import contextlib
import plistlib
import struct
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

from pymobiledevice3.remote.core_device.pasteboard_service import data_item, text_item
from pymobiledevice3.remote.xpc_message import create_xpc_wrapper
from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QImage

from iphonedesk import attachments
from iphonedesk.commands.chat import PhoneAccess
from iphonedesk.device import clipboard as sync
from iphonedesk.device import wireless
from iphonedesk.device.link import Mirror, NotReady, device_hash
from iphonedesk.ui import picker as desk_picker
from iphonedesk.ui import window as desk_window
from iphonedesk.ui.window import COPY_REFUSALS, FORMAT_REFUSED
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


WEB_MARK = "iOS rich content paste pasteboard type"


def web_copy(text):
    """The types that WebKit writes for selected text, in its order."""
    types = [
        WEB_MARK,
        "com.apple.webarchive",
        "public.html",
        "public.utf8-plain-text",
        "com.apple.WebKit.custom",
    ]
    return {"types": types, "data": {uti: {"data": text.encode()} for uti in types}}


async def pull(pb, policy):
    return await pb.get(data_policy=policy)


class PhoneClipboard:
    """The clipboard service of an iPhone and its notifications. It answers one request at a time."""

    def __init__(self):
        self.items, self.change, self.flags = [text_item("old")], 1, {}
        self.policies = []
        self.stream = asyncio.Queue()
        self.connections = 0
        self.relays = True
        self.stalls = asyncio.Event()  # Clear it to block the service with the next whole copy.
        self.stalls.set()
        self.blocked = False
        self.delay = 0  # How long the connection takes for a whole copy
        self.errors = []

    def copy(self, *items, **flags):
        self.items, self.flags = list(items), flags
        self.change += 1
        if self.relays:
            self.stream.put_nowait({"Name": sync.PASTEBOARD_CHANGED_NOTIFICATION})

    def reply(self, kept):
        items = [
            {"types": i["types"], "data": {u: i["data"][u] if kept(n, u) else {} for u in i["types"]}}
            for i in self.items
            for n in [i["types"][0]]
        ]
        return {
            "pasteboard": {
                "items": items,
                "metadata": {"nonce": 31, "changeCount": self.change, **self.flags},
            }
        }

    async def get(self, data_policy):
        self.policies.append(data_policy)
        self.blocked |= data_policy == sync.POLICY_ALL_RESOLVED
        if self.blocked:
            await self.stalls.wait()
            self.blocked = False
        if data_policy == sync.POLICY_ALL_PROMISED:
            return self.reply(lambda first, uti: False)
        if self.errors:
            raise self.errors.pop()
        if data_policy == sync.POLICY_ALL_RESOLVED:
            await asyncio.sleep(self.delay)
            return self.reply(lambda first, uti: True)
        return self.reply(lambda first, uti: uti == first)

    async def notifications(self):
        while True:
            event = await self.stream.get()
            if isinstance(event, Exception):
                raise event
            yield event

    def service(self, rsd):
        context = AsyncMock()
        context.__aenter__.return_value.get = self.get
        return context

    def proxy(self, rsd):
        self.connections += 1
        context = AsyncMock()
        context.__aenter__.return_value.receive_notification = self.notifications
        return context


class ReceiverTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.cover = app_screen()
        self.token = object()
        self.delivery = Mock()
        self.refused = Mock()
        self.warn = Mock()
        self.r = sync.Receiver(None, self.cover, lambda: self.token, self.delivery, self.refused, self.warn)
        self.scope = self.r.scope()
        self.host = self.enterContext(patch.object(sync, "winclip"))
        self.host.GetClipboardSequenceNumber.return_value = 7
        ctx = AsyncMock()
        self.service = self.enterContext(patch.object(sync, "PasteboardService", return_value=ctx))
        self.pb = ctx.__aenter__.return_value
        self.proxy = self.enterContext(patch.object(sync, "NotificationProxyService"))
        self.enterContext(patch.object(sync, "pull", pull))
        self.enterContext(patch.object(sync, "QUIET_SECONDS", 0.02))

    async def baseline(self):
        self.pb.get.return_value = promised(1)
        await self.r.read(self.scope)
        self.pb.get.assert_awaited_once_with(data_policy=sync.POLICY_ALL_PROMISED)
        self.delivery.assert_not_called()
        self.host.GetClipboardSequenceNumber.assert_not_called()
        self.pb.get.reset_mock()

    async def news(self, scope=None):
        self.r.notice()
        self.r.news.clear()
        await self.r.read(scope or self.scope)

    async def phone(self):
        """Run the listener against a phone until the test ends."""
        phone = PhoneClipboard()
        self.service.side_effect, self.proxy.side_effect = phone.service, phone.proxy
        worker = asyncio.create_task(self.r.run())
        self.addAsyncCleanup(stop_task, worker)
        await self.until(lambda: self.r.last == (31, 1))
        phone.policies.clear()
        return phone

    async def until(self, check):
        async with asyncio.timeout(3):
            while not check():
                await asyncio.sleep(0.001)

    def texts(self):
        return [call.args[0].text for call in self.delivery.call_args_list]

    def reasons(self):
        return [call.args[1:] for call in self.refused.call_args_list]

    async def test_old_and_repeated_content_stay_local_until_a_new_copy(self):
        await self.baseline()
        content = text_item("서울\nSeoul\nhttps://example.org/?q=walk")
        self.pb.get.side_effect = [promised(1), promised(2), snapshot(2, content), promised(2)]
        for _ in range(3):
            await self.news()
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

    async def test_text_from_a_web_page_arrives_though_its_plain_text_comes_last(self):
        phone = await self.phone()
        phone.copy(web_copy("웹에서\n복사한 글"))
        await self.until(lambda: self.delivery.called)
        self.assertEqual(self.texts(), ["웹에서\r\n복사한 글"])
        self.assertEqual(phone.policies, [sync.POLICY_ALL_PROMISED, sync.POLICY_ALL_RESOLVED])
        self.refused.assert_not_called()

    async def test_a_note_never_loads_its_formatted_text(self):
        phone = await self.phone()
        types = ["public.utf8-plain-text", "com.apple.notes.richtext", "com.apple.webarchive", "public.rtf"]
        for text in ("메모", "사진 \ufffc 설명", "\ufffc\n"):
            before = len(phone.policies)
            phone.copy({"types": types, "data": {uti: {"data": text.encode()} for uti in types}})
            await self.until(lambda before=before: len(phone.policies) == before + 2)
        await self.until(lambda: self.refused.called)
        self.assertEqual(self.texts(), ["메모", "사진  설명"])
        self.assertEqual(self.reasons(), [("format", "")])  # Only a picture
        self.assertNotIn(sync.POLICY_ALL_RESOLVED, phone.policies)

    async def test_a_formatted_copy_that_blocks_the_iphone_is_not_tried_twice(self):
        phone = await self.phone()
        phone.stalls.clear()
        mirror = object.__new__(Mirror)
        mirror.receiver, mirror.ensure_current = self.r, Mock()
        self.assertTrue(await self.r.free())
        with patch.object(sync, "WHOLE_SECONDS", 0.05), patch.object(sync, "LOOK_SECONDS", 0.05):
            phone.copy(web_copy("first"))
            await self.until(lambda: self.r.stalled)
        # Typing would wait behind it, and so would every touch after that.
        with self.assertRaises(NotReady):
            await mirror.transfer("typed", restore=True, typing=True)
        phone.stalls.set()
        phone.copy(web_copy("second"))
        await self.until(lambda: self.refused.call_count == 2)
        self.assertTrue(self.r.idle.is_set())
        self.assertEqual(self.reasons(), [("slow", ""), ("format", "")])
        self.assertEqual(phone.policies.count(sync.POLICY_ALL_RESOLVED), 1)
        phone.copy(text_item("plain"))
        await self.until(lambda: self.delivery.called)
        self.assertEqual(self.texts(), ["plain"])
        self.assertEqual(phone.connections, 1)
        self.warn.assert_not_called()

    async def test_a_slow_connection_does_not_switch_web_copies_off(self):
        phone = await self.phone()
        phone.delay = 1
        with patch.object(sync, "WHOLE_SECONDS", 0.05):
            phone.copy(web_copy("slow"))
            await self.until(lambda: self.refused.called)
            await self.until(self.r.idle.is_set)
        self.assertFalse(self.r.stalled)
        phone.delay = 0
        phone.copy(web_copy("fast"))
        await self.until(lambda: self.delivery.called)
        self.assertEqual((self.texts(), self.reasons()), (["fast"], [("slow", "")]))

    async def test_several_items_become_one_text_or_say_why_not(self):
        phone = await self.phone()
        link = data_item("public.url", b"https://example.org")
        picture = data_item("public.png", encoded("PNG"))
        phone.copy(text_item("title"), link, text_item("title"), picture)
        await self.until(lambda: self.delivery.called)
        self.assertEqual(self.texts(), ["title\r\nhttps://example.org"])
        phone.copy(picture, picture)
        await self.until(lambda: self.refused.called)
        self.assertEqual(self.reasons(), [("several", "")])

    async def test_a_copy_right_after_a_pc_write_without_a_version_still_arrives(self):
        phone = await self.phone()

        async def typed(reply):
            phone.copy(text_item("typed on the PC"))
            if isinstance(reply, Exception):
                raise reply
            return reply

        for number, reply in enumerate(({}, ConnectionError()), 1):
            with contextlib.suppress(ConnectionError):
                await self.r.write(typed(reply))
            self.assertIsNone(self.r.last)
            await self.until(lambda: self.r.last == (31, phone.change))
            phone.copy(text_item(f"copy {number}"))
            await self.until(lambda number=number: self.delivery.call_count == number)
        self.assertEqual(self.texts(), ["copy 1", "copy 2"])

    async def test_typing_is_looked_at_once_and_never_comes_back(self):
        phone = await self.phone()

        async def typed(text):
            phone.copy(text_item(text))
            return phone.reply(lambda first, uti: False)

        with patch.object(sync, "QUIET_SECONDS", 0.2):
            for number in range(20):
                await self.r.write(typed(f"part {number}"))
                await asyncio.sleep(0.002)
            self.assertEqual(phone.policies, [])
            await self.until(lambda: phone.policies)
            await asyncio.sleep(0.05)
        self.assertEqual(phone.policies, [sync.POLICY_ALL_PROMISED])
        phone.copy(text_item("copied"))
        await self.until(lambda: self.delivery.called)
        self.assertEqual(self.texts(), ["copied"])

    async def test_a_copy_between_typed_words_arrives_after_typing(self):
        phone = await self.phone()
        mirror = object.__new__(Mirror)
        mirror.receiver, mirror.cover, mirror.ensure_current = self.r, self.cover, Mock()
        mirror.paste_keys, mirror.s = AsyncMock(), NS(_rsd=None, _ensure_keyboard=AsyncMock())

        def write(items):
            phone.copy(*items)
            return phone.reply(lambda first, uti: False)

        def service(rsd):
            context = phone.service(rsd)
            pb = context.__aenter__.return_value
            pb.set = AsyncMock(side_effect=write)
            pb.set_text = AsyncMock(side_effect=lambda text: write([text_item(text)]))
            pb.get = lambda data_policy=sync.POLICY_ALL_RESOLVED: phone.get(data_policy)
            return context

        with (
            patch("iphonedesk.device.link.PasteboardService", side_effect=service),
            patch.object(sync, "QUIET_SECONDS", 0.6),
        ):
            await mirror.transfer("one", restore=True, typing=True)
            phone.copy(text_item("copied"))
            await mirror.transfer("two", restore=True, typing=True)
            await mirror.transfer("three", restore=True, typing=True)
            self.assertEqual(phone.items, [text_item("copied")])
            self.delivery.assert_not_called()
            await self.until(lambda: self.delivery.called)
            await mirror.transfer("four", restore=True, typing=True)
            last = self.r.last
            await asyncio.sleep(0.7)
        self.assertEqual((self.texts(), self.r.last), (["copied"], last))
        self.refused.assert_not_called()

    async def test_a_copy_survives_typing_that_starts_before_its_content_arrives(self):
        phone = await self.phone()
        phone.delay = 0.05
        for number, moment in enumerate(("content", "decoding", "delivered"), 1):
            phone.copy(web_copy(f"copy {number}"))
            seen = len(phone.policies)
            await self.until(lambda seen=seen: sync.POLICY_ALL_RESOLVED in phone.policies[seen:])
            self.r.borrow((31, phone.change))
            if moment == "decoding":
                make = sync.make_copy

                async def slow(*args, make=make):
                    item = await make(*args)
                    await self.r.write(AsyncMock(return_value=snapshot(98))())
                    return item

                with patch.object(sync, "make_copy", slow):
                    await self.until(lambda: self.r.last == (31, 98))
            elif moment == "delivered":
                await self.until(lambda: self.delivery.call_count == 3)
            phone.change += 1  # The word goes in and the copy comes back under a new version.
            await self.r.write(AsyncMock(return_value=phone.reply(lambda first, uti: False))())
            self.r.give_back()
            await self.until(lambda number=number: self.delivery.call_count == number)
        await asyncio.sleep(0.1)
        self.assertEqual(self.texts(), ["copy 1", "copy 2", "copy 3"])
        self.refused.assert_not_called()

    async def test_typing_waits_for_a_web_copy_unless_the_iphone_is_blocked(self):
        phone = await self.phone()
        phone.delay = 0.1
        phone.copy(web_copy("large"))
        await self.until(lambda: not self.r.idle.is_set())
        self.assertTrue(await self.r.free())
        self.assertEqual(self.texts(), ["large"])
        # The same while the AI takes over, which ends the read. Only a real block refuses text.
        for blocked in (False, True):
            self.token, self.r.last = object(), None
            self.r.changed.set()
            await self.until(lambda: self.r.last == (31, phone.change))
            if blocked:
                phone.stalls.clear()
            phone.copy(web_copy("interrupted"))
            await self.until(lambda: not self.r.idle.is_set())
            self.token = None
            self.r.changed.set()
            with patch.object(sync, "LOOK_SECONDS", 0.05), patch.object(sync, "FREE_SECONDS", 0.5):
                self.assertIs(await self.r.free(), not blocked)
            self.assertIs(self.r.blocked, blocked)
        phone.stalls.set()
        self.assertEqual(self.texts(), ["large"])

    async def test_a_pc_copy_made_while_typing_wins_over_the_iphone(self):
        phone = await self.phone()
        await self.r.write(AsyncMock(return_value=snapshot(1))())
        with patch.object(sync, "QUIET_SECONDS", 0.1):
            self.r.written = time.monotonic()
            phone.copy(text_item("copied first"))
            await self.until(self.r.news.is_set)
            self.host.GetClipboardSequenceNumber.return_value = 8
            phone.stream.put_nowait({"Name": sync.PASTEBOARD_CHANGED_NOTIFICATION})
            await self.until(lambda: self.delivery.called)
        self.assertEqual(self.delivery.call_args.args[0].sequence, 7)

    async def test_copies_arrive_even_if_the_iphone_never_announces_them(self):
        with patch.object(sync, "LOOK_SECONDS", 0.01):
            phone = await self.phone()
            phone.relays = False
            phone.copy(text_item("silent"))
            await self.until(lambda: self.delivery.called)
            self.assertEqual(self.texts(), ["silent"])
            phone.relays = True
            phone.copy(text_item("announced"))
            await self.until(lambda: self.delivery.call_count == 2)
            await asyncio.sleep(0.02)
            phone.policies.clear()
            await asyncio.sleep(0.05)
            self.assertEqual(phone.policies, [])

    async def test_a_lost_connection_reads_the_same_copy_once_more(self):
        phone = await self.phone()
        phone.errors = [ConnectionError()]
        phone.copy(text_item("retried"))
        await self.until(lambda: self.delivery.called)
        self.assertEqual((self.texts(), phone.connections), (["retried"], 2))
        phone.stream.put_nowait(ConnectionError())
        phone.relays = False
        phone.copy(text_item("while disconnected"))
        await self.until(lambda: self.delivery.call_count == 2)
        self.assertEqual(self.texts()[1], "while disconnected")
        phone.relays = True
        phone.errors = [ConnectionError(), ConnectionError()]
        phone.copy(text_item("broken"))
        await self.until(lambda: self.refused.called)
        self.assertEqual((self.reasons(), phone.connections), ([("slow", "")], 4))
        phone.copy(text_item("next"))
        await self.until(lambda: self.delivery.call_count == 3)
        self.assertEqual(self.texts()[2], "next")

    async def test_a_copy_is_read_again_if_notifications_end_meanwhile(self):
        phone = await self.phone()
        phone.delay = 0.05
        phone.copy(web_copy("kept"))
        await self.until(lambda: sync.POLICY_ALL_RESOLVED in phone.policies)
        phone.stream.put_nowait(ConnectionError())
        await self.until(lambda: self.delivery.called)
        self.assertEqual((self.texts(), phone.connections), (["kept"], 2))

    async def test_a_failed_pc_write_that_changed_nothing_does_not_hide_the_next_copy(self):
        phone = await self.phone()
        self.r.heard = True  # No polling
        with self.assertRaises(ConnectionError):
            await self.r.write(AsyncMock(side_effect=ConnectionError)())
        await self.until(lambda: self.r.last == (31, 1))
        phone.copy(text_item("next"))
        await self.until(lambda: self.delivery.called)
        self.assertEqual(self.texts(), ["next"])

    async def test_a_cleared_clipboard_says_nothing(self):
        phone = await self.phone()
        phone.copy(text_item(""))
        await self.until(lambda: self.r.last == (31, 2) and len(phone.policies) == 2)
        phone.copy()
        await self.until(lambda: self.r.last == (31, 3))
        phone.copy(text_item(""), text_item("one"))
        await self.until(lambda: self.delivery.called)
        self.assertEqual(self.texts(), ["one"])
        self.refused.assert_not_called()

    async def test_a_large_reply_is_put_together_once_and_has_a_limit(self):
        content = {"command": "PULL_REPLY", "text": b"1234" * 100_000}
        raw = create_xpc_wrapper(content, message_id=1)
        parts = [raw[:10], *(raw[at : at + 16384] for at in range(10, len(raw), 16384))]

        async def read():
            frames = [NS(data=part) for part in (create_xpc_wrapper({}), *parts)]
            xpc = NS(send_request=AsyncMock(), _receive_next_data_frame=AsyncMock(side_effect=frames))
            return await PULL(NS(service=xpc), sync.POLICY_ALL_RESOLVED)

        with patch.object(sync.XpcWrapper, "parse", wraps=sync.XpcWrapper.parse) as parse:
            self.assertEqual(await read(), content)
        self.assertEqual(parse.call_count, 2)  # The empty message before it is skipped.
        with patch.object(sync, "MAX_REPLY", 100_000), self.assertRaises(sync.Unreadable) as refused:
            await read()
        self.assertEqual(refused.exception.reason, "size")

    async def test_links_text_and_size_limits(self):
        def link(value):
            return data_item("public.url", value)

        large, broken = ("size", ""), ("format", "public.utf8-plain-text")
        for value, expected in (
            (link(b"https://example.org"), "https://example.org"),
            (
                link(plistlib.dumps(["https://example.org", ""], fmt=plistlib.FMT_BINARY)),
                "https://example.org",
            ),
            (link(b"mailto:a@example.org"), "mailto:a@example.org"),
            (link(b"file:///local.txt"), ("format", "public.url")),
            (link(b"bplist00broken"), ("format", "public.url")),
            (link(plistlib.dumps({"a": 1}, fmt=plistlib.FMT_BINARY)), ("format", "public.url")),
            (text_item("A" * (sync.MAX_TEXT + 1)), large),
            (text_item("a\0b"), broken),
            (data_item("public.utf8-plain-text", b"\xff"), broken),
            (data_item("public.utf8-plain-text", b""), ""),
            ({"types": ["public.utf8-plain-text"], "data": {}}, broken),
            (data_item("public.png", b"invalid"), ("format", "public.png")),
            (data_item("public.jpeg", b"0" * (sync.MAX_IMAGE + 1)), large),
            (data_item("com.example.<b>x</b>", b"1"), ("format", "com.example.bxb")),
        ):
            try:
                result = (await sync.make_copy(snapshot(2, value), self.scope, 7)).text
            except sync.Unreadable as refused:
                result = refused.reason, refused.kind
            self.assertEqual(result, expected)

    async def test_image_copies_become_valid_dibs_and_never_load_rich_representations(self):
        for fmt, uti in (("PNG", "public.png"), ("JPEG", "public.jpeg"), ("WEBP", "org.webmproject.webp")):
            value = data_item(uti, encoded(fmt))
            result = await sync.make_copy(snapshot(2, value), self.scope, 7)
            self.assertFalse(result.text)
            self.assertEqual(struct.unpack_from("<ii", result.dib, 4), (17, 21))
            self.assertGreaterEqual(len(result.dib), 17 * 21 * 3)
        with patch.object(sync, "MAX_PIXELS", 20):
            with self.assertRaises(sync.Unreadable) as refused:
                sync.decoded_image(encoded("PNG"), b"png")
            self.assertEqual(refused.exception.reason, "size")
            self.assertFalse(sync.publish_screenshot(encoded("PNG"), 12, 33, lambda: True))

    async def test_an_iphone_photo_uses_the_decoder_of_attachments(self):
        picture = QImage(17, 21, QImage.Format.Format_RGB32)
        for uti in ("public.heic", "public.avif"):
            photo = snapshot(2, data_item(uti, b"photo"))
            with patch("iphonedesk.attachments.heif", return_value=picture) as decode:
                result = await sync.make_copy(photo, self.scope, 7)
            decode.assert_called_once_with(b"photo")
            self.assertEqual(struct.unpack_from("<ii", result.dib, 4), (17, 21))
            for failure, reason in ((attachments.LARGE_PICTURE, "size"), (attachments.HEIC, "format")):
                failed = attachments.Unusable(failure)
                with (
                    patch("iphonedesk.attachments.heif", side_effect=failed),
                    self.assertRaises(sync.Unreadable) as refused,
                ):
                    await sync.make_copy(photo, self.scope, 7)
                self.assertEqual(refused.exception.reason, reason)

    async def test_private_unknown_or_oversize_copies_never_request_payload(self):
        await self.baseline()
        concealed = promised(2)
        concealed["pasteboard"]["items"][0]["types"].append("org.nspasteboard.ConcealedType")
        transient = promised(3)
        transient["pasteboard"]["items"][0]["data"]["org.nspasteboard.TransientType"] = {}
        local = promised(4)
        local["sourceMetadata"] = {"localOnly": True}
        empty = promised(9)
        empty["pasteboard"]["items"] = []
        samples = [
            (concealed, ("protected", "")),
            (transient, ("protected", "")),
            (local, ("protected", "")),
            (promised(5, "public.rtf"), ("format", "public.rtf")),
            (promised(6, "com.apple.webarchive"), ("format", "com.apple.webarchive")),
            (promised(7, size=sync.MAX_TEXT + 1), ("size", "")),
            (promised(8, "public.jpeg", sync.MAX_IMAGE + 1), ("size", "")),
            (empty, None),
            (snapshot(10, expirationDate=111), ("protected", "")),
            ({"pasteboard": {"metadata": {}}}, None),
        ]
        self.pb.get.side_effect = [sample for sample, _ in samples]
        for _ in samples:
            await self.news()
        self.assertEqual(self.reasons(), [reason for _, reason in samples if reason])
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
            await self.news(scope)
            self.delivery.assert_not_called()
            self.refused.assert_not_called()

    async def test_echoes_from_pc_typing_and_restoration_are_ignored(self):
        await self.baseline()
        mirror = object.__new__(Mirror)
        mirror.receiver = self.r
        for revision in (2, 3, 4):
            await mirror.write_clipboard(AsyncMock(return_value=snapshot(revision))())
            self.pb.get.return_value = promised(revision)
            await self.news()
        self.delivery.assert_not_called()
        self.pb.get.side_effect = [promised(5), snapshot(5, text_item("new on device"))]
        await self.news()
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
        read = asyncio.create_task(self.news())
        self.pb.get.return_value = promised(2)
        await asyncio.sleep(0)
        self.assertFalse(read.done())
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await asyncio.wait_for(read, 1)
        self.delivery.assert_not_called()

    async def test_listener_starts_only_when_on_and_rebaselines_on_unlock(self):
        self.token = None
        phone = PhoneClipboard()
        self.service.side_effect, self.proxy.side_effect = phone.service, phone.proxy
        worker = asyncio.create_task(self.r.run())
        self.addAsyncCleanup(stop_task, worker)
        await asyncio.sleep(0.01)
        self.assertEqual(phone.connections, 0)
        self.token = object()
        self.r.changed.set()
        await self.until(lambda: self.r.last == (31, 1))
        phone.stream.put_nowait({"Name": "unrelated"})
        phone.copy(text_item("unlocked"))
        await self.until(lambda: self.delivery.called)
        self.cover.update({"lockScreenVisible": True})
        self.assertIsNone(self.r.scope())
        phone.relays = False
        phone.copy(text_item("on the Lock Screen"))
        await asyncio.sleep(0.01)
        self.cover.update({"lockScreenVisible": False})
        await self.until(lambda: self.r.last == (31, 3))
        self.assertEqual((self.texts(), phone.connections), (["unlocked"], 2))
        self.warn.assert_not_called()
        await stop_task(worker)
        self.assertIsNone(self.cover.on_change)

    async def test_a_wake_up_without_a_change_keeps_listening(self):
        phone = await self.phone()
        phone.relays = False
        phone.copy(text_item("copied at that moment"))
        for _ in range(3):
            self.r.changed.set()
            await asyncio.sleep(0.002)
        phone.stream.put_nowait({"Name": sync.PASTEBOARD_CHANGED_NOTIFICATION})
        await self.until(lambda: self.delivery.called)
        self.assertEqual((self.texts(), phone.connections), (["copied at that moment"], 1))

    async def test_clipboard_failure_does_not_end_the_listener_or_expose_an_error(self):
        self.proxy.side_effect = ConnectionError("sensitive details")
        task = asyncio.create_task(self.r.run())
        self.addAsyncCleanup(stop_task, task)
        await self.until(lambda: self.warn.called)
        self.warn.assert_called_once_with(self.scope)
        self.assertEqual(self.proxy.call_count, 2)  # A single failure recovers without a notice.
        self.assertFalse(task.done())
        self.cover.changed()  # Even in a new scope, one notice per share is enough.
        await self.until(lambda: self.proxy.call_count == 4)
        await asyncio.sleep(0.05)
        self.warn.assert_called_once()


PULL = sync.pull


class WindowsCopyTests(unittest.TestCase):
    def setUp(self):
        error = sync.winclip.error
        self.api = self.enterContext(patch.object(sync, "winclip"))
        self.api.error = error
        self.api.GetClipboardSequenceNumber.return_value = 33
        self.api.RegisterClipboardFormat.side_effect = lambda name: 501 if name.startswith("Exclude") else 502
        self.enterContext(patch.object(sync, "_ours", (0, 0)))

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

    def test_a_second_iphone_copy_is_not_mistaken_for_an_older_one(self):
        number = 33

        def rise(*args):
            nonlocal number
            number += 1

        self.api.GetClipboardSequenceNumber.side_effect = lambda: number
        for call in (self.api.EmptyClipboard, self.api.SetClipboardText, self.api.CloseClipboard):
            call.side_effect = rise
        scope = (object(), 1)
        first, second = (sync.Copy(scope, number, 1, text=text) for text in ("first", "second"))
        self.assertTrue(sync.publish(first, 12))
        self.assertTrue(sync.publish(second, 12))  # Announced before the first one arrived
        self.assertTrue(sync.publish(sync.Copy(scope, number, 1, text="third"), 12))
        waiting = sync.Copy(scope, number, 1, text="waiting")
        rise()  # Someone copies on the PC.
        self.assertFalse(sync.publish(waiting, 12))
        self.assertFalse(sync.publish(second, 12))
        waiting = sync.Copy(scope, number, 1, text="waiting")
        self.assertTrue(sync.publish(sync.Copy((), number, 1, dib=b"screenshot"), 12))
        self.assertFalse(sync.publish(waiting, 12))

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
        self.settings.value.side_effect = lambda key, default=False, **kw: self.stored.get(key, default)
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
            None, self.cover, lambda: self.engine.receiving(self.engine.generation), Mock(), Mock(), Mock()
        )
        self.window.status("live", "USB")

    def arrive(self, taken=True):
        """A copy from the iPhone reaches the window. Return what the window says about it."""
        item = sync.Copy(self.engine.receiver.scope(), 10, time.monotonic(), text="copied")
        self.engine.receiver.latest = item.started
        self.send.return_value = taken
        self.window.message.hide()
        self.window.receive_copy(item)
        return "" if self.window.message.isHidden() else self.window.toast_source

    def test_on_from_the_start_and_switched_off_for_one_phone_only(self):
        self.live(self.a)
        self.assertIsNotNone(self.engine.receive_token)
        menu = self.window.settings_actions()
        option = next(action for action in menu.actions() if action.text() == "iPhone → PC 자동 복사")
        self.assertTrue(option.isCheckable() and option.isChecked())
        option.trigger()
        menu.deleteLater()
        self.assertIsNone(self.engine.receive_token)
        self.assertIs(self.stored["receiveClipboard/" + self.a], False)
        self.live(self.b)
        self.assertIsNotNone(self.engine.receive_token)
        self.live(self.b, view_only=True)
        self.assertIsNone(self.engine.receive_token)
        self.live(self.a)
        self.assertIsNone(self.engine.receive_token)
        self.window.set_receiving(True)
        self.live(self.a)
        self.assertIsNotNone(self.engine.receive_token)

    def test_every_copy_is_announced_and_the_first_one_says_where_to_switch_it_off(self):
        self.live(self.a)
        self.assertIn("끌 수 있습니다", self.arrive())
        self.assertEqual(self.arrive(), "iPhone에서 복사한 내용을 PC로 가져왔습니다.")
        self.live(self.b)
        self.assertEqual(self.arrive(), "iPhone에서 복사한 내용을 PC로 가져왔습니다.")
        self.assertIn("PC에서 새로 복사한 내용", self.arrive(taken=False))
        self.window.showMinimized()
        self.assertEqual(self.arrive(), "")
        self.assertEqual(self.send.call_count, 5)

    def test_a_minimized_window_keeps_a_refusal_until_a_later_copy_arrives(self):
        self.live(self.a)
        self.arrive()
        self.window.message.hide()
        self.window.showMinimized()
        scope = self.engine.receiver.scope()
        self.window.copy_refused(scope, "format", "com.example.type")
        self.window.showNormal()
        self.assertFalse(self.window.message.isHidden())
        self.window.showMinimized()
        self.window.copy_refused(scope, "size", "")
        item = sync.Copy(scope, 10, time.monotonic(), text="copied")
        self.engine.receiver.latest = item.started
        self.window.receive_copy(item)
        self.assertTrue(self.window.message.isHidden())

    def test_an_unsaved_choice_is_not_reported_as_saved(self):
        self.live(self.a)
        self.settings.status.return_value = desk_window.QSettings.Status.AccessError
        self.window.set_receiving(False)
        self.assertIn("저장할 수 없습니다", self.window.toast_source)
        self.assertIsNone(self.engine.receive_token)

    def test_a_first_copy_behind_a_minimized_window_keeps_the_hint_for_the_next_one(self):
        self.live(self.a)
        self.window.showMinimized()
        self.assertEqual(self.arrive(), "")
        self.window.showNormal()
        self.assertIn("끌 수 있습니다", self.arrive())

    def test_a_refused_copy_says_why_without_its_content(self):
        self.live(self.a)
        e = self.engine
        for reason in ("protected", "size", "several", "slow", "format"):
            e.copy_refused.emit(e.receiver.scope(), reason, "")
            self.app.processEvents()
            self.assertEqual(self.window.toast_source, COPY_REFUSALS[reason])
        e.copy_refused.emit(e.receiver.scope(), "format", "com.example.type")
        self.app.processEvents()
        self.assertEqual(self.window.message.text(), "PC로 가져올 수 없는 형식입니다. (com.example.type)")
        self.window.set_language("en")
        for text in COPY_REFUSALS.values():
            self.assertTrue(self.window.ui(text).isascii() or "’" in self.window.ui(text))
        self.window.toast(FORMAT_REFUSED + "com.example.type)")
        self.assertEqual(
            self.window.message.text(), "This kind of copy can’t reach the PC. (com.example.type)"
        )
        old = e.receiver.scope()
        self.window.set_receiving(False)
        self.window.message.hide()
        self.window.copy_refused(old, "slow", "")
        self.assertTrue(self.window.message.isHidden())

    def test_ai_input_pauses_auto_copy_until_its_task_ends(self):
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
        access = PhoneAccess(e)
        self.assertTrue(access.grant("full"))
        self.assertEqual(e.receiver.scope(), original)  # The AI may act, but has not yet.
        access.end_turn()
        self.assertEqual(e.receiver.scope(), original)
        c._hold_copies(c.permission)
        self.assertIsNone(e.receiver.scope())
        self.assertFalse(self.window.accepts_copy(None))
        self.window.receive_copy(old)
        menu = self.window.settings_actions()
        self.assertTrue(any(a.isChecked() and "자동 복사 (일시 중지)" in a.text() for a in menu.actions()))
        menu.deleteLater()
        access.end_turn()
        self.assertEqual(access.choice, "full")
        self.assertFalse(c.acting)
        # A copy started by the last automated tap may still be on its way.
        self.assertIsNone(e.receiver.scope())
        with patch("iphonedesk.engine.time.monotonic", return_value=time.monotonic() + 3):
            self.assertIsNotNone(e.receiver.scope())
            self.assertNotEqual(e.receiver.scope(), original)
        self.assertTrue(self.stored["receiveClipboard/" + self.a])
        self.window.receive_copy(old)
        self.send.assert_not_called()
        c._hold_copies(c.permission)
        with patch("iphonedesk.engine.time.monotonic", return_value=time.monotonic() + 61):
            self.assertIsNotNone(e.receiver.scope())  # A task that never ends cannot keep it paused.
        self.window.set_receiving(False)
        access.revoke()
        self.assertFalse(c.acting)
        self.assertIsNone(e.receiver.scope())

    def test_open_settings_track_pauses_without_switching_auto_copy_off(self):
        from PySide6.QtWidgets import QCheckBox

        from iphonedesk.commands.control import Commands

        self.live(self.a)
        e = self.engine
        c = e.control = Commands(e, NS(view_only=False, closed=False, cover=self.cover), e.generation)
        self.addCleanup(c.close)
        self.window.set_receiving(True)
        grant = c.grant_chat(None, control=True)
        self.window.show_preferences()
        tabs = self.window.preferences.tabs
        tabs.setCurrentIndex(tabs.count() - 2)  # Input, right before AI.
        for paused in (False, True, False):
            c._hold_copies(grant) if paused else c.release_copies()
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
        self.stored["receiveClipboard/" + self.a] = False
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
            if app.n == 10:
                return promised(app.n, "com.example.type")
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
            patch.object(sync, "NotificationProxyService", return_value=seen),
            patch.object(sync, "PasteboardService", return_value=service),
            patch.object(sync, "pull", pull),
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
                e.control._hold_copies(e.control.grant_chat(None, control=True))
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
                e.loop.call_soon_threadsafe(copy, 10)
                wait_until(lambda: "com.example.type" in w.toast_source)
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
