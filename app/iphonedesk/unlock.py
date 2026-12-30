"""Type the iPhone's passcode once. Only the passcode sheet starts this, never a tool or a command."""

import asyncio
import contextlib
import time

from iphonedesk.device.picture import shades
from iphonedesk.device.profile import NotReady
from iphonedesk.inputs import POWER_COOLDOWN

BACKSPACE, RETURN = 42, 40
HOLD, GAP = 0.03, 0.05
POLL = 0.05
SLEEP_WAIT, WAKE_WAIT, OPEN_WAIT, UNLOCK_WAIT = 4.0, 6.0, 2.0, 5.0
# The first pictures after waking can still be fading in.
FADE, STEADY_WAIT = 0.4, 1.5
# Time for the passcode screen to finish opening, and for iOS to notice a new keyboard.
SETTLE, KEYBOARD_SETTLE = 0.6, 0.9
# Face ID gets this long after a swipe before the passcode sheet offers itself.
FACE_ID = 1.5
# More than the digits that can be left in a field that submits itself. The first may be swallowed.
ERASE = 8
# An iPhone can report two sleep states in a row, and it refuses a wake in between.
DISPLAY_SETTLE = 0.7
# One device call may not hold the queue for long, or Cancel and F5 would have to wait for it.
CALL_LIMIT, RELEASE_LIMIT = 3.0, 0.5
# One slow answer over Wi-Fi must not break off a half-typed passcode.
ANSWER_WAIT = 2.0
LIMIT = 40.0


class Passcode:
    """The keys for one try. Nothing else keeps them, and no text form shows them."""

    __slots__ = ("cancelled", "enter", "keys", "sent", "target")

    def __init__(self, target, keys, *, enter):
        self.target = target
        self.keys = keys
        self.enter = enter
        # Set once the iPhone may have received a part. Only such a try can count as a mistake there.
        self.sent = False
        self.cancelled = False

    def wipe(self):
        for key in self.keys:
            key[:] = bytes(len(key))
        self.keys.clear()

    def cancel(self):
        """Called by the window, also while the worker is typing. No key follows."""
        self.cancelled = True
        self.wipe()


def differs(before, after):
    """The passcode screen changes the whole picture. A clock or a notification changes little."""
    if sum(abs(a - b) > 16 for a, b in zip(before, after, strict=True)) > 0.35 * len(before):
        return True
    # On a mostly dark wallpaper only the bright part can get darker.
    lights = sum(before), sum(after)
    return abs(lights[0] - lights[1]) > max(0.2 * max(lights), 6 * len(before))


def steady(before, after):
    return sum(abs(a - b) > 6 for a, b in zip(before, after, strict=True)) < 0.03 * len(before)


def same(before, after):
    """Room for a clock or a small banner, and never for what `differs` accepts."""
    changed = sum(abs(a - b) > 16 for a, b in zip(before, after, strict=True))
    return changed < 0.05 * len(before) and not differs(before, after)


def opened(before, after):
    """Opening the passcode screen dims the wallpaper. Closing it brightens it again."""
    return differs(before, after) and sum(after) < sum(before)


def lock_picture(queue):
    """A small copy of the shared picture, only if it shows the current, awake Lock Screen."""
    engine, cover = queue.engine, queue.mirror.cover
    control = engine.control
    if (
        not cover.locked
        or engine.paused
        or control is None
        or control.latest is None
        or control.revision != cover.revision
    ):
        return None
    return shades(control.latest[0])


async def protected(mirror):
    # The window imports this module, and it must open before the device stack is loaded.
    from iphonedesk.device.link import ask_protected

    try:
        value = await ask_protected(mirror.s._rsd, ANSWER_WAIT)
    except Exception:  # noqa: BLE001 - any failure means the same here
        return None
    return value if isinstance(value, bool) else None


async def watch(queue, before):
    """After a swipe up, remember how the passcode screen looks and tell the window that it is open.

    The shared picture leaves out its keypad, so the window can offer its own field instead.
    """
    cover, started, previous = queue.mirror.cover, time.monotonic(), None
    known = queue.passcode_screen
    while time.monotonic() < started + OPEN_WAIT + SETTLE:
        await asyncio.sleep(POLL)
        if not queue.active() or cover.unlocked:
            return
        now, last = lock_picture(queue), previous
        previous = now
        if now is None or last is None or time.monotonic() < started + SETTLE:
            continue
        # Another swipe can leave an open passcode screen as it is.
        if steady(last, now) and (opened(before, now) or (known is not None and same(known, now))):
            break
    else:
        return
    if await protected(queue.mirror) is not True:
        return
    queue.found_passcode_screen(now)
    await asyncio.sleep(max(0, started + FACE_ID - time.monotonic()))
    if queue.active() and cover.locked and await protected(queue.mirror) is True:
        queue.engine.passcode_shown.emit(queue.generation)


class Unlock:
    """Wake, open the passcode screen, type and confirm as one action of the input queue."""

    def __init__(self, queue, passcode):
        self.queue, self.passcode = queue, passcode
        self.engine, self.mirror = queue.engine, queue.mirror
        self.cover = self.mirror.cover
        self.keyboard_ready = 0.0

    def valid(self):
        # The picture may pause here, because the display goes off on purpose.
        return self.queue.active() and not self.engine.minimized and not self.passcode.cancelled

    def ensure_locked(self):
        self.mirror.ensure_current()
        if not self.cover.locked:
            raise NotReady

    async def run(self):
        m = self.mirror
        m.input_valid, m.input_revision = self.valid, None
        outcome = "stopped"
        try:
            async with asyncio.timeout(LIMIT):
                outcome = "unlocked" if await self.steps() else "refused"
        except NotReady:
            pass
        except Exception:  # noqa: BLE001 - never report what failed while a passcode was in use
            m.need_refresh = True
        finally:
            self.passcode.wipe()
            m.input_valid = m.input_revision = None
            if self.cover.unlocked:
                outcome = "unlocked"
            self.say(outcome)
        if outcome != "unlocked":
            # Digits may be left on the passcode screen, so the next try starts with the display off.
            self.queue.passcode_left = self.queue.passcode_left or self.passcode.sent
            await self.detach()

    def say(self, stage):
        self.engine.unlock_changed.emit(self.passcode, stage)

    async def detach(self):
        """An attached keyboard hides the iPhone's own, which is now needed to unlock it there."""
        m = self.mirror
        if self.queue.active() and m.s._kb_service_id is not None:
            try:
                await m.reset_input()
            except Exception:  # noqa: BLE001 - the next input attaches again
                m.need_refresh = True

    async def steps(self):
        """Return whether the iPhone is unlocked. Anything unexpected stops before the next key."""
        m, passcode = self.mirror, self.passcode
        if not (self.cover.locked and not self.queue.passcode_left and await self.open_awake()):
            self.say("wake")
            await self.light_up()
            self.queue.passcode_left = False
            await self.open_after_waking()
        self.say("type")
        # Clear digits somebody typed. A Lock Screen that did not open swallows the first key and opens.
        for _ in range(max(ERASE, len(passcode.keys))):
            if not await self.press((BACKSPACE,)):
                return True
        for key in passcode.keys:
            if not await self.press(key, part=True):
                return True
        if passcode.enter and not await self.press((RETURN,)):
            return True
        passcode.wipe()
        self.say("check")
        deadline = time.monotonic() + UNLOCK_WAIT
        while time.monotonic() < deadline:
            m.ensure_current()
            if self.cover.unlocked or not await self.protected(unknown=True):
                return True
            await asyncio.sleep(0.1)
        return False

    async def open_awake(self):
        """Get to an open passcode screen without switching the display off.

        It may be open already, because people try to unlock first and then notice that they need a
        passcode. Return False if the iPhone is not locked.
        """
        if not await self.protected():
            return False
        self.say("open")
        await self.attach()
        before, queue = await self.settled_picture(), self.queue
        if before is None:
            # The picture pauses now and then, also on a still screen. Go by what was seen last.
            is_open = queue.passcode_revision == self.cover.revision
        else:
            is_open = queue.passcode_screen is not None and same(queue.passcode_screen, before)
        if not is_open and before is None:
            self.ensure_locked()
            await asyncio.wait_for(self.mirror.swipe_cover(opening=False), CALL_LIMIT)
            await self.wait_unlocked(SETTLE)
        # One swipe opens the plain Lock Screen. A passcode screen that was opened on the iPhone stays as
        # it is, or closes and opens again with the second swipe. A dark wallpaper may show neither, and
        # then Backspace covers the rest.
        elif not is_open and await self.swipe_up(before) is False:
            before = await self.settled_picture()
            if before is not None:
                await self.swipe_up(before)
        await self.wait_unlocked(self.keyboard_ready - time.monotonic())
        return True

    async def open_after_waking(self):
        self.say("open")
        await self.attach()
        await self.wait_unlocked(FADE)
        plain = await self.settled_picture()
        if plain is None:
            raise NotReady
        # A dark wallpaper may hardly change. Backspace covers that.
        await self.swipe_up(plain)
        await self.wait_unlocked(self.keyboard_ready - time.monotonic())

    async def swipe_up(self, before):
        """Return whether that opened the passcode screen, or None if the picture hardly changed."""
        self.ensure_locked()
        await asyncio.wait_for(self.mirror.swipe_cover(opening=False), CALL_LIMIT)
        now = None

        def changed():
            nonlocal now
            now = lock_picture(self.queue)
            return now is not None and differs(before, now)

        moved = await self.wait(lambda: self.cover.unlocked or changed(), OPEN_WAIT)
        await self.wait_unlocked(SETTLE)
        if self.cover.unlocked:
            return True
        if not moved:
            return None
        screen = lock_picture(self.queue)
        if screen is not None and opened(before, screen):
            self.queue.found_passcode_screen(screen)
        return opened(before, now)

    async def attach(self):
        m = self.mirror
        await m.prepare_input("cover_home")
        # Opening the passcode screen may count as a new cover. `ensure_locked` keeps the check that matters.
        m.input_revision = None
        self.ensure_locked()
        if m.s._kb_service_id is None:
            await asyncio.wait_for(m.s._ensure_keyboard(), CALL_LIMIT)
            self.keyboard_ready = time.monotonic() + KEYBOARD_SETTLE

    async def light_up(self):
        """Show the plain Lock Screen with an empty passcode field behind it."""
        m, cover = self.mirror, self.cover
        await self.wait_for_button()
        if cover.locked:
            # Repair a stale connection first. A lost press would leave old digits in the field.
            with contextlib.suppress(NotReady):  # It may have gone to sleep by itself.
                await m.prepare_input("lock")
        if cover.locked and await self.protected():
            # The passcode screen may be open and hold digits from an earlier try. Switching the
            # display off and on is the one way to a known, empty state.
            with contextlib.suppress(NotReady):
                await self.power(m.button, "lock")
            m.input_revision = None
            await self.wait(lambda: cover.can_wake or cover.unlocked, SLEEP_WAIT)
            if not cover.can_wake:
                m.need_refresh = True
                raise NotReady
            await self.wait_for_button()
        m.input_revision = None
        if not cover.locked:
            try:
                await self.power(m.wake)
            except NotReady:
                if not cover.awake:  # Otherwise it lit up by itself.
                    raise
        await self.wait(lambda: cover.unlocked or lock_picture(self.queue) is not None, WAKE_WAIT)
        if lock_picture(self.queue) is None:
            raise NotReady

    async def wait_for_button(self):
        """Two quick presses of the side button would open Wallet. Check the screen again after this."""
        queue, cover = self.queue, self.cover
        await self.wait(
            lambda: (
                time.monotonic() >= max(queue.last_power + POWER_COOLDOWN, cover.changed_at + DISPLAY_SETTLE)
            ),
            SLEEP_WAIT,
        )

    async def power(self, press, *args):
        self.queue.last_power = time.monotonic()
        await asyncio.wait_for(press(*args), CALL_LIMIT)

    async def protected(self, *, unknown=None):
        """Without a clear answer nothing is typed."""
        value = await protected(self.mirror)
        if value is None:
            value = unknown
        if value is None:
            raise NotReady
        return value

    async def wait(self, done, seconds):
        deadline = time.monotonic() + seconds
        while True:
            self.mirror.ensure_current()
            if done():
                return True
            if time.monotonic() >= deadline:
                return False
            await asyncio.sleep(POLL)

    async def wait_unlocked(self, seconds):
        """Pause, but notice Face ID at once."""
        await self.wait(lambda: self.cover.unlocked, seconds)

    async def press(self, key, *, part=False):
        """Send one key, or return False if the iPhone is no longer protected."""
        # The cover closes a moment after Face ID. A key sent in between could reach an app.
        if not await self.protected():
            return False
        self.ensure_locked()
        if part:
            self.passcode.sent = True
        s = self.mirror.s
        send, service = s._uhs.send_keyboard, s._kb_service_id
        try:
            await asyncio.wait_for(send(service, tuple(key)), CALL_LIMIT)
            await asyncio.sleep(HOLD)
        finally:
            await asyncio.wait_for(send(service, ()), RELEASE_LIMIT)
        await asyncio.sleep(GAP)
        return True

    async def settled_picture(self):
        """Remember the Lock Screen once it stands still."""
        previous = None

        def settled():
            nonlocal previous
            before, previous = previous, lock_picture(self.queue)
            return before is not None and previous is not None and steady(before, previous)

        await self.wait(settled, STEADY_WAIT)
        return previous
