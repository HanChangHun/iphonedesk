"""Type a passcode into a simulated iPhone. No real device, picture or passcode is involved."""

import asyncio
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

import av

from iphonedesk import unlock
from iphonedesk.commands.cli import validate
from iphonedesk.commands.control import Commands
from iphonedesk.device.link import CoverState, Mirror
from iphonedesk.device.picture import Picture, shades
from iphonedesk.engine import Engine
from iphonedesk.inputs import InputQueue
from iphonedesk.ui.keyboard import ascii_usages
from iphonedesk.unlock import BACKSPACE, ERASE, RETURN, Passcode, differs, opened, same
from tests.fixtures import stop_task

FAST = {
    "HOLD": 0.001,
    "GAP": 0.001,
    "POLL": 0.002,
    "SLEEP_WAIT": 0.2,
    "WAKE_WAIT": 0.2,
    "OPEN_WAIT": 0.05,
    "UNLOCK_WAIT": 0.25,
    "FADE": 0.004,
    "STEADY_WAIT": 0.05,
    "SETTLE": 0.01,
    "KEYBOARD_SETTLE": 0.01,
    "FACE_ID": 0.03,
    "DISPLAY_SETTLE": 0.01,
    "CALL_LIMIT": 0.3,
    "ANSWER_WAIT": 0.1,
    "RELEASE_LIMIT": 0.05,
    "POWER_COOLDOWN": 0.02,
}
CLEAR = [(BACKSPACE,)] * ERASE


def picture(level):
    frame = av.VideoFrame(80, 176, "bgra")
    frame.planes[0].update(bytes([level]) * frame.planes[0].buffer_size)
    return frame, 80, 176, 0


def passcode(text, target="phone"):
    enter = not (text.isdigit() and len(text) in (4, 6))
    return Passcode(target, [ascii_usages(char) for char in text], enter=enter)


class Phone:
    """An iPhone with a Lock Screen, a passcode screen and an app behind them."""

    def __init__(self, code="123456", *, awake=False, dark=False, closes=False):
        # Whether a swipe up closes an open passcode screen or only tries Face ID again is not known.
        self.code, self.dark, self.closes = code, dark, closes
        self.locked, self.awake, self.opened = True, awake, False
        self.typed, self.app = "", []
        self.keys, self.log = [], []
        self.on_key = self.on_swipe = lambda: None
        self.wakes = True
        self.shown = []
        self.engine = Engine()
        self.engine.enabled = self.engine.running = True
        self.engine.loop = asyncio.get_running_loop()
        self.engine.minimized = False
        m = self.mirror = object.__new__(Mirror)
        m.cover = CoverState()
        m.need_refresh = False
        m.last_input = asyncio.get_running_loop().time()
        self.rsd = NS(get_value=self.get_value)
        m.s = NS(
            _rsd=self.rsd,
            _uhs=NS(send_keyboard=self.send_keyboard),
            _indigo=NS(send_button=self.send_button, drag=self.swipe),
            _touch_service_id=1,
            _kb_service_id=None,
            _display_rotation=0,
            _ensure_hid=self.nothing,
            _ensure_keyboard=self.attach,
            _stop_hid=self.nothing,
        )
        m._builtin_displays = self.displays
        m.reset_input = self.reset
        self.engine.control = NS(latest=None, revision=None, disable=Mock(), changed=Mock())
        self.queue = self.engine.inputs = InputQueue(self.engine, m, self.engine.generation)
        m.cover.update({"lockScreenVisible": True, "standByVisible": False})
        self.show_display(awake)
        m.cover.on_sleep = lambda: self.engine._display_slept(self.engine.generation)
        m.cover.on_unlock = self.queue.schedule_unlock_prime
        self.stages = []
        self.engine.unlock_changed.connect(lambda _passcode, stage: self.stages.append(stage))
        self.engine.passcode_shown.connect(self.shown.append)

    async def nothing(self):
        pass

    async def attach(self):
        self.log.append("keyboard")
        self.mirror.s._kb_service_id = 7

    async def reset(self):
        self.log.append("detach")
        self.mirror.s._kb_service_id = None

    async def get_value(self, key):
        return self.locked

    async def displays(self):
        display = {"backlightState": "activeOn" if self.awake else "inactiveOn"}
        return display, [display]

    def show_display(self, awake):
        self.awake = awake
        self.mirror.cover.display({"backlightState": "activeOn" if awake else "inactiveOn"})
        if awake:
            self.draw()

    def draw(self):
        level = (8 if self.opened else 12) if self.dark else (60 if self.opened else 160)
        self.engine.paused = False
        self.engine.control.latest = picture(level)
        self.engine.control.revision = self.mirror.cover.revision
        self.engine.received += 1

    async def send_button(self, _page, usage, state):
        if usage != 0x30 or state != 1:
            return
        self.log.append("off" if self.awake else "on")
        self.opened, self.typed = False, ""
        if not self.awake and not self.wakes:
            return
        asyncio.get_running_loop().call_later(0.004, self.show_display, not self.awake)

    async def swipe(self, *_args, **_options):
        self.log.append("swipe")
        self.on_swipe()
        if self.locked and (self.closes or not self.opened):
            self.opened, self.typed = not self.opened, ""
        if self.locked:
            self.draw()

    def open_by_hand(self, typed=""):
        """Somebody swiped on the iPhone itself and may have typed there."""
        self.opened, self.typed = True, typed
        self.draw()

    def unlock(self):
        self.locked = False
        self.mirror.cover.update({"lockScreenVisible": False, "standByVisible": False})

    async def send_keyboard(self, service, keys):
        assert service == 7
        if not keys:
            return
        self.keys.append(tuple(keys))
        self.on_key()
        if not self.locked:
            self.app.append(tuple(keys))
        elif not self.opened:
            # The first key only opens the passcode screen. The shared picture does not show that.
            self.opened = True
        elif keys == (BACKSPACE,):
            self.typed = self.typed[:-1]
        elif keys != (RETURN,):
            self.typed += next(c for c in map(chr, range(32, 127)) if tuple(ascii_usages(c) or ()) == keys)
        submitted = keys == (RETURN,) or (self.code.isdigit() and len(self.typed) == len(self.code))
        if self.locked and submitted:
            if self.typed == self.code:
                self.unlock()
            self.typed = ""


class UnlockTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch.multiple(unlock, **FAST))

    async def try_code(self, phone, code="123456"):
        attempt = code if isinstance(code, Passcode) else passcode(code)
        buffers = list(attempt.keys)
        worker = asyncio.create_task(phone.queue.run())
        try:
            phone.engine.unlock(attempt)
            async with asyncio.timeout(3):
                while not phone.stages or phone.stages[-1] in ("wake", "open", "type", "check"):
                    await asyncio.sleep(0.002)
                while phone.queue.processing:
                    await asyncio.sleep(0.002)
        finally:
            await stop_task(worker)
        self.assertEqual(attempt.keys, [])
        self.assertFalse(any(any(buffer) for buffer in buffers))
        self.assertEqual(phone.app, [])
        return phone.stages[-1]

    async def test_one_submit_wakes_opens_types_and_confirms(self):
        phone = Phone()
        self.assertEqual(await self.try_code(phone), "unlocked")
        self.assertEqual(phone.stages, ["wake", "open", "type", "check", "unlocked"])
        self.assertEqual(phone.log, ["on", "keyboard", "swipe"])
        # No Return: six digits submit themselves.
        self.assertEqual(phone.keys, [*CLEAR, *(tuple(ascii_usages(c)) for c in "123456")])

    async def test_awake_lock_screen_stays_on(self):
        phone = Phone(awake=True)
        self.assertEqual(await self.try_code(phone), "unlocked")
        self.assertEqual(phone.stages, ["open", "type", "check", "unlocked"])
        self.assertEqual(phone.log, ["keyboard", "swipe"])

    async def swipe_first(self, phone, times=1, gap=0.15):
        """People try to unlock first, and only then notice that they need the passcode."""
        worker = asyncio.create_task(phone.queue.run())
        for _ in range(times):
            phone.engine.send("home")
            await asyncio.sleep(gap)
        await asyncio.sleep(0.15)
        await stop_task(worker)
        phone.log.clear()

    async def test_passcode_screen_that_is_already_open_is_used_as_it_is(self):
        for left in ("", "12", "12345"):
            phone = Phone(awake=True)
            await self.swipe_first(phone)
            self.assertEqual(phone.shown, [phone.queue.generation])
            phone.typed = left
            self.assertEqual(await self.try_code(phone), "unlocked")
            # No swipe, which could close it, and no side button.
            self.assertEqual(phone.log, ["keyboard"])

    async def test_app_switcher_over_the_lock_screen_is_the_same_swipe(self):
        phone, results = Phone(awake=True), []
        phone.engine.input_result.connect(lambda *result: results.append(result))
        worker = asyncio.create_task(phone.queue.run())
        phone.engine.send("switcher")
        await asyncio.sleep(0.3)
        await stop_task(worker)
        self.assertEqual((phone.log, len(phone.shown), results), (["swipe"], 1, []))

    async def test_two_swipes_still_find_an_open_passcode_screen(self):
        # The second one comes before or after the first was judged.
        for gap in (0.012, 0.15):
            phone = Phone(awake=True)
            await self.swipe_first(phone, times=2, gap=gap)
            self.assertTrue(phone.opened)
            self.assertEqual(len(phone.shown), 1 if gap < 0.1 else 2)
            self.assertEqual(await self.try_code(phone), "unlocked")
            self.assertEqual(phone.log, ["keyboard"])

    async def test_passcode_screen_that_was_closed_again_opens_once(self):
        phone = Phone(awake=True, closes=True)
        await self.swipe_first(phone, times=2)
        self.assertFalse(phone.opened)
        self.assertEqual(len(phone.shown), 1)
        self.assertEqual(await self.try_code(phone), "unlocked")
        self.assertEqual(phone.log, ["keyboard", "swipe"])

    async def test_passcode_screen_opened_on_the_iphone_needs_no_side_button(self):
        for closes, swipes in ((False, 1), (True, 2)):
            phone = Phone(awake=True, closes=closes)
            phone.open_by_hand("12")
            self.assertEqual(await self.try_code(phone), "unlocked")
            self.assertEqual(phone.log, ["keyboard"] + ["swipe"] * swipes)

    async def test_long_text_left_in_a_custom_passcode_field_is_cleared(self):
        phone = Phone("a long passcode", awake=True)
        phone.open_by_hand("a long pas")
        self.assertEqual(await self.try_code(phone, "a long passcode"), "unlocked")

    async def test_dark_wallpaper_keeps_the_display_on(self):
        for closes in (False, True):
            phone = Phone(awake=True, dark=True, closes=closes)
            self.assertEqual(await self.try_code(phone), "unlocked")
            self.assertEqual(phone.log, ["keyboard", "swipe"])
            phone = Phone(awake=True, dark=True, closes=closes)
            await self.swipe_first(phone)
            self.assertEqual(phone.shown, [])
            self.assertEqual(await self.try_code(phone), "unlocked")
            self.assertEqual(phone.log, ["keyboard", "swipe"])

    async def test_paused_picture_keeps_the_display_on(self):
        for closes in (False, True):
            phone = Phone(awake=True, closes=closes)
            phone.draw = lambda: None
            phone.engine.pause_video(phone.engine.generation)
            self.assertEqual(await self.try_code(phone), "unlocked")
            self.assertEqual(phone.log, ["keyboard", "swipe"])
            # The passcode screen was seen before the pause, so a swipe could only close it.
            phone = Phone(awake=True, closes=closes)
            await self.swipe_first(phone)
            phone.engine.pause_video(phone.engine.generation)
            self.assertEqual(await self.try_code(phone), "unlocked")
            self.assertEqual(phone.log, ["keyboard"])
        # The second swipe closed it again.
        phone = Phone(awake=True, closes=True)
        await self.swipe_first(phone, times=2)
        phone.engine.pause_video(phone.engine.generation)
        self.assertEqual(await self.try_code(phone), "unlocked")
        self.assertEqual(phone.log, ["keyboard", "swipe"])

    async def test_sheet_waits_for_face_id(self):
        self.enterContext(patch.object(unlock, "FACE_ID", 0.3))
        phone = Phone(awake=True)
        started = time.monotonic()
        phone.engine.passcode_shown.connect(lambda _: phone.log.append(time.monotonic() - started))
        worker = asyncio.create_task(phone.queue.run())
        phone.engine.send("home")
        await asyncio.sleep(0.5)
        await stop_task(worker)
        self.assertGreater(phone.log[-1], 0.28)

    async def test_recognized_face_ends_the_watch_while_the_cover_still_closes(self):
        def recognized(phone):
            phone.opened = True
            phone.draw()
            phone.locked = False

        phone = Phone(awake=True)
        phone.on_swipe = lambda: recognized(phone)
        await self.swipe_first(phone)
        self.assertEqual((phone.shown, phone.queue.passcode_screen), ([], None))
        self.enterContext(patch.object(unlock, "FACE_ID", 0.1))
        phone = Phone(awake=True)
        phone.on_swipe = lambda: asyncio.get_running_loop().call_later(0.07, setattr, phone, "locked", False)
        await self.swipe_first(phone)
        self.assertEqual(phone.shown, [])
        self.assertIsNotNone(phone.queue.passcode_screen)

    async def test_question_to_the_iphone_is_never_cut_off(self):
        """A request that is cancelled closes this connection for the rest of the share."""
        for action, gap in (
            ("home", 0.02),
            ("home", 0.04),
            ("home", 0.06),
            ("submit", 0.02),
            ("submit", 0.05),
        ):
            phone, cut = Phone(awake=True), []

            async def slow(key, phone=phone, cut=cut):
                try:
                    await asyncio.sleep(0.015)
                except asyncio.CancelledError:
                    cut.append(key)
                    raise
                return phone.locked

            phone.rsd.get_value = slow
            await self.swipe_first(phone, times=2 if action == "home" else 1, gap=gap)
            if action == "submit":
                self.assertEqual(await self.try_code(phone), "unlocked")
            await asyncio.sleep(0.05)
            self.assertEqual(cut, [])
        phone, cut = Phone(awake=True), []

        async def late(key):
            try:
                await asyncio.sleep(0.3)
            except asyncio.CancelledError:
                cut.append(key)
                raise
            return True

        phone.rsd.get_value = late
        self.assertEqual(await self.try_code(phone), "stopped")
        await asyncio.sleep(0.3)
        self.assertEqual((cut, phone.keys), ([], []))

    async def test_failed_try_is_forgotten_once_the_iphone_unlocks_or_sleeps(self):
        def unlock_there(phone):
            phone.unlock()
            phone.locked, phone.opened, phone.typed = True, False, ""
            phone.mirror.cover.update({"lockScreenVisible": True, "standByVisible": False})
            phone.draw()

        def sleep(phone):
            phone.show_display(False)
            phone.opened, phone.typed = False, ""
            phone.show_display(True)

        for between in (unlock_there, sleep):
            phone = Phone(awake=True)
            self.assertEqual(await self.try_code(phone, "000000"), "refused")
            self.assertTrue(phone.queue.passcode_left)
            between(phone)
            phone.stages.clear()
            await self.swipe_first(phone)
            self.assertEqual(await self.try_code(phone), "unlocked")
            self.assertEqual(phone.log, ["keyboard"])

    async def test_try_that_sent_nothing_leaves_the_display_on(self):
        phone, attempt = Phone(awake=True), passcode("123456")
        phone.on_swipe = attempt.cancel
        self.assertEqual(await self.try_code(phone, attempt), "stopped")
        phone.on_swipe = lambda: None
        phone.stages.clear()
        phone.log.clear()
        self.assertEqual(await self.try_code(phone), "unlocked")
        self.assertNotIn("off", phone.log)

    async def test_new_keyboard_gets_time_before_the_first_key(self):
        self.enterContext(patch.object(unlock, "KEYBOARD_SETTLE", 0.1))
        phone = Phone(awake=True)
        await self.swipe_first(phone)
        attach, send, ready = phone.attach, phone.send_keyboard, []

        async def attached():
            await attach()
            ready.append(time.monotonic() + 0.09)

        async def deaf(service, keys):
            if time.monotonic() >= ready[0]:
                await send(service, keys)

        phone.mirror.s._ensure_keyboard, phone.mirror.s._uhs.send_keyboard = attached, deaf
        self.assertEqual(await self.try_code(phone), "unlocked")
        self.assertEqual(len(phone.keys), ERASE + 6)

    async def test_swipe_that_unlocks_is_not_reported_as_a_passcode_screen(self):
        def face_id(phone):
            asyncio.get_running_loop().call_later(0.02, phone.unlock)

        def no_passcode(phone):
            phone.locked = False

        def lost(phone):
            phone.mirror.s._indigo.drag = phone.nothing_happens

        for change in (face_id, no_passcode, lost):
            phone = Phone(awake=True)
            phone.nothing_happens = AsyncMock()
            if change is face_id:
                phone.on_swipe = lambda p=phone: face_id(p)
            else:
                change(phone)
            await self.swipe_first(phone)
            self.assertEqual(phone.shown, [])

    async def test_face_id_while_the_passcode_screen_opens_sends_no_key(self):
        phone, attempt = Phone(awake=True), passcode("123456")
        phone.on_swipe = phone.unlock
        self.assertEqual(await self.try_code(phone, attempt), "unlocked")
        self.assertEqual((phone.keys, phone.log, attempt.sent), ([], ["keyboard", "swipe"], False))

    async def test_display_that_does_not_go_off_ends_without_a_key(self):
        async def slow():
            raise TimeoutError

        async def dropped(_page, _usage, _state):
            pass

        for fault in (
            lambda phone: setattr(phone.mirror, "_builtin_displays", slow),
            lambda phone: setattr(phone.mirror.s._indigo, "send_button", dropped),
        ):
            phone, attempt = Phone(awake=True), passcode("123456")
            phone.open_by_hand("12")
            phone.queue.passcode_left = True
            fault(phone)
            self.assertEqual(await self.try_code(phone, attempt), "stopped")
            self.assertEqual((phone.log, phone.keys, attempt.sent), ([], [], False))
            # The display goes off before the next try as well.
            self.assertTrue(phone.queue.passcode_left)
            # The next try repairs the connection before it uses the button.
            self.assertTrue(phone.mirror.need_refresh)

    async def test_stale_connection_is_repaired_before_the_side_button(self):
        phone = Phone(awake=True)
        phone.opened, phone.typed = True, "12"
        phone.mirror.need_refresh = phone.queue.passcode_left = True
        press, reset = phone.mirror.s._indigo.send_button, phone.mirror.reset_input

        async def stale(*args):
            if not phone.mirror.need_refresh:
                await press(*args)

        async def repair():
            await reset()
            phone.mirror.need_refresh = False

        phone.mirror.s._indigo.send_button, phone.mirror.reset_input = stale, repair
        self.assertEqual(await self.try_code(phone), "unlocked")
        self.assertEqual(phone.log, ["detach", "off", "on", "keyboard", "swipe"])

    async def test_display_that_reports_two_sleep_states_is_woken_after_the_last(self):
        phone = Phone(awake=True)
        phone.queue.passcode_left = True
        show = phone.show_display

        def off_twice(awake):
            show(awake)
            if not awake:
                asyncio.get_running_loop().call_later(
                    0.05, phone.mirror.cover.display, {"backlightState": "off"}
                )

        async def displays():
            revision = phone.mirror.cover.revision
            await asyncio.sleep(0.06)
            display = {"backlightState": phone.mirror.cover.backlight}
            return (display, [display]) if revision == phone.mirror.cover.revision else (None, [])

        phone.show_display, phone.mirror._builtin_displays = off_twice, displays
        self.enterContext(patch.object(unlock, "DISPLAY_SETTLE", 0.1))
        self.assertEqual(await self.try_code(phone), "unlocked")

    async def test_face_id_before_the_side_button_leaves_the_display_on(self):
        phone = Phone(awake=True)
        phone.queue.last_power = time.monotonic()
        phone.queue.passcode_left = True
        self.enterContext(patch.object(unlock, "POWER_COOLDOWN", 0.1))
        asyncio.get_running_loop().call_later(0.05, phone.unlock)
        self.assertEqual(await self.try_code(phone), "unlocked")
        self.assertEqual((phone.log, phone.keys), ([], []))

    async def test_display_that_lights_up_by_itself_is_not_switched_off(self):
        phone = Phone()
        displays = phone.mirror._builtin_displays

        async def lights_up():
            phone.show_display(True)
            return await displays()

        phone.mirror._builtin_displays = lights_up
        self.assertEqual(await self.try_code(phone), "unlocked")
        self.assertEqual(phone.log, ["keyboard", "swipe"])

    async def test_unanswered_device_calls_free_the_queue_soon(self):
        async def never(*_args, **_options):
            await asyncio.Event().wait()

        self.enterContext(patch.multiple(unlock, CALL_LIMIT=0.05, RELEASE_LIMIT=0.05))
        for block in (
            lambda phone: setattr(phone.mirror, "_builtin_displays", never),
            lambda phone: setattr(phone.mirror.s, "_ensure_keyboard", never),
            lambda phone: setattr(phone.mirror.s._indigo, "drag", never),
            lambda phone: setattr(phone.mirror.s._uhs, "send_keyboard", never),
        ):
            phone = Phone()
            block(phone)
            # try_code() gives up after three seconds.
            self.assertEqual(await self.try_code(phone), "stopped")
            self.assertEqual(phone.keys, [])

    async def test_lost_swipe_after_waking_loses_only_a_backspace(self):
        phone = Phone()
        phone.mirror.s._indigo.drag = AsyncMock()
        self.assertEqual(await self.try_code(phone), "unlocked")
        self.assertEqual(phone.log, ["on", "keyboard"])

    async def test_letters_need_return_and_shift(self):
        phone = Phone("aB 1!")
        self.assertEqual(await self.try_code(phone, "aB 1!"), "unlocked")
        self.assertEqual(phone.keys[-1], (RETURN,))
        self.assertIn((225, 5), phone.keys)

    async def test_wrong_passcode_is_one_try_and_frees_the_keyboard_on_the_iphone(self):
        phone = Phone()
        attempt = passcode("000000")
        self.assertEqual(await self.try_code(phone, attempt), "refused")
        self.assertTrue(attempt.sent)
        self.assertEqual(len(phone.keys), ERASE + 6)
        self.assertEqual(phone.log[-1], "detach")
        phone.stages.clear()
        phone.log.clear()
        self.assertEqual(await self.try_code(phone), "unlocked")
        self.assertEqual(phone.log, ["off", "on", "keyboard", "swipe"])

    async def test_face_id_midway_stops_the_keys(self):
        for after in (1, 4):
            with self.subTest(after=after):
                phone = Phone()
                phone.on_key = lambda p=phone, n=after: len(p.keys) == ERASE + n and p.unlock()
                # The key that is already on its way is not a new one.
                phone.app = Mock(append=Mock())
                worker = asyncio.create_task(phone.queue.run())
                phone.engine.unlock(passcode("123456"))
                while phone.stages[-1:] != ["unlocked"]:
                    await asyncio.sleep(0.002)
                await stop_task(worker)
                self.assertEqual(len(phone.keys), ERASE + after)

    async def test_nothing_is_typed_after_face_id_while_the_cover_still_closes(self):
        for code, after in (("123456", ERASE + 2), ("12345", ERASE + 5)):
            phone = Phone(code)

            def recognized(phone=phone, after=after):
                if len(phone.keys) == after:
                    phone.locked = False  # `lockScreenVisible` follows only after the animation.

            phone.on_key = recognized
            phone.app = Mock(append=Mock())
            attempt = passcode(code)
            worker = asyncio.create_task(phone.queue.run())
            phone.engine.unlock(attempt)
            async with asyncio.timeout(3):
                while phone.stages[-1:] not in (["unlocked"], ["stopped"], ["refused"]):
                    await asyncio.sleep(0.002)
            await stop_task(worker)
            self.assertEqual((phone.stages[-1], len(phone.keys)), ("unlocked", after))

    async def test_face_id_before_typing_sends_no_key(self):
        phone = Phone()
        phone.on_swipe = phone.unlock
        attempt = passcode("123456")
        self.assertEqual(await self.try_code(phone, attempt), "unlocked")
        self.assertEqual((phone.keys, attempt.sent), ([], False))

    async def test_nothing_is_typed_unless_the_iphone_says_it_is_protected(self):
        phone = Phone(awake=True)
        phone.locked = False  # Notification Center over an app, seen when sharing starts.
        attempt = passcode("123456")
        self.assertEqual(await self.try_code(phone, attempt), "unlocked")
        self.assertNotIn("off", phone.log)
        self.assertFalse(phone.mirror.cover.can_unlock)
        self.assertEqual(phone.keys, [])
        for answer in (None, "yes", 1):
            phone = Phone()
            phone.locked = answer
            self.assertEqual(await self.try_code(phone), "stopped")
            self.assertEqual(phone.keys, [])

    async def test_display_that_does_not_wake_ends_without_a_key(self):
        phone = Phone()
        phone.wakes = False
        attempt = passcode("123456")
        self.assertEqual(await self.try_code(phone, attempt), "stopped")
        self.assertEqual((phone.log, phone.keys, attempt.sent), (["on"], [], False))

    async def test_cancel_minimize_disconnect_sleep_and_standby_stop_before_the_next_key(self):
        def standby(phone, _attempt):
            phone.mirror.cover.update({"lockScreenVisible": True, "standByVisible": True})

        for interrupt in (
            lambda phone, attempt: attempt.cancel(),
            lambda phone, attempt: phone.engine.set_minimized(True),
            lambda phone, attempt: phone.engine.change(False),
            lambda phone, attempt: phone.show_display(False),
            standby,
        ):
            phone, attempt = Phone(), passcode("123456")
            phone.on_key = lambda p=phone, a=attempt, stop=interrupt: len(p.keys) == ERASE + 2 and stop(p, a)
            self.assertEqual(await self.try_code(phone, attempt), "stopped")
            self.assertEqual(len(phone.keys), ERASE + 2)
            self.assertTrue(phone.queue.passcode_left)

    async def test_lost_connection_reports_only_the_outcome(self):
        phone = Phone()

        async def lost(*_args):
            raise ConnectionResetError("123456")

        phone.mirror.s._uhs.send_keyboard = lost
        self.assertEqual(await self.try_code(phone), "stopped")
        self.assertEqual(phone.stages, ["wake", "open", "type", "stopped"])

    async def test_side_button_never_gets_a_quick_double_press(self):
        phone = Phone(awake=True)
        phone.queue.passcode_left = True
        phone.mirror.cover.changed_at = 0.0
        presses = []
        press = phone.mirror.s._indigo.send_button

        async def record(page, usage, state):
            if state == 1:
                presses.append(time.monotonic())
            await press(page, usage, state)

        phone.mirror.s._indigo.send_button = record
        phone.queue.last_power = time.monotonic()
        started = phone.queue.last_power
        await self.try_code(phone)
        gap = FAST["POWER_COOLDOWN"] * 0.9
        self.assertGreater(presses[0] - started, gap)
        self.assertGreater(presses[1] - presses[0], gap)

    async def test_queued_passcode_is_wiped_when_the_share_ends(self):
        phone = Phone()
        attempt = passcode("123456")
        phone.queue.unlock(attempt)
        self.assertTrue(attempt.keys)
        phone.queue.discard()
        self.assertEqual((attempt.keys, phone.stages), ([], ["stopped"]))
        phone.engine.change(False)
        for late in (phone.queue.unlock, phone.engine.unlock):
            attempt = passcode("123456")
            late(attempt)
            self.assertEqual(attempt.keys, [])

    async def test_no_command_can_start_it_and_access_stays_blocked(self):
        for request in ({"op": "unlock"}, {"op": "button", "view": "0" * 32, "button": "unlock"}):
            with self.assertRaises(ValueError):
                validate(request)
        phone = Phone(awake=True)
        m = phone.mirror
        m.s._device_silent = False
        m.s._device_disconnected = NS(is_set=lambda: False)
        control = phone.engine.control = Commands(phone.engine, m, phone.engine.generation)
        control.permission = grant = NS(peer=None, control=True)
        control.deadline = time.monotonic() + 60
        control.latest, control.revision = picture(160), m.cover.revision
        self.assertFalse(control.ready(grant))
        # The generic path that other inputs use has no such action.
        worker = asyncio.create_task(phone.queue.run())
        phone.engine.send("unlock", passcode("123456"))
        await asyncio.sleep(0.3)
        await stop_task(worker)
        self.assertEqual((phone.stages, phone.log, phone.keys), ([], [], []))
        control.close()

    async def test_text_forms_show_nothing(self):
        attempt = passcode("987654")
        shown = f"{attempt!r} {attempt} {attempt!s}"
        self.assertNotIn("987654", shown)
        self.assertNotIn("bytearray", shown)


class OfferTests(unittest.TestCase):
    def cover(self, visible, state="activeOn"):
        cover = CoverState()
        cover.update({"lockScreenVisible": visible, "standByVisible": False})
        cover.display({"backlightState": state})
        return cover

    def test_offer_only_asleep_or_on_the_lock_screen(self):
        self.assertTrue(self.cover(True).can_unlock)
        self.assertTrue(self.cover(True, "inactiveOn").can_unlock)
        self.assertTrue(self.cover(True, "off").can_unlock)
        self.assertFalse(self.cover(False).can_unlock)
        self.assertFalse(self.cover(None).can_unlock)
        standby = self.cover(True)
        standby.update({"lockScreenVisible": True, "standByVisible": True})
        self.assertFalse(standby.can_unlock)

    def test_no_offer_for_notification_center_over_an_unlocked_app(self):
        cover = self.cover(False)
        cover.update({"lockScreenVisible": True, "standByVisible": False})
        self.assertFalse(cover.can_unlock)
        cover.display({"backlightState": "inactiveOn"})
        self.assertTrue(cover.can_unlock)
        cover.display({"backlightState": "activeOn"})
        self.assertTrue(cover.can_unlock)


class PictureTests(unittest.TestCase):
    def test_small_copies_tell_the_passcode_screen_from_a_ticking_clock(self):
        decoded = av.VideoFrame(1206, 2622, "yuv420p")
        for plane in decoded.planes:
            plane.update(b"\x80" * plane.buffer_size)
        self.assertEqual(len(shades(Picture(decoded, decoded))), 24 * 52)
        plain = shades(picture(118)[0])
        self.assertEqual(len(plain), 24 * 52)
        self.assertTrue(differs(plain, shades(picture(68)[0])))
        clock = bytearray(plain)
        clock[: len(clock) // 5] = bytes(len(clock) // 5)
        self.assertFalse(differs(plain, bytes(clock)))
        self.assertFalse(same(plain, bytes(clock)))
        clock = bytearray(plain)
        clock[:50] = bytes(50)
        self.assertTrue(same(plain, bytes(clock)))
        # A thin bright clock on a dark, even wallpaper covers few points but much of the light.
        dark = bytes([20]) * 1248
        clock = bytes([200]) * 55 + dark[55:]
        self.assertFalse(same(dark, clock))

    def test_only_a_darker_picture_can_be_the_passcode_screen(self):
        plain, dim = shades(picture(118)[0]), shades(picture(68)[0])
        self.assertTrue(opened(plain, dim))
        self.assertFalse(opened(dim, plain))
        self.assertFalse(opened(plain, plain))

    def test_bright_subject_on_a_dark_wallpaper_is_enough(self):
        for bright in (0.2, 0.3, 0.34):
            cut = int(bright * 1248)
            before = bytes([200]) * cut + bytes([20]) * (1248 - cut)
            after = bytes(round(level * 0.58) for level in before)
            self.assertTrue(opened(before, after))
            self.assertFalse(opened(after, before))
        almost_black = bytes([12]) * 1248
        self.assertFalse(opened(almost_black, bytes([8]) * 1248))


if __name__ == "__main__":
    unittest.main()
