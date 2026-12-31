"""USB and CoreDevice checks for identity, input, locking and stream ownership."""

import asyncio
import unittest
from functools import partial
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from PySide6.QtCore import QMimeData
from PySide6.QtGui import QColor, QImage

from iphonedesk.device import link
from iphonedesk.device.clipboard import pc_content
from iphonedesk.device.link import CoverState, Mirror, NotReady, device_hash, find_phone, tunnel
from iphonedesk.diagnostics import Code
from iphonedesk.engine import Engine
from tests.fixtures import app_screen, service_context, stop_task


def session(identifier):
    return {"connection": {"options": {"avcMediaStreamOptionClientSessionID": {"uuid": str(identifier)}}}}


class BoundaryTests(unittest.IsolatedAsyncioTestCase):
    def test_reject_unknown_ios_or_older_version(self):
        for value in ("27", "27.0", "27.1.2", "28.10"):
            self.assertEqual(link.supported_version(value), value)
        with self.assertRaises(NotReady) as error:
            link.supported_version("26.9")
        self.assertIs(error.exception.code, Code.UNSUPPORTED)
        malformed = ("", None, "beta", 27, True, "27.", "27.0.", "27..1", "27.0.0.1", "２７.０")
        decorated = ("+27.0", " 27", "27.0\n", "27.1 beta", "27.0<em>test</em>", "27." + "1" * 4096)
        for value in (*malformed, *decorated):
            with self.subTest(value=str(value)[:40]), self.assertRaises(NotReady) as error:
                link.supported_version(value)
            self.assertIs(error.exception.code, Code.VERSION)

    @patch("iphonedesk.device.link.PIN_REQUIRED", False)
    async def test_usb_phone_only(self):
        usb = SimpleNamespace(serial="right", connection_type="USB")
        other = SimpleNamespace(serial="wrong", connection_type="USB")
        net = SimpleNamespace(serial="right", connection_type="Network")
        with (
            patch("iphonedesk.device.link.TARGET") as target,
            patch("iphonedesk.device.link.list_devices", new_callable=AsyncMock) as discover,
        ):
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
        from iphonedesk.device.link import check_phone

        for paired, product, developer, accepted in [
            (False, "iPhone", True, False),
            (True, "iPad14,1", True, False),
            (True, "iPhone17,1", False, False),
            (True, "iPhone17,1", True, True),
        ]:
            with patch("iphonedesk.device.link.create_using_usbmux", new_callable=AsyncMock) as connect:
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
            patch("iphonedesk.device.link.PIN_REQUIRED", True),
            patch("iphonedesk.device.link.TARGET") as target,
            patch(
                "iphonedesk.device.link.list_devices",
                return_value=[SimpleNamespace(serial="right", connection_type="USB")],
            ),
        ):
            target.exists.return_value = False
            with self.assertRaises(NotReady):
                await find_phone(device_hash("right"))

    async def test_usb_provider(self):
        with (
            patch("iphonedesk.device.link.create_using_usbmux") as client,
            patch("iphonedesk.device.link.CoreDeviceTunnelProxy.create") as create,
        ):
            handle = tunnel("selected")
            provider = await handle.provider_factory()
            client.assert_awaited_once_with(serial="selected", connection_type="USB", autopair=False)
            create.assert_awaited_once_with(client.return_value)
            self.assertIs(provider.service, create.return_value)
            self.assertFalse(handle.remotepairing_fallback)

    async def test_no_automatic_retry(self):
        with patch(
            "iphonedesk.connection.find_phone", new_callable=AsyncMock, side_effect=NotReady("offline")
        ) as check:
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
        m.cover.slept = False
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

    async def test_late_hid_health_reply_cannot_reattach_after_session_revocation(self):
        m = object.__new__(Mirror)
        m.last_input = asyncio.get_running_loop().time() - 15
        m.need_refresh = False
        m.cover = app_screen()
        m.cover.slept = False
        active = True
        m.session_valid = lambda: active

        async def missing():
            nonlocal active
            active = False
            return {"connectedServices": []}

        m.s = SimpleNamespace(
            _rsd=None,
            _uhs=SimpleNamespace(list_connected_services=missing),
            _touch_service_id=1,
            _kb_service_id=None,
        )
        m.reset_input = AsyncMock()
        with self.assertRaises(NotReady):
            await m.prepare_input()
        m.reset_input.assert_not_awaited()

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

    def test_unlock_refreshes_input_but_notification_center_dismissal_does_not(self):
        for slept, from_app in ((False, True), (True, True), (False, False)):
            with self.subTest(slept=slept, from_app=from_app):
                cover = CoverState()
                cover.update({"lockScreenVisible": True})
                cover.slept, cover.from_app = slept, from_app
                cover.on_unlock = Mock()
                cover.update({"lockScreenVisible": False})
                cover.update({"lockScreenVisible": False})
                self.assertEqual(cover.slept, slept or not from_app)
                self.assertEqual(cover.on_unlock.call_count, int(slept or not from_app))

    async def test_pump_retries_unknown_cover_after_wake(self):
        for first in (True, TimeoutError()):
            with self.subTest(first=first):
                engine = Engine()
                engine.enabled = True
                engine.media = Mock()
                engine.loop = asyncio.get_running_loop()
                m = object.__new__(Mirror)
                m.cover = app_screen()
                m.cover.display({"backlightState": "off"})
                m.cover.display({"backlightState": "activeOn"})
                m.cover.on_unlock = partial(setattr, engine, "enabled", False)
                password = AsyncMock(side_effect=[first, False])
                m.s = SimpleNamespace(_rsd=SimpleNamespace(get_value=password), reports=Mock())
                ctx, info = service_context()

                async def snapshot():
                    yield {"lockScreenVisible": False}

                info.standby_state_updates = snapshot
                m.q = SimpleNamespace(get=AsyncMock(side_effect=TimeoutError))
                with (
                    patch.object(link, "DeviceInfoService", return_value=ctx),
                    patch("iphonedesk.engine.time") as clock,
                    patch("iphonedesk.video.Playback") as playback,
                ):
                    clock.monotonic.side_effect = [0, 0, 0, 0.5, 1, 1]
                    playback.return_value.poll.return_value = 1
                    await engine.pump(m, engine.generation, "27")
                m.q.get.assert_awaited_once()
                self.assertEqual(password.await_count, 2)
                self.assertIs(m.cover.visible, False)

    async def test_wake_does_not_reuse_the_previous_foreground_app(self):
        m = object.__new__(Mirror)
        m.cover = app_screen()
        m.s = SimpleNamespace(_rsd=SimpleNamespace(get_value=AsyncMock(return_value=True)))
        ctx, info = service_context()

        async def snapshot():
            yield {"lockScreenVisible": False, "standByVisible": False}

        info.standby_state_updates = snapshot
        self.enterContext(patch.object(link, "DeviceInfoService", return_value=ctx))
        m.cover.display({"backlightState": "off"})
        m.cover.display({"backlightState": "activeOn"})
        self.assertTrue(m.cover.refresh_pending)
        self.assertIsNone(m.cover.visible)
        for action in ("down", "key", "typing", "cover_scroll", "cover_touch"):
            with self.assertRaises(NotReady):
                await m.cover.check(m.s._rsd, action)
        await m.refresh_cover()
        self.assertIsNone(m.cover.visible)
        with self.assertRaises(NotReady):
            m.cover.allow_text()
        m.s._rsd.get_value.return_value = False
        await m.refresh_cover()
        self.assertIs(m.cover.visible, False)
        m.cover.allow_text()

    async def test_live_lock_event_wins_over_a_late_wake_snapshot(self):
        m = object.__new__(Mirror)
        m.cover = app_screen()
        m.s = SimpleNamespace(_rsd=SimpleNamespace(get_value=AsyncMock(return_value=False)))
        ctx, info = service_context()

        async def snapshot():
            m.cover.update({"lockScreenVisible": True})
            yield {"lockScreenVisible": False}

        info.standby_state_updates = snapshot
        m.cover.display({"backlightState": "off"})
        m.cover.display({"backlightState": "activeOn"})
        with patch.object(link, "DeviceInfoService", return_value=ctx):
            await m.refresh_cover()
        self.assertIs(m.cover.visible, True)
        self.assertFalse(m.cover.refresh_pending)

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

    async def test_locked_manual_controls_do_not_grant_generic_input(self):
        screen = app_screen()
        screen.update({"lockScreenVisible": True})
        rsd = SimpleNamespace(get_value=AsyncMock(return_value=True))
        for action in ("cover_touch", "cover_home", "volume_up", "volume_down", "lock"):
            with self.assertRaises(NotReady):
                await screen.check(rsd, action)
        screen.display({"backlightState": "activeOn"})
        for action in ("cover_touch", "cover_home", "volume_up", "volume_down", "lock"):
            await screen.check(rsd, action)
        blocked = (
            "down",
            "gesture",
            "key",
            "typing",
            "copy",
            "paste",
            "clipboard",
            "home",
            "switcher",
            "notifications",
            "control_center",
            "siri",
            "command",
        )
        for action in blocked:
            with self.assertRaises(NotReady):
                await screen.check(rsd, action)

    async def test_manual_lock_screen_actions_require_current_verified_state(self):
        screen = CoverState()
        screen.update({"lockScreenVisible": True})
        rsd = SimpleNamespace(get_value=AsyncMock(return_value=True))
        actions = ("cover_home", "volume_up", "volume_down", "lock")
        for state in (None, "off", "inactiveOn", "alwaysOn"):
            screen.display({"backlightState": state})
            for action in actions:
                with self.assertRaises(NotReady):
                    await screen.check(rsd, action)
        screen.display({"backlightState": "activeOn"})
        screen.update({"lockScreenVisible": True, "standByVisible": True})
        for action in actions:
            with self.assertRaises(NotReady):
                await screen.check(rsd, action)
        rsd.get_value.assert_not_awaited()
        screen.update({"lockScreenVisible": True, "standByVisible": False})
        for action in actions:
            for status in (None, "false", 0, TimeoutError()):
                rsd.get_value = AsyncMock(side_effect=[status])
                with self.assertRaisesRegex(NotReady, "잠금 상태"):
                    await screen.check(rsd, action)

    async def test_generic_touch_still_requires_authentication(self):
        screen = app_screen()
        rsd = SimpleNamespace(get_value=AsyncMock(side_effect=[True, False, True]))
        screen.update({"lockScreenVisible": True})
        screen.display({"backlightState": "off"})
        for action in ("key", "down"):
            with self.assertRaises(NotReady):
                await screen.check(rsd, action)
        rsd.get_value.assert_not_awaited()
        screen.display({"backlightState": "activeOn"})
        with self.assertRaises(NotReady):
            await screen.check(rsd, "down")
        await screen.check(rsd, "down")
        self.assertTrue(screen.visible)
        with self.assertRaises(NotReady):
            await screen.check(rsd, "down")
        self.assertEqual(rsd.get_value.await_count, 3)
        screen.update({"lockScreenVisible": False})
        await screen.check(rsd, "down")

    async def test_initial_cover_requires_verification_for_every_touch_and_dismissal(self):
        screen = CoverState()
        screen.display({"backlightState": "activeOn"})
        screen.update({"lockScreenVisible": True, "standByVisible": False})
        rsd = SimpleNamespace(get_value=AsyncMock(return_value=False))
        for action in ("notifications", "home", "switcher", "down", "scroll", "gesture"):
            await screen.check(rsd, action)
            rsd.get_value.assert_awaited_once_with(key="PasswordProtected")
            rsd.get_value.reset_mock()
            self.assertTrue(screen.visible)
            self.assertFalse(screen.from_app)
        for action in ("key", "typing", "copy", "clipboard", "paste", "siri", "command"):
            with self.assertRaises(NotReady):
                await screen.check(rsd, action)
        rsd.get_value.assert_not_awaited()

    async def test_cover_input_requires_a_fresh_unlocked_result_and_an_active_screen(self):
        screen = CoverState()
        screen.update({"lockScreenVisible": True})
        rsd = SimpleNamespace(get_value=AsyncMock(return_value=False))
        for state in (None, "off", "inactive", "inactiveOn", "alwaysOn"):
            screen.display({"backlightState": state})
            for action in ("home", "down", "scroll", "gesture"):
                with self.assertRaises(NotReady):
                    await screen.check(rsd, action)
        screen.display({"backlightState": "activeOn"})
        screen.update({"lockScreenVisible": True, "standByVisible": True})
        for action in ("notifications", "down"):
            with self.assertRaises(NotReady):
                await screen.check(rsd, action)
        rsd.get_value.assert_not_awaited()
        screen.update({"lockScreenVisible": True, "standByVisible": False})
        for action in ("home", "down", "scroll", "gesture"):
            for protected in (None, True, 0, "false", TimeoutError(), OSError()):
                rsd.get_value = AsyncMock(side_effect=[False, protected])
                await screen.check(rsd, action)
                with self.assertRaises(NotReady):
                    await screen.check(rsd, action)

    async def test_sleep_during_unlock_check_cancels_cover_input_even_after_waking(self):
        screen = CoverState()
        screen.update({"lockScreenVisible": True})
        screen.display({"backlightState": "activeOn"})

        async def wake_again(**kwargs):
            screen.display({"backlightState": "off"})
            screen.display({"backlightState": "activeOn"})
            return False

        for action in ("home", "down", "cover_home", "volume_up", "volume_down", "lock"):
            with self.assertRaisesRegex(NotReady, "화면이 바뀌었습니다"):
                await screen.check(SimpleNamespace(get_value=wake_again), action)

    async def test_cover_change_during_check(self):
        screen = app_screen()
        screen.update({"lockScreenVisible": True})

        async def change(**kwargs):
            screen.update({"lockScreenVisible": False})
            return False

        with self.assertRaises(NotReady):
            await screen.check(SimpleNamespace(get_value=change), "down")

    async def test_control_center_cannot_dismiss_a_cover_or_survive_locking(self):
        m = object.__new__(Mirror)
        m.cover = app_screen()
        m.cover.update({"lockScreenVisible": True})
        with self.assertRaises(NotReady):
            await m.cover.check(None, "control_center")
        m.cover.update({"lockScreenVisible": False})
        drag = AsyncMock()
        m.s = SimpleNamespace(
            _ensure_hid=AsyncMock(side_effect=lambda: m.cover.update({"lockScreenVisible": True})),
            _indigo=SimpleNamespace(drag=drag),
        )
        with self.assertRaises(NotReady):
            await m.swipe_cover(opening=True, control_center=True)
        drag.assert_not_awaited()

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
        sent = []
        m.on_sent = sent.append
        for rotation, top, bottom in (
            (0, DIGITIZER_EDGE_TOP, DIGITIZER_EDGE_BOTTOM),
            (90, DIGITIZER_EDGE_LEFT, DIGITIZER_EDGE_RIGHT),
            (180, DIGITIZER_EDGE_BOTTOM, DIGITIZER_EDGE_TOP),
            (270, DIGITIZER_EDGE_RIGHT, DIGITIZER_EDGE_LEFT),
        ):
            m.s._display_rotation = rotation
            m.cover = app_screen()
            await m.swipe_cover(opening=True, control_center=True)
            self.assertEqual(sent[-1], "control_center")
            self.assertEqual(drag.await_args.kwargs["edge"], top)
            x1, y1, x2, y2 = drag.await_args.args
            start = link.panel_point(x1, y1, -rotation)
            end = link.panel_point(x2, y2, -rotation)
            self.assertGreater(start[0], 0.75)
            self.assertLess(start[1], 0.01)
            self.assertGreater(end[1], 0.6)
            for opening, edge in ((True, top), (False, bottom)):
                if not opening:
                    m.cover.update({"lockScreenVisible": True})
                await m.swipe_cover(opening=opening)
                self.assertEqual(sent[-1], "notifications")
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
        self.assertEqual(drag.await_count, 12)

    async def test_hid_attachment_clears_active_touch(self):
        m = object.__new__(Mirror)
        m.cover = app_screen()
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
        with patch("iphonedesk.device.link.PasteboardService", return_value=ctx):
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
        fake = object.__new__(Mirror)
        fake.s = SimpleNamespace(_rsd=None)
        ctx = AsyncMock()
        ds = ctx.__aenter__.return_value
        ds.get_media_stream_server_status.return_value = {"running": True, "sessions": [{"connection": {}}]}
        with patch("iphonedesk.device.link.DisplayService", return_value=ctx), self.assertRaises(NotReady):
            await fake.start()
        ds.stop_media_stream.assert_not_awaited()


class OwnershipTests(unittest.IsolatedAsyncioTestCase):
    async def test_unknown_or_other_sessions_are_never_stopped(self):
        ours, theirs = uuid4(), uuid4()
        for rows, answer in (
            ([], True),
            (None, False),
            ([{}], False),
            ([session("unrecognized")], False),
            ([session(theirs)], True),
            ([session(ours), session(theirs)], False),
            ([session(ours), session(ours)], False),
            ([session(ours), {}], False),
        ):
            ctx, ds = service_context()
            ds.get_media_stream_server_status.return_value = {"sessions": rows}
            with self.subTest(rows=rows), patch("iphonedesk.device.link.DisplayService", return_value=ctx):
                self.assertIs(await link.release_owned_stream(None, ours), answer)
                ds.stop_media_stream.assert_not_awaited()
        self.assertFalse(await link.release_owned_stream(None, None))

    async def test_stop_only_our_sole_session_once_and_verify(self):
        ours = uuid4()
        for rows, answer in (
            ([[], []], True),
            ([[session(ours)], [session(uuid4())]], True),
            ([[session(ours)]] * 3, False),
        ):
            ctx, ds = service_context()
            ds.get_media_stream_server_status.side_effect = [
                {"sessions": [session(ours)]},
                *({"sessions": group} for group in rows),
            ]
            with patch("iphonedesk.device.link.DisplayService", return_value=ctx):
                self.assertIs(await link.release_owned_stream(None, ours), answer)
            ds.stop_media_stream.assert_awaited_once_with(stop_all=True)
            self.assertGreaterEqual(ds.get_media_stream_server_status.await_count, 2)

    async def test_lost_stop_reply_only_rechecks_status(self):
        ours = uuid4()
        for rows, ok in (([], True), ([session(ours)], False)):
            ctx, ds = service_context()
            retry, other = service_context()
            ds.get_media_stream_server_status.return_value = {"sessions": [session(ours)]}
            other.get_media_stream_server_status.return_value = {"sessions": rows}
            ds.stop_media_stream.side_effect = ConnectionResetError()
            with patch("iphonedesk.device.link.DisplayService", side_effect=[ctx, retry]):
                self.assertIs(await link.release_owned_stream(None, ours), ok)
            ds.stop_media_stream.assert_awaited_once()
            other.stop_media_stream.assert_not_awaited()

    async def test_cancelled_contact_is_released_without_creating_new_hid(self):
        m = object.__new__(Mirror)
        active = asyncio.Event()

        async def touch(state, *args, **kwargs):
            if state == link.TOUCHSCREEN_STATE_CONTACT:
                active.set()
                await asyncio.Event().wait()

        send = AsyncMock(side_effect=touch)
        m.s = SimpleNamespace(
            _uhs=SimpleNamespace(send_touchscreen=send), _touch_service_id=3, _ensure_hid=AsyncMock()
        )
        task = asyncio.create_task(m.touch((60, 90)))
        await asyncio.wait_for(active.wait(), 1)
        await stop_task(task)
        self.assertEqual(m.point, (60, 90))
        m.closed = True
        await m.touch(m.point, False)
        self.assertIsNone(m.point)
        self.assertEqual(send.await_count, 2)
        self.assertEqual(send.await_args.args, (link.TOUCHSCREEN_STATE_RELEASE, 60, 90))
        m.s._uhs = None
        await m.touch((1, 2), False)
        m.s._ensure_hid.assert_awaited_once()

    def mirror(self):
        s = SimpleNamespace(
            _rsd=None,
            _subscribers={},
            _hid_worker_task=None,
            _shared_session_id=uuid4(),
            _stream_ready=asyncio.Event(),
            _stream_started_t=0.0,
            _resolve_display=AsyncMock(),
            _ensure_fresh_stream=AsyncMock(),
            _ensure_hid=AsyncMock(),
            _rctl_feedback_loop=asyncio.Event().wait,
            _decoder_refresh_loop=asyncio.Event().wait,
            _display_monitor_loop=asyncio.Event().wait,
            _stop_hid=AsyncMock(),
            _stop_active_stream=AsyncMock(),
        )
        with patch("iphonedesk.device.link.DeskStream", return_value=s):
            m = Mirror(None)
        m.watch_lock = asyncio.Event().wait
        m.attach_input = AsyncMock(wraps=m.attach_input)
        return m

    async def test_first_click_uses_fresh_hid_once_with_or_without_manual_reset(self):
        points = ((10, 20), (30, 40))
        states = (link.TOUCHSCREEN_STATE_CONTACT, link.TOUCHSCREEN_STATE_RELEASE)
        for manual_reset in (False, True):
            m = self.mirror()
            m.cover = app_screen()
            s = m.s
            s._stream_ready.set()
            # Both connections advertise the same touchscreen, even when the
            # one opened during startup silently drops every touch.
            s._touch_service_id = 257
            initial, fresh = AsyncMock(), AsyncMock()
            s._uhs = initial
            s._stop_hid.side_effect = partial(setattr, s, "_uhs", fresh)
            ctx, ds = service_context()
            ds.get_media_stream_server_status.return_value = {"sessions": []}
            with (
                self.subTest(manual_reset=manual_reset),
                patch("iphonedesk.device.link.DisplayService", return_value=ctx),
                patch("iphonedesk.device.link.release_owned_stream", return_value=True),
            ):
                try:
                    await m.start()
                    s._stop_hid.assert_not_awaited()
                    if manual_reset:
                        await m.reset_input()
                    for point in points:
                        await m.prepare_input("down")
                        await m.touch(point)
                        await m.touch(point, False)
                    initial.send_touchscreen.assert_not_awaited()
                    self.assertEqual(
                        [c.args for c in fresh.send_touchscreen.await_args_list],
                        [(state, *point) for point in points for state in states],
                    )
                    s._stop_hid.assert_awaited_once()
                    self.assertEqual(m.attach_input.await_count, 2)
                finally:
                    await m.close()

    async def test_preview_creates_no_input_and_close_is_idempotent(self):
        m = self.mirror()
        m.s._stream_ready.set()
        m.view_only = True
        ctx, ds = service_context()
        ds.get_media_stream_server_status.return_value = {"sessions": []}
        with (
            patch("iphonedesk.device.link.DisplayService", return_value=ctx),
            patch("iphonedesk.device.link.release_owned_stream", return_value=True) as release,
        ):
            await m.start()
            self.assertTrue(m.owned)
            m.attach_input.assert_not_awaited()
            m.s._ensure_hid.assert_not_awaited()
            with self.assertRaises(NotReady):
                await m.transfer("preview")
            self.assertTrue(await m.close())
            self.assertTrue(await m.close())
            release.assert_awaited_once_with(None, m.s._shared_session_id)
            m.s._stop_active_stream.assert_awaited_once()
            self.assertFalse(m.s._subscribers)
            self.assertTrue(all(t.done() for t in m.jobs))

    async def test_cancelled_handshake_still_closes_our_session(self):
        m = self.mirror()
        ctx, ds = service_context()
        ds.get_media_stream_server_status.return_value = {"sessions": []}
        started = asyncio.Event()
        replied = asyncio.Event()

        async def negotiate():
            started.set()
            await replied.wait()

        m.s._ensure_fresh_stream.side_effect = negotiate
        with (
            patch("iphonedesk.device.link.DisplayService", return_value=ctx),
            patch("iphonedesk.device.link.release_owned_stream", side_effect=OSError) as release,
        ):
            action = asyncio.create_task(m.start())
            await asyncio.wait_for(started.wait(), 1)
            action.cancel()
            replied.set()
            with self.assertRaises(asyncio.CancelledError):
                await action
            self.assertFalse(await m.close())
            release.assert_awaited_once()
            m.s._stop_active_stream.assert_awaited_once()
            m.attach_input.assert_not_awaited()

    async def test_start_rejects_ambiguous_status_without_taking_ownership(self):
        for result in ({}, {"sessions": None}, {"sessions": [{}]}):
            m = self.mirror()
            ctx, ds = service_context()
            ds.get_media_stream_server_status.return_value = result
            with (
                patch("iphonedesk.device.link.DisplayService", return_value=ctx),
                patch("iphonedesk.device.link.release_owned_stream") as release,
            ):
                with self.assertRaises(NotReady):
                    await m.start()
                await m.close()
                release.assert_not_awaited()
                m.s._ensure_fresh_stream.assert_not_awaited()

    async def test_lock_observer_failure_revokes_access(self):
        m = object.__new__(Mirror)
        m.s = SimpleNamespace(_rsd=None)
        m.cover = app_screen()
        ctx, service = service_context()
        entered = asyncio.Event()

        async def events():
            entered.set()
            yield {"lockScreenVisible": False}
            raise RuntimeError("malformed event")

        service.standby_state_updates = events
        with patch("iphonedesk.device.link.DeviceInfoService", return_value=ctx):
            watch = asyncio.create_task(m.watch_lock())
            try:
                await asyncio.wait_for(entered.wait(), 1)
                self.assertIsNone(m.cover.visible)
                with self.assertRaises(NotReady):
                    m.cover.allow_text()
            finally:
                await stop_task(watch)


if __name__ == "__main__":
    unittest.main(verbosity=2)
