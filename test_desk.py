"""Offline UI and transport checks. Does not open a device or a media session."""

import asyncio
import unittest
from itertools import pairwise
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import av
from PySide6.QtCore import QEvent, QMimeData, QPoint
from PySide6.QtGui import QColor, QImage, QInputMethodEvent, QWheelEvent
from PySide6.QtTest import QTest

import wireless
from desk import (
    CTRL,
    LEFT,
    MIDDLE,
    RIGHT,
    SHIFT,
    Engine,
    K,
    QApplication,
    Qt,
    Window,
    border_hit,
    icon,
    key_usages,
    pc_content,
)
from link import (
    CoverState,
    Mirror,
    NotReady,
    annex_b,
    device_hash,
    find_phone,
    hid,
    tunnel,
)


def app_screen():
    cover = CoverState()
    cover.update({"lockScreenVisible": False, "standByVisible": False})
    return cover


def fixture():
    frame = av.VideoFrame(402, 874, "bgra")
    plane = frame.planes[0]
    plane.update(b"\x18\x30\x72\xff" * (plane.buffer_size // 4))
    return (frame, 402, 874, 0)


class CoreTests(unittest.TestCase):
    def test_windows_default_and_app_language_override(self):
        import language

        with patch.object(language.ctypes, "windll") as dll:
            for langid, expected in ((0x0412, "ko"), (0x0409, "en"), (0x040C, "en"), (0, "en")):
                dll.kernel32.GetUserDefaultUILanguage.return_value = langid
                for setting in (None, False, "invalid", "auto"):
                    self.assertEqual(language.Language(setting).code, expected)
                self.assertEqual(language.Language("ko").code, "ko")
                self.assertEqual(language.Language("en").code, "en")

    def test_catalog_covers_app_messages_and_dynamic_status(self):
        import ast
        import re
        from pathlib import Path

        from language import Language
        from support import ROOT

        en = Language("en")
        exceptions = {
            "가",
            "힣",
            "한국어",
            "활성 미디어 세션 ",
            "개가 있습니다. iPhone에서 연결 기록을 확인하세요.",
        }
        for file in ("desk", "wireless", "link", "probe", "engine"):
            tree = ast.parse(Path(ROOT, file + ".py").read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                    continue
                text = node.value
                if re.search("[가-힣]", text) and text not in exceptions:
                    self.assertNotEqual(en(text), text, (file, node.lineno, text))
        self.assertEqual(
            en("USB 연결을 확인해 주세요. (TimeoutError)"), "Check the USB connection. (TimeoutError)"
        )
        self.assertEqual(
            en("10:03:01  ·  활성 미디어 세션 2개가 있습니다. iPhone에서 연결 기록을 확인하세요."),
            "10:03:01  ·  2 active media sessions. Check your iPhone’s connection history.",
        )
        self.assertEqual(en("iPhone에 이미지 복사 완료"), "Image copied to iPhone")

    def test_border_hit(self):
        for y, row in ((0, (13, 12, 14)), (200, (10, None, 11)), (499, (16, 15, 17))):
            self.assertEqual(tuple(border_hit(x, y, 400, 500, 6) for x in (2, 60, 396)), row)
        self.assertIsNone(border_hit(-1, 20, 400, 500, 6))
        self.assertIsNone(border_hit(200, 500, 400, 500, 6))
        for edge in (8, 10, 12, 16):
            self.assertEqual(border_hit(edge + 1, edge + 1, 400, 500, edge), 13)
            self.assertEqual(border_hit(399 - 2 * edge, 499, 400, 500, edge), 17)
            self.assertEqual(border_hit(edge - 1, 200, 400, 500, edge), 10)
            self.assertIsNone(border_hit(edge, 200, 400, 500, edge))
            self.assertIsNone(border_hit(399 - 2 * edge, 2 * edge, 400, 500, edge))

    def test_windows_ime_completes_only_the_expected_hangul(self):
        from unittest.mock import Mock

        from desk import finish_hangul

        native = Mock()
        native.ImmGetContext.return_value = 123
        native.ImmNotifyIME.return_value = True

        def composition(context, flag, buffer, length):
            self.assertEqual((context, flag), (123, 8))
            if buffer is not None:
                self.assertEqual(length, 2)
                buffer.raw = "울".encode("utf-16-le")
            return 2

        native.ImmGetCompositionStringW.side_effect = composition
        for draft in ("", "ㅇ", "ᄋ", "A", "a울"):
            self.assertFalse(finish_hangul(456, draft, native))
        native.ImmGetContext.assert_not_called()
        self.assertFalse(finish_hangul(456, "운", native))
        self.assertFalse(finish_hangul(456, "서울", native))
        self.assertTrue(finish_hangul(456, "울", native))
        native.ImmNotifyIME.assert_called_once_with(123, 0x15, 1, 0)
        self.assertEqual(native.ImmReleaseContext.call_count, 3)
        native.ImmReleaseContext.assert_called_with(456, 123)
        native.ImmNotifyIME.side_effect = OSError()
        with self.assertRaises(OSError):
            finish_hangul(456, "울", native)
        self.assertEqual(native.ImmReleaseContext.call_count, 4)

    def test_rotate(self):
        self.assertEqual(hid(0, 0, 90), (0, 65535))
        self.assertEqual(hid(0.25, 0.75, 180), (49151, 16384))
        self.assertEqual(hid(0.11, 0.18, -90), hid(0.82, 0.11))
        self.assertEqual(hid(1.1, -0.1), (65535, 0))

    def test_annex(self):
        self.assertEqual(annex_b(b"\0\0\0\x02ab\0\0\0\x03xyz"), b"\0\0\0\x01ab\0\0\0\x01xyz")
        with self.assertRaises(ValueError):
            annex_b(b"\0\0\0\xffab")

    def test_key(self):
        self.assertEqual(key_usages(K.Key_Escape, Qt.KeyboardModifier.NoModifier, ""), (41,))
        self.assertEqual(key_usages(K.Key_A, CTRL, "a"), (227, 4))
        self.assertEqual(key_usages(K.Key_A, SHIFT, "A"), (225, 4))
        self.assertEqual(key_usages(K.Key_At, SHIFT, "@"), (225, 31))
        self.assertEqual(key_usages(K.Key_Hangul, Qt.KeyboardModifier.NoModifier, ""), ())

    def test_paste_restore(self):
        from pymobiledevice3.remote.core_device.pasteboard_service import text_item

        def snap(text, n):
            return {"pasteboard": {"items": [text_item(text)], "metadata": {"nonce": 1, "changeCount": n}}}

        for changed in [False, True]:
            phone = SimpleNamespace(_ensure_keyboard=AsyncMock(), _rsd=None)
            monitor = object.__new__(Mirror)
            monitor.s = phone
            monitor.cover = app_screen()
            monitor.paste_keys = AsyncMock()
            ctx = AsyncMock()
            pb = ctx.__aenter__.return_value
            pb.get.side_effect = [
                snap("previous", 1),
                snap("previous", 1),
                snap("테스트", 2),
                snap("new", 3) if changed else snap("테스트", 2),
            ]
            pb.set_text.return_value = snap("테스트", 2)
            with patch("link.PasteboardService", return_value=ctx):
                asyncio.run(Mirror.paste(monitor, "테스트"))
            monitor.paste_keys.assert_awaited_once()
            if changed:
                pb.set.assert_not_awaited()
            else:
                pb.set.assert_awaited_once_with([text_item("previous")])


class BoundaryTests(unittest.IsolatedAsyncioTestCase):
    @patch("link.PIN_REQUIRED", False)
    async def test_usb_phone_only(self):
        usb = SimpleNamespace(serial="right", connection_type="USB")
        other = SimpleNamespace(serial="wrong", connection_type="USB")
        net = SimpleNamespace(serial="right", connection_type="Network")
        with patch("link.TARGET") as target, patch("link.list_devices", new_callable=AsyncMock) as discover:
            target.exists.return_value = True
            target.read_text.return_value = device_hash("right")
            discover.return_value = [net, other]
            with self.assertRaises(NotReady):
                await find_phone()
            discover.return_value = [net, other, usb]
            self.assertEqual(await find_phone(), "right")
            target.exists.return_value = False
            with self.assertRaises(NotReady):
                await find_phone()
            discover.return_value = [net, usb]
            self.assertEqual(await find_phone(), "right")
            discover.return_value = [net]
            with self.assertRaises(NotReady):
                await find_phone()

    async def test_registered_identity_is_an_iphone(self):
        from link import check_phone

        for paired, product, developer, accepted in [
            (False, "iPhone", True, False),
            (True, "iPad14,1", True, False),
            (True, "iPhone17,1", False, False),
            (True, "iPhone17,1", True, True),
        ]:
            with patch("link.create_using_usbmux", new_callable=AsyncMock) as connect:
                ld = connect.return_value.__aenter__.return_value
                ld.udid = "fake"
                ld.paired = paired
                ld.product_type = product
                ld.product_version = "27.2"
                ld.get_developer_mode_status.return_value = developer
                if accepted:
                    self.assertEqual(await check_phone("fake"), "27.2")
                else:
                    with self.assertRaises(NotReady):
                        await check_phone("fake")
                connect.assert_awaited_once_with(serial="fake", autopair=False, connection_type="USB")

    async def test_required_pin_survives_file_loss(self):
        with (
            patch("link.PIN_REQUIRED", True),
            patch("link.TARGET") as target,
            patch("link.list_devices", return_value=[SimpleNamespace(serial="right", connection_type="USB")]),
        ):
            target.exists.return_value = False
            with self.assertRaises(NotReady):
                await find_phone(device_hash("right"))

    async def test_usb_provider(self):
        with (
            patch("link.create_using_usbmux") as client,
            patch("link.CoreDeviceTunnelProxy.create") as create,
        ):
            handle = tunnel("selected")
            provider = await handle.provider_factory()
            client.assert_awaited_once_with(serial="selected", connection_type="USB", autopair=False)
            create.assert_awaited_once_with(client.return_value)
            self.assertIs(provider.service, create.return_value)
            self.assertFalse(handle.remotepairing_fallback)

    async def test_no_automatic_retry(self):
        with patch("engine.find_phone", new_callable=AsyncMock, side_effect=NotReady("offline")) as check:
            e = Engine()
            worker = asyncio.create_task(e.main())
            await asyncio.sleep(0.02)
            self.assertEqual(check.await_count, 0)
            e.change(True)
            await asyncio.sleep(0.08)
            self.assertEqual(check.await_count, 1)
            self.assertFalse(e.enabled)
            self.assertFalse(e.running)
            e.closing = True
            e.change(False)
            await asyncio.wait_for(worker, 1)

    async def test_idle_service_health_and_lock(self):
        m = object.__new__(Mirror)
        m.last_input = asyncio.get_running_loop().time() - 14
        m.need_refresh = False
        m.cover = app_screen()
        health = AsyncMock(return_value={"connectedServices": [{"_ServiceID": 257}]})
        m.s = SimpleNamespace(
            _rsd=None,
            _uhs=SimpleNamespace(list_connected_services=health),
            _touch_service_id=257,
            _kb_service_id=None,
        )
        m.reset_input = AsyncMock()
        await m.prepare_input()
        await m.prepare_input()
        health.assert_awaited_once()
        m.reset_input.assert_not_awaited()
        m.last_input -= 18
        m.s._kb_service_id = 900
        await m.prepare_input()
        m.reset_input.assert_awaited_once()
        m.cover.update({"standByVisible": True, "lockScreenVisible": True})
        with self.assertRaises(NotReady):
            await m.prepare_input()
        self.assertEqual(health.await_count, 2)

    async def test_notification_center_navigation(self):
        panel = app_screen()
        panel.update({"lockScreenVisible": True, "standByVisible": False})
        rsd = SimpleNamespace(get_value=AsyncMock(return_value=False))
        for action in ("down", "home", "scroll", "gesture", "switcher", "notifications"):
            await panel.check(rsd, action)
        self.assertEqual(rsd.get_value.await_count, 6)
        for action in ("copy", "clipboard", "typing", "paste", "key"):
            with self.assertRaises(NotReady):
                await panel.check(rsd, action)
        panel.update({"lockScreenVisible": False})
        await panel.check(rsd, "typing")

    async def test_lock_fails_closed(self):
        rsd = SimpleNamespace(get_value=AsyncMock(return_value=False))
        state = CoverState()
        for view in ({}, {"lockScreenVisible": True}, {"lockScreenVisible": False, "standByVisible": True}):
            state.update(view)
            for action in ("down", "notifications"):
                with self.assertRaises(NotReady):
                    await state.check(rsd, action)
        rsd.get_value.assert_not_awaited()
        for protected in (None, True, 0, TimeoutError()):
            panel = app_screen()
            panel.update({"lockScreenVisible": True})
            rsd.get_value = AsyncMock(side_effect=[protected])
            with self.assertRaises(NotReady):
                await panel.check(rsd, "scroll")

    async def test_display_off_revokes_cover_touch(self):
        screen = app_screen()
        rsd = SimpleNamespace(get_value=AsyncMock(return_value=False))
        screen.update({"lockScreenVisible": True})
        screen.display({"backlightState": "off"})
        with self.assertRaises(NotReady):
            await screen.check(rsd, "key")
        screen.display({"backlightState": "activeOn"})
        with self.assertRaises(NotReady):
            await screen.check(rsd, "down")
        rsd.get_value.assert_not_awaited()
        screen.update({"lockScreenVisible": False})
        await screen.check(rsd, "down")

    async def test_cover_change_during_check(self):
        screen = app_screen()
        screen.update({"lockScreenVisible": True})

        async def change(**kwargs):
            screen.update({"lockScreenVisible": False})
            return False

        with self.assertRaises(NotReady):
            await screen.check(SimpleNamespace(get_value=change), "down")

    async def test_notification_swipes_follow_the_panel(self):
        from pymobiledevice3.remote.core_device.hid_service import (
            DIGITIZER_EDGE_BOTTOM,
            DIGITIZER_EDGE_LEFT,
            DIGITIZER_EDGE_RIGHT,
            DIGITIZER_EDGE_TOP,
        )

        m = object.__new__(Mirror)
        drag = AsyncMock()
        m.s = SimpleNamespace(_ensure_hid=AsyncMock(), _indigo=SimpleNamespace(drag=drag))
        for rotation, top, bottom in (
            (0, DIGITIZER_EDGE_TOP, DIGITIZER_EDGE_BOTTOM),
            (90, DIGITIZER_EDGE_LEFT, DIGITIZER_EDGE_RIGHT),
            (180, DIGITIZER_EDGE_BOTTOM, DIGITIZER_EDGE_TOP),
            (270, DIGITIZER_EDGE_RIGHT, DIGITIZER_EDGE_LEFT),
        ):
            m.s._display_rotation = rotation
            m.cover = app_screen()
            for opening, edge in ((True, top), (False, bottom)):
                if not opening:
                    m.cover.update({"lockScreenVisible": True})
                await m.swipe_cover(opening=opening)
                x1, y1, x2, y2 = drag.await_args.args
                self.assertEqual(drag.await_args.kwargs["edge"], edge)
                self.assertTrue(all(0 < v < 1 for v in (x1, y1, x2, y2)))
                self.assertGreater(abs(x2 - x1) + abs(y2 - y1), 0.5)
                if rotation == 0:
                    if opening:
                        self.assertLess(x1, 0.4)
                        self.assertLess(y1, 0.01)
                        self.assertGreater(y2, 0.6)
                    else:
                        self.assertGreater(y1, 0.99)
                        self.assertLess(y2, 0.5)

        # A state change while acquiring the device cancels the pending gesture.
        m.s._ensure_hid.side_effect = lambda: m.cover.display({"backlightState": "off"})
        with self.assertRaises(NotReady):
            await m.swipe_cover(opening=False)
        self.assertEqual(drag.await_count, 8)

    async def test_cover_buttons_issue_one_swipe_per_action(self):
        from time import monotonic

        m = SimpleNamespace(
            point=None,
            cover=SimpleNamespace(visible=True),
            prepare_input=AsyncMock(),
            swipe_cover=AsyncMock(),
            home=AsyncMock(),
            switcher=AsyncMock(),
        )
        e = Engine()
        e.running = True
        e.available = asyncio.Event()
        worker = asyncio.create_task(e.inputs(m))
        try:
            for visible, action in (
                (False, "notifications"),
                (True, "notifications"),
                (True, "home"),
                (True, "switcher"),
            ):
                m.cover.visible = visible
                done = asyncio.Event()
                m.swipe_cover.side_effect = lambda signal=done, **kwargs: signal.set()
                e.enqueue(e.generation, action, (), monotonic())
                await asyncio.wait_for(done.wait(), 1)
                m.prepare_input.assert_awaited_once_with(action)
                m.swipe_cover.assert_awaited_once_with(opening=not visible)
                m.swipe_cover.reset_mock()
                m.prepare_input.reset_mock()
            m.home.assert_not_awaited()
            m.switcher.assert_not_awaited()
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)

    async def test_recovery_does_not_replay(self):
        from time import monotonic

        m = SimpleNamespace(
            point=None,
            prepare_input=AsyncMock(),
            touch=AsyncMock(side_effect=ConnectionError()),
            reset_input=AsyncMock(),
        )
        e = Engine()
        e.running = True
        e.available = asyncio.Event()
        worker = asyncio.create_task(e.inputs(m))
        try:
            e.enqueue(e.generation, "down", ((18, 10),), monotonic())
            e.enqueue(e.generation, "up", ((18, 10),), monotonic())
            await asyncio.sleep(0.03)
            m.touch.assert_awaited_once()
            m.reset_input.assert_awaited_once()
            e.enqueue(e.generation, "reset", (), monotonic())
            await asyncio.sleep(0.03)
            self.assertEqual(m.reset_input.await_count, 2)
            self.assertEqual(m.touch.await_count, 1)
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)

    async def test_hid_attachment_clears_active_touch(self):
        m = object.__new__(Mirror)
        m.s = SimpleNamespace(_stop_hid=AsyncMock())
        m.touch = AsyncMock()
        m.attach_input = AsyncMock()
        m.point = (17, 22)
        await m.reset_input()
        m.touch.assert_awaited_once_with((17, 22), False)
        self.assertIsNone(m.point)
        m.s._stop_hid.assert_awaited_once()
        m.attach_input.assert_awaited_once()

    async def test_home_release_on_cancel(self):
        down = asyncio.Event()

        async def send(page, code, pressed):
            if pressed == 1:
                down.set()

        out = AsyncMock(side_effect=send)
        mock = object.__new__(Mirror)
        mock.s = SimpleNamespace(_ensure_hid=AsyncMock(), _indigo=SimpleNamespace(send_button=out))
        task = asyncio.create_task(Mirror.home(mock))
        await asyncio.wait_for(down.wait(), 1)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        self.assertEqual([call.args[2] for call in out.await_args_list], [1, 2])

    async def test_input_generation(self):
        e = Engine()
        e.available = asyncio.Event()
        e.running = True
        e.generation = 8
        e.enqueue(7, "key", (41,), 0)
        self.assertFalse(e.pending)
        e.enqueue(8, "down", ((12, 12),), 0)
        e.enqueue(8, "move", ((20, 30),), 0)
        e.enqueue(8, "move", ((21, 31),), 0)
        e.enqueue(8, "up", ((25, 32),), 0)
        self.assertEqual([ev[0] for ev in e.pending], ["down", "move", "up"])
        self.assertEqual(e.pending[1][1], ((21, 31),))

    async def test_switcher_uses_two_home_presses(self):
        phone = SimpleNamespace(home=AsyncMock())
        await Mirror.switcher(phone)
        self.assertEqual(phone.home.await_count, 2)

    async def test_keyboard_chord(self):
        keys = AsyncMock()
        phone = object.__new__(Mirror)
        phone.cover = app_screen()
        phone.s = SimpleNamespace(
            _ensure_keyboard=AsyncMock(), _kb_service_id=27, _uhs=SimpleNamespace(send_keyboard=keys)
        )
        await Mirror.paste_keys(phone)
        self.assertEqual([call.args[1] for call in keys.await_args_list], [(227,), (227, 25), (227,), ()])

    async def test_clipboard_payload(self):
        from pymobiledevice3.remote.core_device.pasteboard_service import (
            data_item,
            text_item,
        )

        mime = QMimeData()
        self.assertIsNone(pc_content(mime))
        mime.setText("한글\r\n🙂")
        self.assertEqual(pc_content(mime), "한글\n🙂")
        im = QImage(40, 50, QImage.Format.Format_ARGB32)
        im.fill(QColor("green"))
        pic = QMimeData()
        pic.setImageData(im)
        payload = pc_content(pic)
        self.assertTrue(payload.startswith(b"\x89PNG"))
        m = object.__new__(Mirror)
        m.cover = app_screen()
        m.s = SimpleNamespace(_rsd=None, _ensure_keyboard=AsyncMock())
        m.paste_keys = AsyncMock()
        ctx = AsyncMock()
        pb = ctx.__aenter__.return_value
        with patch("link.PasteboardService", return_value=ctx):
            pb.get.return_value = {"pasteboard": {"items": [data_item("public.png", payload)]}}
            await m.transfer(payload, paste=False)
            m.paste_keys.assert_not_called()
            m.s._ensure_keyboard.assert_not_called()
            pb.set.assert_awaited_once_with([data_item("public.png", payload)])
            with self.assertRaises(NotReady):
                await m.transfer("different")
            m.paste_keys.assert_not_called()
            pb.get.return_value = {"pasteboard": {"items": [text_item("테스트")]}}
            await m.transfer("테스트")
            m.paste_keys.assert_awaited_once()
            self.assertEqual(pb.set.await_count, 1)

    async def test_other_session_untouched(self):
        fake = SimpleNamespace(s=SimpleNamespace(_rsd=None))
        ctx = AsyncMock()
        ds = ctx.__aenter__.return_value
        ds.get_media_stream_server_status.return_value = {"running": True, "sessions": [{"connection": {}}]}
        with patch("link.DisplayService", return_value=ctx), self.assertRaises(NotReady):
            await Mirror.start(fake)
        ds.stop_media_stream.assert_not_awaited()


class WirelessTests(unittest.IsolatedAsyncioTestCase):
    async def test_multi_usb_rechecks_exact_identity(self):
        first = SimpleNamespace(serial="one", connection_type="USB")
        second = SimpleNamespace(serial="two", connection_type="USB")
        network = SimpleNamespace(serial="three", connection_type="Network")
        with (
            patch("link.list_devices", return_value=[first, second, network]) as ls,
            patch("link.allowed_phones", return_value=None) as pins,
        ):
            self.assertEqual(await find_phone(device_hash("two")), "two")
            with self.assertRaises(NotReady):
                await find_phone(device_hash("three"))
            pins.return_value = {device_hash("one")}
            with self.assertRaises(NotReady):
                await find_phone(device_hash("two"))
            ls.return_value = [second]
            with self.assertRaises(NotReady):
                await find_phone(device_hash("one"))

    def test_pin_files_round_trip_and_reject_malformed_records(self):
        from unittest.mock import MagicMock

        from link import read_hashes, remember

        path = MagicMock()
        path.is_file.return_value = True
        path.read_text.return_value = device_hash("one") + "\n"
        remember(path, device_hash("two"))
        pending = path.with_suffix.return_value
        pending.replace.assert_called_once_with(path)
        path.read_text.return_value = pending.write_text.call_args.args[0]
        self.assertEqual(read_hashes(path), {device_hash("one"), device_hash("two")})
        remember(path, device_hash("two"))
        self.assertEqual(pending.replace.call_count, 1)
        for invalid in ["", device_hash("one") + "\ngarbage\n", "?" * 64]:
            path.read_text.return_value = invalid
            with self.assertRaises(NotReady):
                read_hashes(path)

    async def test_usb_listing_uses_only_trusted_iphone_names(self):
        with (
            patch("wireless.usb_devices", return_value={"a": "alpha"}),
            patch("wireless.create_using_usbmux") as client,
        ):
            ld = client.return_value.__aenter__.return_value
            ld.all_values = {"DeviceName": " \u202eMy\n iPhone  "}
            ld.udid, ld.product_type, ld.paired = "alpha", "iPhone17,1", True
            self.assertEqual(await wireless.usb_listing(), ({"a": "My iPhone"}, False))
            client.assert_awaited_once_with(serial="alpha", connection_type="USB", autopair=False)
            ld.paired = False
            self.assertEqual(await wireless.usb_listing(), ({}, True))
            ld.paired = True
            ld.udid = "different"
            self.assertEqual(await wireless.usb_listing(), ({}, True))
            ld.udid, ld.product_type = "alpha", "iPad17,1"
            self.assertEqual(await wireless.usb_listing(), ({}, True))

    async def test_add_trusted_usb_requires_live_check_and_keeps_old_pins(self):
        first = device_hash("one")
        second = device_hash("two")
        with (
            patch("wireless.allowed_phones", return_value={first}),
            patch("wireless.usb_devices", return_value={second: "two"}),
            patch("wireless.usb_name", side_effect=NotReady("missing trust")) as check,
            patch("wireless.remember") as save,
        ):
            with self.assertRaises(NotReady):
                await wireless.add_usb(first)
            with self.assertRaises(NotReady):
                await wireless.add_usb(second)
            save.assert_not_called()
            check.side_effect = None
            await wireless.add_usb(second)
            check.assert_awaited_with("two")
            save.assert_called_once_with(wireless.TARGET, second)

    async def test_picker_matches_names_and_multiple_authorized_wifi_phones(self):
        a, b, c = map(device_hash, ["one", "two", "three"])
        pins = {a, b}

        def answer(tag, ip):
            return SimpleNamespace(
                properties={"identifier": "peer", "authTag": tag},
                port=54123,
                addresses=[SimpleNamespace(ip=ip)],
            )

        replies = [
            answer("A", "192.168.0.9"),
            answer("X", "192.168.0.10"),
            answer("B", "192.168.0.11"),
            answer("A", "192.168.0.9"),
        ]
        with (
            patch("wireless.allowed_phones", return_value=pins),
            patch("wireless.registered_phones", return_value=pins),
            patch("wireless.iter_remote_paired_identifiers", return_value=["one", "two", "three"]),
            patch("wireless.usb_listing", return_value=({a: "Test", c: "Test"}, False)),
            patch("wireless.record_key", side_effect=lambda s: {"one": "A", "two": "B"}[s]),
            patch("wireless.lan_interfaces", return_value={"local": True}),
            patch("wireless.browse_remotepairing", return_value=replies) as browse,
            patch("wireless.validate_auth_tag", side_effect=lambda key, i, tag: key == tag),
            patch("wireless.local_route", return_value=True) as route,
            patch("wireless.UserspaceRsdTunnel") as tunnel,
        ):
            phones, hint = await wireless.discover()
            self.assertFalse(hint)
            self.assertEqual(len(phones), 3)
            indexed = {p.digest: p for p in phones}
            self.assertEqual(indexed[a], wireless.Phone(a, "Test", True, True, "192.168.0.9"))
            self.assertEqual(indexed[b], wireless.Phone(b, "", False, True, "192.168.0.11"))
            self.assertFalse(indexed[c].available)
            self.assertFalse(indexed[c].allowed)
            self.assertEqual(wireless.selected_phone(b), "two")
            with self.assertRaises(NotReady):
                wireless.selected_phone()
            with self.assertRaises(NotReady):
                wireless.selected_phone(c)
            browse.assert_awaited_once()
            tunnel.assert_not_called()
            self.assertNotIn("192.168.0.10", [call.args[0] for call in route.call_args_list])

    async def test_wifi_listing_works_without_apple_usb_service(self):
        with (
            patch("wireless.usb_listing", side_effect=ConnectionRefusedError),
            patch("wireless.allowed_phones", return_value=None),
            patch("wireless.wifi_listing", return_value=({"a"}, {"a": "192.168.0.10"}, {})),
        ):
            phones, hint = await wireless.discover()
            self.assertFalse(hint)
            self.assertTrue(phones[0].available)
            self.assertFalse(phones[0].usb)

    async def test_picker_never_probes_network_before_registration(self):
        with (
            patch("wireless.registered_phones", return_value=set()),
            patch("wireless.browse_remotepairing") as browse,
            patch("wireless.iter_remote_paired_identifiers") as records,
        ):
            self.assertEqual(await wireless.wifi_listing(), (set(), {}, {}))
            browse.assert_not_awaited()
            records.assert_not_called()

    async def test_inspect_only_selected_phone_without_stream(self):
        with (
            patch("engine.probe", return_value={"sessions": 0, "running": False}) as check,
            patch("engine.Mirror") as media,
        ):
            e = Engine()
            e.change(True, "check_wifi", "selection")
            await e.session(e.generation)
            check.assert_awaited_once_with(True, "selection")
            media.assert_not_called()
            self.assertIn("없습니다", e.reason)

    async def test_wifi_session_targets_selected_phone_and_remembers_name(self):
        digest = device_hash("chosen")
        e = Engine()
        names = []
        e.verified_name.connect(lambda key, name: names.append((key, name)))
        e.change(True, "wifi", digest)
        with patch("wireless.connect") as wifi, patch.object(e, "stream", new_callable=AsyncMock) as stream:
            rsd = wifi.return_value.__aenter__.return_value
            rsd.product_version = "27"
            rsd.get_value.return_value = "Test\nPhone"
            await e.session(e.generation)
            wifi.assert_called_once_with(digest)
            stream.assert_awaited_once_with(rsd, e.generation, "27")
            self.assertEqual(names, [(digest, "Test Phone")])

    @patch("link.PIN_REQUIRED", False)
    def test_wifi_requires_explicit_selection_and_respects_usb_pin(self):
        with (
            patch("wireless.WIFI_TARGET") as wifi,
            patch("link.TARGET") as usb,
            patch("wireless.iter_remote_paired_identifiers", return_value=["other", "target"]) as records,
        ):
            wifi.is_file.return_value = False
            with self.assertRaises(NotReady):
                wireless.selected_phone()
            records.assert_not_called()
            wifi.is_file.return_value = True
            wifi.read_text.return_value = device_hash("target")
            usb.exists.return_value = False
            self.assertEqual(wireless.selected_phone(), "target")
            usb.exists.return_value = True
            usb.read_text.return_value = device_hash("other")
            with self.assertRaises(NotReady):
                wireless.selected_phone()
            usb.read_text.return_value = device_hash("target")
            records.return_value = ["other"]
            with self.assertRaises(NotReady):
                wireless.selected_phone()

    async def test_wifi_register_only_over_trusted_usb(self):
        with (
            patch("wireless.find_phone", return_value="phone"),
            patch("wireless.check_phone", return_value="27.2"),
            patch("wireless.create_using_usbmux") as usb,
            patch("wireless.RemotePairingLockdownService.create") as channel,
            patch("wireless.record_key") as key,
            patch("wireless.remember") as remember,
            patch("wireless.WIFI_TARGET") as pin,
        ):
            ld = usb.return_value.__aenter__.return_value
            ld.all_values = {"DeviceName": "Label"}
            ld.udid, ld.product_type, ld.paired = "different", "iPhone", True
            with self.assertRaises(NotReady):
                await wireless.register()
            channel.assert_not_awaited()
            ld.udid, ld.paired = "phone", False
            with self.assertRaises(NotReady):
                await wireless.register()
            pin.write_text.assert_not_called()
            ld.paired = True
            service = channel.return_value
            service.connect.side_effect = wireless.RemotePairingCompletedError
            await wireless.register()
            usb.assert_awaited_with(serial="phone", connection_type="USB", autopair=False)
            channel.assert_awaited_once_with(ld)
            service.connect.assert_awaited_once_with(autopair=True)
            service.close.assert_awaited_once()
            key.assert_called_once_with("phone")
            remember.assert_called_once_with(pin, device_hash("phone"), wifi=True)

    async def test_failed_pairing_preserves_the_selection(self):
        with (
            patch("wireless.find_phone", return_value="new"),
            patch("wireless.check_phone", side_effect=NotReady("not trusted")),
            patch("wireless.create_using_usbmux") as usb,
            patch("wireless.WIFI_TARGET") as pin,
        ):
            with self.assertRaises(NotReady):
                await wireless.register()
            usb.assert_not_awaited()
            pin.write_text.assert_not_called()

    def test_routes_reject_usb_tether_and_cross_network_destinations(self):
        def adapter(name, address):
            ip = SimpleNamespace(ip=address, is_IPv4=True, network_prefix=24)
            return SimpleNamespace(nice_name=name, ips=[ip])

        adapters = [
            adapter("Apple Mobile Device Ethernet", "172.20.10.3"),
            adapter("Intel Ethernet", "192.168.10.12"),
            adapter("Bluetooth PAN", "192.168.11.10"),
        ]
        with patch("wireless.ifaddr.get_adapters", return_value=adapters):
            routes = wireless.lan_interfaces()
        self.assertEqual(len(routes), 1)
        with patch("wireless.socket.socket") as s:
            for ip in (
                "127.0.0.1",
                "192.168.10.12",
                "172.20.10.1",
                "192.168.11.1",
                "169.254.1.1",
                "224.0.0.251",
                "fe80::1",
            ):
                self.assertFalse(wireless.local_route(ip, routes))
            s.assert_not_called()
            probe = s.return_value.__enter__.return_value
            probe.getsockname.return_value = ("172.20.10.3", 4000)
            self.assertFalse(wireless.local_route("192.168.10.14", routes))
            probe.getsockname.return_value = ("192.168.10.12", 4000)
            self.assertTrue(wireless.local_route("192.168.10.14", routes))
            probe.send.assert_not_called()

    async def test_bonjour_accepts_only_verified_phone_and_late_lan_response(self):
        def answer(tag, ip):
            return SimpleNamespace(
                properties={"identifier": "peer", "authTag": tag},
                port=49153,
                addresses=[SimpleNamespace(ip=ip)],
            )

        cable = answer("correct", "172.20.10.1")
        wrong = answer("other", "192.168.0.199")
        phone = answer("correct", "192.168.0.8")
        with (
            patch("wireless.record_key", return_value=b"test"),
            patch("wireless.lan_interfaces", return_value={"lan": True}),
            patch(
                "wireless.browse_remotepairing", side_effect=[[wrong, cable], [cable, phone, phone]]
            ) as browse,
            patch("wireless.validate_auth_tag", side_effect=lambda k, i, t: t == "correct"),
            patch("wireless.local_route", side_effect=lambda ip, r: ip.startswith("192.168.")) as route,
        ):
            addresses = [a async for a in wireless.addresses("phone")]
            self.assertEqual(addresses, [("192.168.0.8", 49153)])
            self.assertEqual(browse.await_count, 2)
            self.assertNotIn("192.168.0.199", [c.args[0] for c in route.call_args_list])

    async def test_rapid_refresh_waits_for_fresh_authenticated_answers(self):
        phone = SimpleNamespace(
            properties={"identifier": "id", "authTag": "verified"},
            port=49153,
            addresses=[SimpleNamespace(ip="192.168.0.1")],
        )
        with (
            patch("wireless.lan_interfaces", return_value={"lan": True}),
            patch("wireless.browse_remotepairing", side_effect=[[], [], [phone], [], [], []]) as browse,
            patch("wireless.validate_auth_tag", return_value=True),
            patch("wireless.local_route", return_value=True),
        ):
            found = [peer async for peer in wireless.endpoints({"device": b"key"}, listing=True)]
            self.assertEqual(found, [("device", "192.168.0.1", 49153)])
            self.assertEqual(
                [peer async for peer in wireless.endpoints({"device": b"key"}, listing=True)], []
            )
            waits = [c.kwargs["timeout"] for c in browse.await_args_list]
            self.assertGreater(waits[0], 1)
            self.assertGreaterEqual(waits[1], 2 * waits[0])
            self.assertTrue(all(t > 1 for t in waits))
            self.assertLess(sum(waits[:3]), 6)

    async def test_wireless_rechecks_identity_and_does_not_fall_back(self):
        endpoint = ("192.168.0.8", 49153)

        async def candidates(serial):
            yield endpoint

        with (
            patch("wireless.selected_phone", return_value="phone"),
            patch("wireless.addresses", candidates),
            patch("wireless.UserspaceRsdTunnel") as make,
            patch("wireless.create_using_usbmux") as usb,
        ):
            conn = AsyncMock()
            make.return_value = conn
            rsd = conn.aopen.return_value
            rsd.udid = "wrong"
            rsd.product_version = "27.2"
            rsd.product_type = "iPhone17,1"
            rsd.peer_info = {"Services": {wireless.DisplayService.SERVICE_NAME: {}}}
            rsd.get_developer_mode_status.return_value = True
            for state in ("mismatch", "developer off", "missing service", "unreachable", "ready"):
                rsd.udid = "other" if state == "mismatch" else "phone"
                rsd.get_developer_mode_status.return_value = state != "developer off"
                rsd.peer_info = {
                    "Services": {}
                    if state == "missing service"
                    else {wireless.DisplayService.SERVICE_NAME: {}}
                }
                conn.aopen.side_effect = ConnectionRefusedError() if state == "unreachable" else None
                if state == "ready":
                    async with wireless.connect() as peer:
                        self.assertIs(peer, rsd)
                else:
                    with self.subTest(state=state), self.assertRaises(NotReady):
                        async with wireless.connect():
                            self.fail("Unverified phone selected")
            self.assertEqual(conn.aclose.await_count, 5)
            make.assert_called_with(
                serial="phone",
                autopair=False,
                remotepairing=True,
                remotepairing_address=endpoint,
                remotepairing_fallback=False,
            )
            usb.assert_not_awaited()

    async def test_no_wifi_discovery_on_usb_request(self):
        e = Engine()
        e.change(True, "usb")
        with (
            patch("engine.find_phone", side_effect=NotReady("USB absent")),
            patch("wireless.connect") as wifi,
        ):
            with self.assertRaises(NotReady):
                await e.session(e.generation)
            wifi.assert_not_called()

    async def test_stream_cancel_does_not_restart_or_use_usb(self):
        e = Engine()
        e.change(True, "wifi")
        with (
            patch("engine.find_phone") as usb,
            patch("wireless.connect") as wifi,
            patch.object(e, "stream", side_effect=asyncio.CancelledError) as stream,
        ):
            rsd = wifi.return_value.__aenter__.return_value
            rsd.product_version = "27"
            with self.assertRaises(asyncio.CancelledError):
                await e.session(e.generation)
            stream.assert_awaited_once_with(rsd, e.generation, "27")
            wifi.return_value.__aexit__.assert_awaited_once()
            usb.assert_not_called()


class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a = QApplication.instance() or QApplication([])
        cls.a.setStyle("Fusion")

    def setUp(self):
        self.enterContext(patch("language.windows_language", return_value="ko"))
        prefs = self.enterContext(patch("desk.QSettings")).return_value
        prefs.contains.return_value = False
        prefs.value.return_value = None
        self.enterContext(patch("wireless.registered", return_value=False))
        self.e = Engine()
        self.events = []
        self.e.send = lambda *r: self.events.append(r)
        self.w = Window(self.e)
        self.w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.w.resize(446, 969)
        self.w.show()
        self.a.processEvents()
        self.v = self.w.view

    def live(self):
        self.e.running = self.e.enabled = True
        self.w.status("live", "USB")
        self.v.frame(fixture())
        self.a.processEvents()
        self.v.grab()

    def tearDown(self):
        self.w.hide()
        self.w.deleteLater()
        self.a.processEvents()

    def test_initial(self):
        self.assertFalse(self.e.enabled)
        self.assertTrue(self.w.view.isHidden())
        self.assertEqual(self.events, [])

    def test_first_use_is_a_refresh_only_until_a_phone_is_found(self):
        with patch.object(wireless, "registered", return_value=False):
            for lang in ("ko", "en"):
                self.w.set_language(lang)
                self.w.show_phones(0, [], "iPhone의 잠금을 풀고 USB로 연결해 주세요.")
                self.a.processEvents()
                self.assertTrue(self.w.intro.isVisible())
                self.assertIn("https://apps.microsoft.com/detail/", self.w.steps[0].text())
                self.assertIn("USB", self.w.steps[1].text())
                self.assertTrue(self.w.connect_btn.isHidden() and self.w.wifi_btn.isHidden())
                with patch.object(self.e, "request_scan", return_value=True) as scan:
                    self.w.find_btn.click()
                    scan.assert_called_once()
                    self.assertFalse(self.w.find_btn.isEnabled())
                self.w.show_phones(0, [wireless.Phone(device_hash("a"), "Phone", True, False)], "")
                self.assertTrue(self.w.intro.isHidden() and self.w.find_btn.isHidden())
                self.assertTrue(self.w.connect_btn.isVisible() and self.w.connect_btn.isEnabled())
                self.assertFalse(self.e.enabled)

    def test_picker_does_not_guess_or_switch_if_selected_phone_disappears(self):
        a = wireless.Phone(device_hash("a"), "iPhone", True, True, "192.168.0.3")
        b = wireless.Phone(device_hash("b"), "iPhone", True, True, "192.168.0.4")
        self.w.show_phones(0, [a, b], "")
        self.a.processEvents()
        self.assertIsNone(self.w.selected_phone())
        self.assertNotEqual(
            self.w.phones.item(0).text().splitlines()[0], self.w.phones.item(1).text().splitlines()[0]
        )
        self.w.toggle()
        self.assertFalse(self.e.enabled)
        self.w.phones.setCurrentRow(1)
        self.assertEqual(self.w.selected_phone(), b)
        self.assertFalse(self.e.enabled)
        self.w.show_phones(0, [b, a], "")
        self.assertEqual(self.w.selected_phone(), b)
        self.w.show_phones(0, [a], "")
        self.assertIsNone(self.w.selected_phone())
        self.assertFalse(self.w.wifi_btn.isEnabled())
        self.w.toggle()
        self.assertFalse(self.e.enabled)
        self.w.phones.setCurrentRow(0)
        self.w.toggle("wifi")
        self.assertEqual(self.e.target, a.digest)
        self.assertTrue(self.e.enabled)
        self.w.show_phones(0, [b], "")
        self.assertEqual(self.e.target, a.digest)
        self.assertFalse(self.w.phones.isVisible())

    def test_keyboard_and_picker_no_unavailable_routes(self):
        wifi = wireless.Phone(device_hash("b"), "Work", False, True, "192.168.0.4")
        self.w.show_phones(0, [wifi], "")
        self.assertFalse(self.w.connect_btn.isEnabled())
        self.assertTrue(self.w.wifi_btn.isEnabled())
        self.w.toggle("usb")
        self.assertFalse(self.e.enabled)
        self.w.show_phones(0, [wireless.Phone(wifi.digest, "Work", False, True)], "No Wi-Fi")
        self.assertFalse(self.w.wifi_btn.isEnabled())
        self.w.toggle()
        self.assertFalse(self.e.enabled)
        with patch.object(self.e, "request_scan", return_value=True) as scan:
            self.w.reset_input()
            scan.assert_called_once()
            self.assertFalse(self.w.scan_btn.isEnabled())
            self.w.show_phones(0, [wifi], "")
            self.assertTrue(self.w.scan_btn.isEnabled())
        self.w.toggle()
        self.assertTrue(self.e.enabled)
        self.assertEqual(self.e.target, wifi.digest)
        self.assertEqual(self.e.transport, "wifi")

    def test_only_confirmed_device_can_expand_usb_list(self):
        from desk import DeskDialog, QDialog

        extra = wireless.Phone(device_hash("c"), "USB phone", True, False, "", False)
        self.w.show_phones(0, [extra], "")
        self.w.phones.setCurrentRow(0)
        self.w.toggle()
        self.assertFalse(self.e.enabled)
        self.assertTrue(self.w.wifi_btn.isHidden())
        with patch.object(DeskDialog, "exec") as ask:
            ask.return_value = QDialog.DialogCode.Rejected
            self.w.usb_action()
            self.assertFalse(self.e.enabled)
            ask.return_value = QDialog.DialogCode.Accepted
            self.w.usb_action()
            self.assertEqual(self.e.target, extra.digest)
            self.assertEqual(self.e.transport, "allow")

    def test_dialog_escapes_names_and_defaults_to_cancel(self):
        from desk import DeskDialog, QDialog, QLabel

        name = "<b>iPhone</b>"
        dlg = DeskDialog(self.w, "Wi-Fi 등록", ["Confirm"], device=name, accept="Wi-Fi 등록")
        dlg.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        dlg.show()
        self.a.processEvents()
        label = dlg.findChild(QLabel, "phoneName")
        self.assertEqual(label.textFormat(), Qt.TextFormat.PlainText)
        self.assertEqual(label.text(), name)
        self.assertFalse(dlg.approve.isDefault())
        QTest.keyClick(dlg, K.Key_Return)
        self.assertEqual(dlg.result(), QDialog.DialogCode.Rejected)
        self.assertFalse(dlg.isVisible())
        dlg.show()
        QTest.mouseClick(dlg.approve, LEFT)
        self.assertEqual(dlg.result(), QDialog.DialogCode.Accepted)
        dlg.deleteLater()

    def test_picker_shows_cached_name_and_only_current_ip(self):
        from unittest.mock import MagicMock

        self.w.settings = MagicMock()
        self.w.settings.value.return_value = "Saved name"
        tag = device_hash("demo")
        self.w.show_phones(0, [wireless.Phone(tag, "", False, True, "192.168.0.42")], "")
        self.assertIn("Saved name", self.w.phones.item(0).text())
        self.assertIn("192.168.0.42", self.w.phones.item(0).text())
        self.w.show_phones(0, [wireless.Phone(tag, "", False, True, "192.168.1.5")], "")
        self.assertNotIn("192.168.0.42", self.w.phones.item(0).text())
        self.w.settings.setValue.assert_not_called()
        self.w.cache_name(tag, "Updated")
        self.w.settings.setValue.assert_called_once_with("phones/" + tag, "Updated")

    def test_language_menu_switches_live_without_affecting_input_or_device(self):
        kb = self.pc_focus()
        self.ime("서", "울")
        state = (self.e.generation, self.e.target, self.w.pc_mode)
        menu = self.w.make_menu()
        group = next(a.menu() for a in menu.actions() if "Language" in a.text())
        self.assertEqual([a.data() for a in group.actions() if a.isChecked()], ["auto"])
        next(a for a in group.actions() if a.data() == "en").trigger()
        menu.deleteLater()
        self.assertEqual(self.w.ui.code, "en")
        self.w.settings.setValue.assert_called_with("language", "en")
        self.assertEqual(self.w.bell_btn.accessibleName(), "Notification Center")
        self.assertEqual(self.w.min_btn.toolTip(), "Minimize  ·  Stay connected")
        self.assertEqual(self.w.view.accessibleName(), "iPhone screen")
        self.assertEqual((kb.text(), kb.preedit), ("서", "울"))
        self.assertEqual((self.e.generation, self.e.target, self.w.pc_mode), state)
        self.assertEqual(self.events, [])
        self.w.toast("iPhone에 텍스트 복사 완료  ·  붙여넣기 키 전송")
        self.assertEqual(self.w.message.text(), "Text copied to iPhone  ·  Paste shortcut sent")
        menu = self.w.make_menu()
        group = next(a.menu() for a in menu.actions() if "Language" in a.text())
        self.assertEqual([a.text() for a in group.actions() if a.isChecked()], ["English"])
        self.assertLessEqual(menu.sizeHint().width(), 322)
        next(a for a in group.actions() if a.data() == "ko").trigger()
        self.assertEqual(self.w.ui.code, "ko")
        self.assertEqual(self.w.message.text(), "iPhone에 텍스트 복사 완료  ·  붙여넣기 키 전송")
        self.assertEqual((kb.text(), kb.preedit), ("서", "울"))
        self.assertFalse(self.events)
        menu.deleteLater()

    def test_draft_accessible_name_follows_language_without_interrupting_editing(self):
        QTest.keyClick(self.pc_focus(), K.Key_K, CTRL)
        field = self.w.field
        field.setText("서울숲 Seoul Forest")
        self.assertEqual(field.accessibleName(), "iPhone에 입력할 텍스트")
        for lang, name in (("en", "Text to enter on iPhone"), ("ko", "iPhone에 입력할 텍스트")):
            with self.subTest(lang=lang):
                self.w.set_language(lang)
                self.a.processEvents()
                self.assertEqual(field.accessibleName(), name)
                self.assertEqual(field.text(), "서울숲 Seoul Forest")
                self.assertTrue(field.hasFocus())
                self.assertEqual(self.events, [])

    def test_english_picker_preserves_names_selection_and_fits_small_window(self):
        phone = wireless.Phone(device_hash("first"), "보기 전용", True, True)
        self.w.show_phones(self.e.generation, [phone], "")
        self.w.show_hint("iPhone에서 잠금을 풀어 주세요.")
        self.w.resize(322, 442)
        self.w.set_language("en")
        self.a.processEvents()
        self.assertEqual(self.w.title.text(), "Choose an iPhone")
        self.assertEqual(self.w.description.text(), "Unlock your iPhone.")
        self.assertEqual(self.w.connect_btn.text(), "Use USB")
        self.assertTrue(self.w.wifi_btn.isHidden())
        self.assertEqual(self.w.retry_btn.text(), "Retry Wi-Fi")
        self.assertEqual(self.w.view_check.text(), "View only")
        self.assertEqual(self.w.check_btn.text(), "Check sharing")
        self.assertEqual(self.w.phones.item(0).text(), "보기 전용\nUSB")
        self.assertEqual(self.w.selected_phone(), phone)
        self.assertLessEqual(self.w.width(), 322)
        for item in (self.w.title, self.w.check_btn, self.w.view_check, self.w.retry_btn):
            self.assertTrue(item.isVisible())
            self.assertLessEqual(item.fontMetrics().horizontalAdvance(item.text()), item.width())
            self.assertLessEqual(item.mapTo(self.w, item.rect().bottomRight()).x(), self.w.width())
        with patch("language.windows_language", return_value="ko"):
            self.w.set_language("auto")
        self.assertEqual(self.w.view_check.text(), "보기 전용")
        self.assertEqual(self.w.selected_phone(), phone)
        self.assertFalse(self.e.enabled)

    def test_manual_language_survives_reopen(self):
        with patch("desk.QSettings") as saved, patch("language.windows_language", return_value="ko"):
            saved.return_value.value.side_effect = lambda key, *a, **kw: "en" if key == "language" else None
            saved.return_value.contains.return_value = False
            second = Window(Engine())
            self.assertEqual(second.ui.choice, "en")
            self.assertEqual(
                second.title.text(),
                "Set up your iPhone" if not second.intro.isHidden() else "Choose an iPhone",
            )
            self.assertFalse(second.engine.enabled)
            second.deleteLater()

    def test_compact_menus_and_picker_layout(self):
        for width, height in ((322, 442), (364, 652), (607, 445), (1100, 900)):
            self.w.resize(width, height)
            phones = [
                wireless.Phone(device_hash(str(i)), "Test " * 20, True, True, "192.168.0." + str(i))
                for i in range(1, 5)
            ]
            self.w.show_phones(0, phones, "")
            self.w.phones.setCurrentRow(0)
            self.a.processEvents()
            self.assertTrue(self.w.phones.isVisible())
            self.assertLessEqual(
                abs(self.w.phones.mapTo(self.w, self.w.phones.rect().center()).x() - width / 2), 2
            )
            self.assertLessEqual(
                self.w.check_btn.mapTo(self.w, self.w.check_btn.rect().bottomRight()).y(), height
            )
            self.assertEqual(self.w.phones.count(), 4)
        menu = self.w.make_menu()
        self.assertEqual(len(menu.actions()), 3)
        menu.deleteLater()
        self.live()
        menu = self.w.make_menu()
        labels = [a.text().split("\t")[0] for a in menu.actions() if not a.isSeparator()]
        self.assertEqual(
            labels, ["화면 회전", "입력 설정", "언어 / Language", "사용법과 단축키", "화면 공유 종료"]
        )
        self.assertLessEqual(menu.sizeHint().width(), 322)
        menu.deleteLater()

    def test_network_choice_and_cancel(self):
        with patch("wireless.registered", return_value=True):
            self.w.status("pause", "Ready")
            phone = wireless.Phone(device_hash("test"), "Example", True, True, "192.168.0.21")
            self.w.show_phones(self.e.generation, [phone], "")
            self.assertEqual(self.w.wifi_btn.text(), "Wi-Fi 연결")
            QTest.mouseClick(self.w.wifi_btn, LEFT)
            self.assertTrue(self.e.enabled)
            self.assertEqual(self.e.transport, "wifi")
            self.assertTrue(self.w.wifi_btn.isHidden())
            QTest.mouseClick(self.w.connect_btn, LEFT)
            self.assertFalse(self.e.enabled)
            self.w.status("pause", "Stopped")
            self.w.show_phones(self.e.generation, [phone], "")
            QTest.mouseClick(self.w.connect_btn, LEFT)
            self.assertEqual(self.e.transport, "usb")

    def test_wifi_needs_explicit_approval(self):
        from desk import DeskDialog, QDialog

        with patch("wireless.registered", return_value=False), patch.object(DeskDialog, "exec") as ask:
            self.w.status("pause", "Ready")
            self.w.show_phones(0, [wireless.Phone(device_hash("test"), "Example", True)], "")
            self.assertEqual(self.w.wifi_btn.text(), "Wi-Fi 등록")
            ask.return_value = QDialog.DialogCode.Rejected
            QTest.mouseClick(self.w.wifi_btn, LEFT)
            self.assertFalse(self.e.enabled)
            ask.return_value = QDialog.DialogCode.Accepted
            QTest.mouseClick(self.w.wifi_btn, LEFT)
            self.assertEqual(self.e.transport, "register")
            self.assertTrue(self.e.enabled)

    def test_click_and_drag(self):
        self.live()
        r = self.v.rect_on_screen
        self.assertAlmostEqual(r.width() / r.height(), 402 / 874)
        mid = r.center().toPoint()
        QTest.mouseClick(self.v, LEFT, pos=mid)
        self.assertEqual([e[0] for e in self.events], ["down", "up"])
        self.assertLess(abs(self.events[0][1][0] - 32768), 100)
        QTest.mousePress(self.v, LEFT, pos=mid)
        QTest.mouseMove(self.v, mid + QPoint(60, 80))
        QTest.mouseRelease(self.v, LEFT, pos=mid + QPoint(60, 80))
        self.assertEqual([e[0] for e in self.events[-3:]], ["down", "move", "up"])
        self.assertGreater(self.events[-1][1][0], self.events[-3][1][0])
        self.assertGreater(self.events[-1][1][1], self.events[-3][1][1])
        n = len(self.events)
        QTest.mouseClick(self.v, LEFT, pos=QPoint(1, 51))
        self.assertEqual(n, len(self.events))

    def test_controls(self):
        self.live()
        pos = self.v.rect_on_screen.center().toPoint()
        QTest.mouseClick(self.v, RIGHT, pos=pos)
        QTest.mouseClick(self.v, MIDDLE, pos=pos)
        QTest.mouseClick(self.w.home_btn, LEFT)
        QTest.mouseClick(self.w.switch_btn, LEFT)
        QTest.mouseClick(self.w.text_btn, LEFT)
        self.w.field.setText("한글 테스트")
        QTest.keyClick(self.w.field, K.Key_Return)
        self.assertEqual([e[0] for e in self.events], ["gesture", "home", "home", "switcher", "paste"])
        self.assertEqual(self.events[-1][1], "한글 테스트")
        self.w.paste_ok()
        self.assertTrue(self.w.composer.isHidden())
        QTest.keyClick(self.v, K.Key_Escape)
        self.assertEqual(self.events[-1], ("key", 41))
        self.w.toggle()
        self.assertFalse(self.e.enabled)
        self.assertIsNone(self.v.history)

    def pc_focus(self):
        self.live()
        self.w.activateWindow()
        self.a.processEvents()
        if not self.w.pc.hasFocus():
            # Tests use a non-mapped widget. Assign focus only inside Qt.
            import warnings

            with warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)
                self.a.setActiveWindow(self.w)
        self.v.setFocus()
        self.a.processEvents()
        self.assertEqual(self.a.focusWidget(), self.w.pc)
        return self.w.pc

    def ime(self, commit="", pre=""):
        ev = QInputMethodEvent(pre, [])
        ev.setCommitString(commit)
        self.a.sendEvent(self.w.pc, ev)

    def test_pc_mixed_composition(self):
        kb = self.pc_focus()
        self.ime(pre="ㅎ")
        self.assertFalse(kb.timer.isActive())
        self.ime(pre="하")
        self.ime(pre="한")
        self.ime("한", "ㄱ")
        self.ime(pre="글")
        self.assertEqual(self.events, [])
        self.ime("글")
        QTest.keyClicks(kb, " PC 123!")
        QTest.qWait(335)
        self.assertEqual(self.events, [("typing", "한글 PC 123!")])
        self.assertFalse(kb.text())
        self.e.typed.emit(True, "")
        self.assertFalse(kb.sent)
        self.assertTrue(self.w.composer.isHidden())

    def test_pc_switch_and_shortcuts(self):
        kb = self.pc_focus()
        QTest.keyClick(kb, K.Key_Hangul)
        self.assertTrue(self.w.composer.isHidden())
        QTest.keyClick(kb, K.Key_A, CTRL)
        QTest.keyClick(kb, K.Key_F5)
        QTest.keyClick(kb, K.Key_Up, CTRL)
        QTest.keyClick(kb, K.Key_Tab, SHIFT)
        self.assertEqual(self.events, [("key", 227, 4), ("reset",), ("switcher",), ("key", 225, 43)])
        self.w.set_pc_mode(False)
        self.assertIsNone(self.v.focusProxy())
        QTest.keyClick(self.v, K.Key_A)
        self.assertEqual(self.events[-1], ("key", 4))
        self.w.set_pc_mode(True)
        self.assertEqual(self.v.focusProxy(), kb)

    def test_pc_held_text_and_enter(self):
        kb = self.pc_focus()
        QTest.keyClicks(kb, "abc")
        QTest.keyClick(kb, K.Key_Backspace)
        QTest.keyClick(kb, K.Key_Return)
        QTest.keyClick(kb, K.Key_Return)
        self.assertEqual(self.events, [("typing", "ab")])
        self.e.typed.emit(True, "")
        QTest.keyClick(kb, K.Key_Return)
        self.assertEqual(self.events[-1], ("key", 40))
        QTest.keyClick(kb, K.Key_Backspace)
        self.assertEqual(self.events[-1], ("key", 42))
        QTest.keyClicks(kb, "drop")
        QTest.keyClick(kb, K.Key_Escape)
        QTest.qWait(310)
        self.assertEqual(len(self.events), 3)

    def test_pc_before_tap_and_clipboard(self):
        kb = self.pc_focus()
        self.ime("서울")
        QTest.mouseClick(self.v, LEFT, pos=self.v.rect_on_screen.center().toPoint())
        self.assertEqual([e[0] for e in self.events], ["typing", "down", "up"])
        self.e.typed.emit(True, "")
        mime = QMimeData()
        mime.setText("본문")
        with patch("desk.QGuiApplication") as gui:
            gui.clipboard.return_value.mimeData.return_value = mime
            QTest.keyClick(kb, K.Key_V, CTRL)
            self.w.transfer_result(True, "ok")
            QTest.keyClick(kb, K.Key_V, CTRL | SHIFT)
            self.assertEqual(self.events[-2:], [("clipboard", "본문"), ("copy", "본문")])
            self.assertEqual(gui.clipboard.call_count, 2)

    def test_draft_after_error_never_replays(self):
        kb = self.pc_focus()
        self.ime("예약")
        QTest.keyClick(kb, K.Key_Return)
        self.e.typed.emit(False, "실패")
        self.assertTrue(self.w.composer.isVisible())
        self.assertEqual(self.w.field.text(), "예약")
        QTest.qWait(305)
        self.assertEqual(self.events, [("typing", "예약")])

    def test_busy_phone_keeps_typing_local_until_ready(self):
        kb = self.pc_focus()
        self.ime("서울")
        kb.auto_send()
        self.assertEqual(self.events, [("typing", "서울")])
        self.ime(" 하")
        QTest.qWait(290)
        self.ime("늘")
        self.assertEqual(kb.text(), " 하늘")
        self.assertEqual(len(self.events), 1)
        self.e.typed.emit(True, "")
        QTest.qWait(345)
        self.assertEqual(self.events, [("typing", "서울"), ("typing", " 하늘")])

    def test_paused_input_does_not_cross_focus(self):
        kb = self.pc_focus()
        self.ime("이전")
        self.w.composer.show()
        self.w.field.setFocus()
        self.a.processEvents()
        self.assertTrue(kb.paused)
        self.w.hide_editor()
        QTest.qWait(310)
        self.assertEqual(self.events, [])
        QTest.keyClick(kb, K.Key_Escape)
        self.assertFalse(kb.text())
        self.assertFalse(kb.paused)

    def test_pc_preedit_commit_once(self):
        kb = self.pc_focus()
        self.ime(pre="안")
        with patch("desk.QGuiApplication") as app:
            app.inputMethod.return_value.commit.side_effect = lambda: self.ime("안")
            kb.auto_send()
        QTest.qWait(310)
        self.assertEqual(self.events, [("typing", "안")])
        self.assertEqual(kb.preedit, "")

    def test_hangul_pause_finishes_the_last_syllable_once(self):
        kb = self.pc_focus()
        self.ime("서", "울")
        self.assertEqual(kb.timer.interval(), 420)
        with patch("desk.QGuiApplication"), patch.object(kb, "request_hangul_commit") as ask:
            ask.side_effect = lambda syllable: self.ime(syllable)
            self.assertTrue(kb.timer.isActive())
            kb.timer.timeout.emit()
        ask.assert_called_once_with("울")
        self.assertEqual(self.events, [("typing", "서울")])
        self.assertTrue(self.w.brand.isVisible())
        self.assertTrue(self.w.message.isHidden())
        self.assertFalse(kb.timer.isActive())

    def test_delayed_ime_waits_for_confirmed_text_without_covering_the_phone(self):
        kb = self.pc_focus()
        self.ime("서", "울")
        with patch("desk.QGuiApplication"), patch.object(kb, "request_hangul_commit"):
            kb.auto_send()
        self.assertFalse(kb.timer.isActive())
        self.assertTrue(kb.waiting_commit)
        self.assertTrue(self.w.message.isHidden())
        self.assertEqual(self.events, [])
        self.ime("울")
        self.a.processEvents()
        self.assertFalse(kb.waiting_commit)
        self.assertEqual(self.events, [("typing", "서울")])
        self.e.typed.emit(True, "")
        kb.auto_send()
        self.assertEqual(len(self.events), 1)

    def test_ime_does_not_commit_isolated_initials_or_send_after_cancel(self):
        kb = self.pc_focus()
        for unfinished in ("ㅎ", "ᄒ", "ㅏ", "ㄱ"):
            self.ime(pre=unfinished)
            self.assertFalse(kb.timer.isActive())
        self.ime(pre="한")
        with patch("desk.QGuiApplication"), patch.object(kb, "request_hangul_commit"):
            kb.auto_send()
            QTest.keyClick(kb, K.Key_Escape)
        self.assertFalse(kb.waiting_commit)
        self.assertEqual(kb.preedit, "")
        self.assertFalse(kb.timer.isActive())
        self.assertEqual(self.events, [])

    def test_pc_cancel_after_disconnect(self):
        kb = self.pc_focus()
        self.ime("취소")
        self.w.deactivate()
        QTest.qWait(310)
        self.assertFalse(kb.text())
        self.assertFalse(kb.timer.isActive())
        self.assertEqual(self.events, [])

    def test_capture_loss_finishes_gesture(self):
        self.live()
        p = self.v.rect_on_screen.center().toPoint()
        QTest.mousePress(self.v, LEFT, pos=p)
        self.a.sendEvent(self.v, QEvent(QEvent.Type.UngrabMouse))
        QTest.mouseRelease(self.v, LEFT, pos=p)
        self.assertFalse(self.v.pressed)
        self.assertEqual([e[0] for e in self.events], ["down", "up"])

    def test_wheel(self):
        self.live()
        pos = self.v.rect_on_screen.center()
        for mod in [CTRL, SHIFT, Qt.KeyboardModifier.NoModifier]:
            wheel = QWheelEvent(
                pos,
                pos,
                QPoint(),
                QPoint(0, -120),
                Qt.MouseButton.NoButton,
                mod,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            self.a.sendEvent(self.v, wheel)
        self.assertEqual([len(e[1]) for e in self.events], [2, 1, 1])
        path = self.events[-1][1][0]
        self.assertGreater(path[1], path[3])

    def test_manual_home_switcher_cancel(self):
        self.live()
        rect = self.v.rect_on_screen
        p = QPoint(round(rect.center().x()), int(rect.bottom()) - 12)
        mid = p - QPoint(3, 220)
        QTest.mousePress(self.v, LEFT, pos=p)
        QTest.mouseMove(self.v, mid)
        self.assertEqual(self.v.edge_mode, "home")
        QTest.mouseRelease(self.v, LEFT, pos=mid)
        self.assertEqual(self.events, [("home",)])
        self.events.clear()
        QTest.mousePress(self.v, LEFT, pos=p)
        QTest.mouseMove(self.v, mid)
        QTest.qWait(225)
        self.assertEqual(self.v.edge_mode, "switcher")
        self.v.grab()
        QTest.mouseRelease(self.v, LEFT, pos=mid)
        self.assertEqual(self.events, [("switcher",)])
        self.events.clear()
        QTest.mousePress(self.v, LEFT, pos=p)
        QTest.mouseMove(self.v, mid)
        QTest.mouseMove(self.v, p)
        QTest.mouseRelease(self.v, LEFT, pos=p)
        self.assertEqual(self.events, [])
        QTest.mouseClick(self.v, LEFT, pos=p)
        self.assertEqual([e[0] for e in self.events], ["down", "up"])
        self.events.clear()
        QTest.mousePress(self.v, LEFT, pos=p)
        QTest.mouseMove(self.v, p + QPoint(88, -1))
        QTest.mouseRelease(self.v, LEFT, pos=p + QPoint(96, -1))
        self.assertEqual([e[0] for e in self.events], ["down", "move", "up"])

    def test_paste_menu_and_ctrl_v(self):
        self.live()
        mime = QMimeData()
        mime.setText("테스트")
        with patch("desk.QGuiApplication") as gui:
            gui.clipboard.return_value.mimeData.return_value = mime
            QTest.keyClick(self.v, K.Key_V, CTRL)
            self.assertEqual(self.events, [("clipboard", "테스트")])
            QTest.keyClick(self.v, K.Key_V, CTRL)
            self.assertEqual(len(self.events), 1)
            self.w.transfer_result(True, "ok")
            menu = self.w.make_menu()
            inputs = next(a.menu() for a in menu.actions() if a.menu())
            action = next(a for a in inputs.actions() if a.text().startswith("PC에서 붙여넣기"))
            action.trigger()
            menu.deleteLater()
            self.assertEqual(self.events[-1], ("clipboard", "테스트"))
            self.w.transfer_result(True, "ok")
            self.w.copy_only()
            self.assertEqual(self.events[-1], ("copy", "테스트"))

    def test_custom_caption_and_navigation(self):
        self.live()
        self.assertTrue(self.w.windowFlags() & Qt.WindowType.FramelessWindowHint)
        self.assertTrue(
            {16, 24, 32, 48, 64, 128, 256} <= {size.width() for size in icon("logo").availableSizes()}
        )
        for width in (322, 363, 364, 446, 500, 516, 517, 743, 920, 1920):
            self.w.resize(width, 620)
            self.a.processEvents()
            self.assertLessEqual(self.w.close_btn.geometry().right(), self.w.width())
            self.assertGreaterEqual(
                self.w.brand.width(), self.w.brand.fontMetrics().horizontalAdvance("iPhone Desk")
            )
            buttons = (
                self.w.bell_btn,
                self.w.full_btn,
                self.w.home_btn,
                self.w.switch_btn,
                self.w.text_btn,
            )
            centers = [b.mapTo(self.w.bottom, b.rect().center()) for b in buttons]
            xs = [p.x() for p in centers]
            gaps = [right - left for left, right in pairwise(xs)]
            self.assertGreaterEqual(min(gaps), 48)
            self.assertLessEqual(max(gaps) - min(gaps), 1)
            self.assertLessEqual(max(gaps), 100)
            self.assertEqual(len({p.y() for p in centers}), 1)
            self.assertLessEqual(abs(xs[2] - self.w.bottom.rect().center().x()), 1)
        menu = self.w.make_menu()
        next(a for a in menu.actions() if a.text().startswith("화면 회전")).trigger()
        self.assertEqual(self.w.offset, 90)
        self.assertFalse(self.events)
        menu.deleteLater()

    def test_native_window_resizes_and_can_snap(self):
        if self.a.platformName() != "windows":
            self.skipTest("Requires a Win32 window")
        import ctypes

        hwnd = ctypes.c_void_p(int(self.w.winId()))
        style = ctypes.windll.user32.GetWindowLongW(hwnd, -16)
        self.assertTrue(style & 0x40000)  # WS_THICKFRAME starts the native size loop.
        self.assertTrue(style & 0x30000)  # A min/max box also makes the popup eligible for FancyZones.

    def test_bell_control(self):
        kb = self.pc_focus()
        self.assertEqual(self.w.bell_btn.accessibleName(), "알림 센터")
        QTest.mouseClick(self.w.bell_btn, LEFT)
        self.assertEqual(self.events, [("notifications",)])
        self.v.pressed = True
        QTest.mouseClick(self.w.bell_btn, LEFT)
        self.v.pressed = False
        self.assertEqual(self.events, [("notifications",)])
        menu = self.w.make_menu()
        self.assertFalse(any(a.text().startswith("알림 센터") for a in menu.actions()))
        menu.deleteLater()
        QTest.keyClick(kb, K.Key_Down, CTRL)
        self.assertEqual(self.events, [("notifications",)] * 2)

    def video_geometry(self):
        self.a.processEvents()
        self.v.grab()  # Force paintEvent to refresh the video and hit-test rectangles.
        rect = self.v.rect_on_screen
        self.assertFalse(rect.isEmpty())
        taps = tuple(
            self.v.local(pos)
            for pos in (rect.topLeft() + QPoint(9, 12), rect.center(), rect.bottomRight() - QPoint(17, 38))
        )
        return self.v.geometry(), rect, self.v.turn, taps

    def assert_overlay(self):
        bar = self.w.input_bar.geometry()
        area = self.v.geometry()
        self.assertTrue(area.contains(bar))
        self.assertGreater(bar.height(), 0)
        self.assertLessEqual(bar.width(), 516)
        self.assertLessEqual(abs(area.center().x() - bar.center().x()), 1)
        self.assertTrue(12 <= area.bottom() - bar.bottom() <= 28)
        self.assertIs(self.w.childAt(QPoint(bar.center().x(), area.bottom() - 5)), self.v)
        self.assertFalse(bar.intersects(self.w.bottom.geometry()))

    def test_ime_overlay_preserves_video_touch_coordinates_title_and_controls(self):
        kb = self.pc_focus()
        for width, height in ((322, 442), (364, 720), (446, 969), (920, 620)):
            with self.subTest(width=width):
                self.w.resize(width, height)
                before = self.video_geometry()
                self.assertEqual(self.w.input_bar.height(), 0)
                header = self.w.head.grab().toImage()
                buttons = self.w.bottom.geometry()
                self.ime(pre="한")
                self.assertEqual(self.video_geometry(), before)
                self.assert_overlay()
                self.assertEqual(self.w.head.grab().toImage(), header)
                self.assertTrue(self.w.brand.isVisible() and self.w.dot.isVisible())
                self.assertEqual(self.w.bottom.geometry(), buttons)
                self.assertGreater(kb.width(), 200)
                self.assertTrue(kb.hasFocus())
                self.ime("한")
                self.assertTrue(kb.flush())
                self.assertEqual(self.events.pop(), ("typing", "한"))
                # No empty field over the phone while a paste is in flight.
                self.assertEqual(self.w.input_bar.height(), 0)
                self.assertEqual(self.video_geometry(), before)
                kb.result(True, "")
                self.assertEqual(self.video_geometry(), before)
                self.assertTrue(kb.hasFocus())
        self.assertEqual(self.events, [])

    def test_preview_and_manual_editor_use_the_same_overlay_without_reflow(self):
        kb = self.pc_focus()
        before = self.video_geometry()
        QTest.keyClicks(kb, "Seoul")
        self.assertEqual(self.video_geometry(), before)
        self.assert_overlay()
        overlay = self.w.input_bar.geometry()
        self.assertTrue(kb.flush())
        self.e.typed.emit(True, "")
        self.assertEqual(self.w.input_bar.height(), 0)
        self.ime(pre="ㅅ")
        self.assertEqual(self.w.input_bar.geometry(), overlay)
        self.assertEqual(self.video_geometry(), before)
        QTest.keyClick(kb, K.Key_Escape)
        self.assertEqual(self.w.input_bar.height(), 0)
        QTest.keyClicks(kb, "hi")
        QTest.keyClick(kb, K.Key_K, CTRL)
        self.assertEqual(self.video_geometry(), before)
        self.assertEqual(self.w.input_bar.geometry(), overlay)
        self.assertTrue(kb.isHidden() and self.w.field.hasFocus())
        self.assertIs(self.v.focusProxy(), self.w.field)
        self.assertEqual(self.events, [("typing", "Seoul"), ("typing", "hi")])
        self.e.typed.emit(True, "")
        QTest.keyClicks(self.w.field, "draft")
        QTest.keyClick(self.w.field, K.Key_Escape)
        self.assertEqual(self.video_geometry(), before)
        self.assertTrue(kb.hasFocus())
        self.assertEqual(self.w.input_bar.height(), 0)
        self.assertIs(self.v.focusProxy(), kb)
        self.assertEqual(self.w.field.text(), "draft")
        self.assertEqual(len(self.events), 2)

    def test_overlay_clicks_do_not_reach_the_phone_and_clear_area_is_restored(self):
        kb = self.pc_focus()
        before = self.video_geometry()
        QTest.keyClicks(kb, "hello")
        self.a.processEvents()
        pos = self.w.input_bar.geometry().center()
        self.assertIs(self.w.childAt(pos), kb)
        QTest.mouseClick(self.w.childAt(pos), LEFT)
        self.assertFalse(self.events)
        QTest.keyClick(kb, K.Key_Escape)
        self.assertEqual(self.video_geometry(), before)
        self.assertIs(self.w.childAt(pos), self.v)
        QTest.mouseClick(self.w.text_btn, LEFT)
        self.a.processEvents()
        self.assertIs(self.w.childAt(pos), self.w.field)
        QTest.mouseClick(self.w.childAt(pos), LEFT)
        self.assertFalse(self.events)
        QTest.keyClick(self.w.field, K.Key_Escape)
        self.assertEqual(self.video_geometry(), before)
        self.assertIs(self.w.childAt(pos), self.v)
        local = self.v.mapFrom(self.w, pos)
        QTest.mouseClick(self.v, LEFT, pos=local)
        self.assertEqual(self.events, [("down", self.v.local(local)), ("up", self.v.local(local))])

    def test_overlay_during_drag_does_not_shift_the_contact_or_cancel_the_gesture(self):
        kb = self.pc_focus()
        before = self.video_geometry()
        pos = self.v.rect_on_screen.center().toPoint()
        QTest.mousePress(self.v, LEFT, pos=pos)
        self.ime(pre="ㅎ")
        self.assertTrue(self.v.pressed)
        self.assertEqual(self.video_geometry(), before)
        self.assert_overlay()
        QTest.keyClick(kb, K.Key_Escape)
        self.assertEqual(self.w.input_bar.height(), 0)
        self.assertEqual(self.video_geometry(), before)
        QTest.mouseRelease(self.v, LEFT, pos=pos)
        self.assertEqual(self.events, [("down", self.v.local(pos)), ("up", self.v.local(pos))])

    def test_overlay_follows_real_resizes_and_does_not_change_rotation(self):
        kb = self.pc_focus()
        for angle, width, height in ((90, 950, 490), (270, 424, 725), (180, 322, 442), (0, 800, 670)):
            with self.subTest(angle=angle):
                self.ime(pre="ㄱ")
                self.w.offset = angle
                self.w.resize(width, height)
                self.v.update()
                current = self.video_geometry()
                self.assertEqual(self.v.turn, angle)
                self.assert_overlay()
                QTest.keyClick(kb, K.Key_Escape)
                self.assertEqual(self.w.input_bar.height(), 0)
                self.assertEqual(self.video_geometry(), current)
                self.w.compose()
                self.assertEqual(self.video_geometry(), current)
                self.assert_overlay()
                self.w.hide_editor()
                self.assertEqual(self.video_geometry(), current)
        self.assertFalse(self.events)

    def test_end_sharing_has_no_shortcut_and_still_works_in_both_languages(self):
        self.assertNotIn("Ctrl+Shift+Space", {s.key().toString() for s in self.w.shortcuts})
        self.w.show_phones(0, [wireless.Phone(device_hash("test"), "Example", True)], "")
        QTest.keyClick(self.w, K.Key_Space, CTRL | SHIFT)
        self.assertFalse(self.e.enabled)
        kb = self.pc_focus()
        gen = self.e.generation
        for code, label in (("ko", "화면 공유 종료"), ("en", "Stop sharing")):
            self.w.set_language(code)
            menu = self.w.make_menu()
            stop = next(a for a in menu.actions() if a.text() == label)
            self.assertTrue(stop.shortcut().isEmpty())
            menu.deleteLater()
            QTest.keyClick(kb, K.Key_Space, CTRL | SHIFT)
            self.assertTrue(self.e.enabled and self.e.running)
            self.assertEqual(self.e.generation, gen)

    def test_disconnecting_clears_overlay_and_pending_composition(self):
        kb = self.pc_focus()
        self.ime("서", "울")
        self.a.processEvents()
        self.assert_overlay()
        self.w.toggle()
        self.a.processEvents()
        self.assertEqual(self.w.input_bar.height(), 0)
        self.assertTrue(kb.isHidden() and self.w.composer.isHidden())
        self.assertFalse(kb.sent)
        self.assertFalse(kb.text() or kb.preedit)
        self.assertFalse(self.events)

    def test_explicit_menu_stop_disconnects(self):
        self.live()
        menu = self.w.make_menu()
        stop = next(a for a in menu.actions() if a.text().startswith("화면 공유 종료"))
        stop.trigger()
        menu.deleteLater()
        self.assertFalse(self.e.enabled)
        self.assertIsNone(self.v.history)

    def test_minimize_button_keeps_session_and_restores_latest_frame(self):
        self.live()
        first = self.w.started
        gen = self.e.generation
        QTest.mouseClick(self.w.min_btn, LEFT)
        self.a.processEvents()
        self.assertTrue(self.e.enabled and self.e.running and self.e.minimized)
        self.assertFalse(self.w.tick.isActive())
        # A still phone may have no new frame to replace the last picture.
        prior = self.v.history
        self.assertIsNotNone(prior)
        self.e.frames.append(fixture())
        latest = fixture()
        self.e.frames.append(latest)
        self.w.refresh()
        self.assertIs(self.v.history, prior)
        self.w.showNormal()
        self.a.processEvents()
        self.assertFalse(self.e.minimized)
        self.assertEqual(self.e.generation, gen)
        self.assertEqual(self.w.started, first)
        self.assertTrue(self.w.tick.isActive())
        self.assertIs(self.v.history[1], latest[0])

    def test_maximize_and_fullscreen(self):
        self.live()
        QTest.mouseClick(self.w.max_btn, LEFT)
        self.a.processEvents()
        self.assertTrue(self.w.isMaximized())
        QTest.mouseClick(self.w.full_btn, LEFT)
        self.a.processEvents()
        self.assertTrue(self.w.isFullScreen())
        # WA_DontShowOnScreen has no native placement. Check Qt's requested
        # restore state before the platform processes its hidden-window events.
        QTest.mouseClick(self.w.full_btn, LEFT)
        self.assertTrue(self.w.isMaximized())
        QTest.mouseDClick(self.w.head, LEFT)
        self.a.processEvents()
        self.assertFalse(self.w.isMaximized())
        self.assertTrue(self.e.enabled)

    def test_minimized_while_connecting_and_windows_lock(self):
        self.e.enabled = True
        self.w.status("loading", "Wi-Fi")
        self.w.showMinimized()
        self.a.processEvents()
        self.e.running = True
        self.w.status("live", "Wi-Fi")
        self.assertTrue(self.e.enabled and self.e.minimized)
        self.assertFalse(self.w.tick.isActive())
        self.w.deactivate()  # Windows lock, logoff or sleep still stops the session.
        self.assertFalse(self.e.enabled or self.e.running)
        self.assertIsNone(self.v.history)
        self.w.showNormal()
        self.a.processEvents()
        self.assertFalse(self.e.enabled or self.e.running)

    def test_minimized_blocks_shortcuts_and_holds_drafts(self):
        kb = self.pc_focus()
        self.ime("서울")
        self.w.showMinimized()
        self.a.processEvents()
        with patch("desk.QGuiApplication") as gui:
            self.w.home()
            self.w.paste()
            self.w.switcher()
            self.w.notifications()
            self.w.reset_input()
            kb.auto_send()
            gui.clipboard.assert_not_called()
        self.assertTrue(kb.paused)
        self.assertFalse(kb.timer.isActive())
        self.w.showNormal()
        self.a.processEvents()
        kb.auto_send()
        self.assertEqual(kb.text(), "서울")
        self.assertEqual(self.events, [])
        self.assertTrue(self.e.enabled)


if __name__ == "__main__":
    unittest.main(verbosity=2)
