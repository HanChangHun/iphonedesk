"""One input queue per shared screen, consumed only by the connection worker."""

import asyncio
import time
from collections import deque

from iphonedesk.device.profile import NotReady

MAX_PENDING = 64
TRANSFER_ACTIONS = ("typing", "copy", "paste", "clipboard")
INPUT_TTL = 1.8
STILL_TTL = 2.4  # How long a still picture counts after the iPhone last confirmed it.
POWER_COOLDOWN = 2.0
DRAG_INTERVAL = 1 / 60
TOP_EDGE = 0.08  # The status bar, where Notification Center is pulled down.
UNLOCK_PRIME_DELAY = 0.45
SILENT_DROP_GAP = 0.35
SILENT_DROP_WINDOW = 10.0
SILENT_DROP_THRESHOLD = 2
AUTO_RECOVER_COOLDOWN = 8.0
STALE_FRAME = "입력을 취소했습니다. 영상이 다시 움직이면 시도하세요."
STALE_INPUT = "입력이 지연되어 취소했습니다. 다시 시도해 주세요."
RESET_QUEUE = "입력 연결이 바뀌어 대기 중인 동작을 취소했습니다."
RESET_OK = "터치와 키보드를 다시 연결했습니다."


def is_drag(start, end):
    # 1/64 of either HID axis. Small motions still pass through unchanged.
    return max(abs(start[0] - end[0]), abs(start[1] - end[1])) >= 1024


class InputQueue:
    def __init__(self, engine, mirror, generation):
        self.engine = engine
        self.mirror = mirror
        self.generation = generation
        self.pending = deque()
        self.available = asyncio.Event()
        self.processing = False
        self.down_at = 0.0
        self.queued_origin = self.contact_origin = None
        self.cover_contact = None
        self.pull = None  # The screen on which a drag began at its top edge. See _pulling.
        self.move_after = 0.0
        self.last_power = float("-inf")
        self._unlock_handle = None
        self.passcode_left = False
        # A small copy of the open passcode screen, and the task that looks for it after a swipe.
        self.passcode_screen = self._passcode_watch = self._before_swipe = None
        # The cover on which it is open, as far as we know. Any new swipe may close it.
        self.passcode_revision = None
        self._touch_handle = None
        self._last_auto_recover = float("-inf")
        self.clear_touch_history()

    def _cancel_touch_check(self):
        if self._touch_handle is not None:
            self._touch_handle.cancel()
            self._touch_handle = None

    def clear_touch_history(self):
        self._cancel_touch_check()
        self._touch_screen = None
        self._burst_start = None
        self._unresponsive_touches = 0

    def _unlocked(self):
        return self.mirror.cover.unlocked

    def _cancel_unlock_prime(self):
        if self._unlock_handle is not None:
            self._unlock_handle.cancel()
            self._unlock_handle = None

    def schedule_unlock_prime(self):
        # An unlocked iPhone has no old digits.
        self.passcode_left = False
        if not self.active() or self.engine.loop is None:
            return
        self._cancel_unlock_prime()
        self._unlock_handle = self.engine.loop.call_later(UNLOCK_PRIME_DELAY, self._enqueue_unlock_prime)

    def _enqueue_unlock_prime(self):
        self._unlock_handle = None
        if (
            self.active()
            and not self.busy
            and self._unlocked()
            and (self.mirror.need_refresh or self.mirror.cover.slept)
        ):
            self.mirror.need_refresh = True
            self._enqueue_prime()

    def active(self):
        e = self.engine
        return e.inputs is self and e.current(self.generation) and e.running and not e.view_only

    @property
    def busy(self):
        return self.processing or bool(self.pending) or self.mirror.point is not None

    def result(self, action, ok, message):
        if self.active():
            self.engine.input_result.emit(self.generation, action, ok, message)

    def first_frame(self):
        # Start while the UI paints. Only this queue may reset HID or send input.
        if self.active() and not self.busy and self.mirror.need_refresh:
            self._enqueue_prime()

    def _enqueue_prime(self):
        self.pending.append(("prime", (), time.monotonic()))
        self.available.set()

    async def _prime(self, stamp, *, notify=False):
        self.clear_touch_history()
        if not self.engine.can_control(self.generation, stamp):
            return
        if self.pending and self.pending[0][0] in ("reset", "keyboard"):
            return
        revision = self.mirror.cover.revision
        try:
            await self.mirror.reset_input()
        except Exception:  # noqa: BLE001 - let the first real action retry without dropping it
            self.mirror.need_refresh = True
            return
        if not self.engine.can_control(self.generation, stamp):
            self.mirror.need_refresh = True
            return
        if revision == self.mirror.cover.revision and self._unlocked():
            self.mirror.cover.slept = False
        if self.pending and self.pending[0][0] == "reset":
            # F5 arrived during the same reset, with no intervening input.
            self.pending.popleft()
            notify = True
        if notify:
            self.result("reset", True, RESET_OK)

    def submit(self, job):
        """Local commands share the queue but carry their own permission and frame checks."""
        if not self.active() or self.busy:
            job.cancel()
            return
        self.pending.append(("command", (job,), time.monotonic()))
        self.available.set()

    def unlock(self, passcode):
        """The only entry for this action. `enqueue` refuses it, so no other input can start it."""
        if not self.active() or self.engine.minimized:
            self._drop(passcode)
            return
        self.pending.append(("unlock", (passcode,), time.monotonic()))
        self.available.set()

    def _drop(self, passcode):
        passcode.wipe()
        self.engine.unlock_changed.emit(passcode, "stopped")

    def enqueue(self, action, args, stamp):
        if not self.active() or action == "unlock":
            return
        if self.engine.minimized or stamp <= self.engine.input_cutoff:
            if action in TRANSFER_ACTIONS:
                self.result(action, False, RESET_QUEUE)
            return
        if self.engine.control is not None:
            self.engine.control.changed(manual=True)
        # A new frame may arrive while an earlier action waits for HID. Never let it
        # authorize a press, key or transfer made while the picture was stale.
        needs_picture = action not in ("move", "up", "release", "reset", "keyboard", "wake")
        if needs_picture and not self.engine.can_control(self.generation, stamp):
            self.result(action, False, STALE_FRAME)
            if action != "down":
                return
            # A lost mouse-up must not let later moves continue the previous contact.
            self.queued_origin = None
            action, args = "release", ()  # Keep the timestamp for a possible overflow reset.
        if action == "down":
            self.queued_origin = args[0]
        if action in ("move", "scroll") and self.pending and self.pending[-1][0] == action:
            # Keep at most one waypoint before coalescing subsequent moves. A
            # drag back to the press location must not collapse into a click.
            if (
                action == "move"
                and self.queued_origin is not None
                and is_drag(self.queued_origin, self.pending[-1][1][0])
            ):
                self.queued_origin = None
            else:
                self.pending.pop()
        if len(self.pending) >= MAX_PENDING:
            # A reset releases any half-finished gesture. Never replay the backlog.
            self.discard()
            self.pending.append(("reset", (), stamp))
            if action not in ("reset", "up", "release"):
                self.result(action, False, "입력 대기열이 가득 차서 취소했습니다.")
        else:
            self.pending.append((action, args, stamp))
        self.available.set()

    def discard(self):
        self.clear_touch_history()
        self.queued_origin = None
        while self.pending:
            action, args, _stamp = self.pending.popleft()
            if action == "command":
                args[0].cancel()
            elif action == "unlock":
                self._drop(args[0])
            elif action in TRANSFER_ACTIONS:
                self.result(action, False, RESET_QUEUE)

    def suspend(self):
        self._cancel_unlock_prime()
        if self.active():
            self.discard()
            # Release the last contact, even on an immediate restore.
            self.pending.appendleft(("release", (), 0.0))
            self.available.set()

    def _from_top(self, point):
        from iphonedesk.device.link import panel_point

        cover, rotation = self.mirror.cover, self.mirror.s._display_rotation
        x, y = point
        # Without a display state, a lock would look the same as Notification Center.
        if (
            self._unlocked()
            and cover.wake_confirmed
            and panel_point(x / 65535, y / 65535, -rotation)[1] <= TOP_EDGE
        ):
            return cover.breaks, rotation
        return None

    def _pulling(self):
        """Whether the finger may stay down although the screen changes.

        iOS reports Notification Center as a cover as soon as it starts to move. Letting go then
        would close it again. A screen that locks, turns off or rotates ends the pull for good.
        """
        m = self.mirror
        return m.cover.from_app and self.pull == (m.cover.breaks, m.s._display_rotation)

    def _can_control(self, action, stamp):
        dragging = action in ("move", "up")
        return self.engine.can_control(
            self.generation, stamp, dragging=dragging, pulling=dragging and self._pulling()
        )

    def _accept(self, action, stamp, late):
        if action in ("up", "release"):
            return True
        if self.engine.minimized or stamp <= self.engine.input_cutoff:
            if action in TRANSFER_ACTIONS:
                self.result(action, False, RESET_QUEUE)
            return False
        if action != "reset" and (late or not self._can_control(action, stamp)):
            self.result(action, False, STALE_INPUT if late else STALE_FRAME)
            return False
        return True

    def _same_screen(self):
        m = self.mirror
        return self._unlocked() and self._touch_screen == (m.cover.revision, m.s._display_rotation)

    def _watch_click(self):
        now = time.monotonic()
        # Count a double-click once. A longer run of fast clicks must still
        # get a chance to recover even if no two presses are far apart.
        if self._burst_start is None:
            self._burst_start = now
        if self.engine.loop is not None and now - self._last_auto_recover >= AUTO_RECOVER_COOLDOWN:
            self._touch_handle = self.engine.loop.call_later(SILENT_DROP_GAP, self._enqueue_touch_check)

    def _enqueue_touch_check(self):
        self._touch_handle = None
        if self.active() and not self.busy and self._same_screen():
            self.pending.append(("check_touch", (), self._burst_start))
            self.available.set()

    async def _check_touch(self, stamp):
        """Check an unanswered click on the same worker as all other HID operations."""

        def current():
            return (
                self.active()
                and self._burst_start == stamp
                and self._same_screen()
                and self.engine.can_control(self.generation, stamp)
            )

        if not current() or self.pending:
            return
        # A single click on empty space is normal. After repeated misses even
        # a registered service may be silently dropping reports.
        repeated = self._unresponsive_touches + 1 >= SILENT_DROP_THRESHOLD
        if not repeated and await self.mirror.input_connected():
            return
        if current():
            self._last_auto_recover = time.monotonic()
            await self._prime(stamp, notify=True)

    def _check_touch_response(self, stamp):
        # A new press may reach the worker before the idle check gets to run.
        self._cancel_touch_check()
        if self._burst_start is None:
            return
        elapsed = stamp - self._burst_start
        if not self._same_screen() or elapsed > SILENT_DROP_WINDOW:
            self.clear_touch_history()
        elif elapsed >= SILENT_DROP_GAP:
            self._burst_start = None
            self._unresponsive_touches += 1
            if (
                self._unresponsive_touches >= SILENT_DROP_THRESHOLD
                and stamp - self._last_auto_recover >= AUTO_RECOVER_COOLDOWN
            ):
                self.mirror.need_refresh = True
                self._last_auto_recover = stamp
                self.clear_touch_history()

    async def _prepare(self, action, stamp):
        """Recheck the session and deadline after waiting for the device."""
        if action in ("move", "up", "release", "keyboard", "reset"):
            return
        m = self.mirror
        if action == "down" and m.point is not None:
            # A lost Windows mouse-up must not turn the next tap into a drag.
            self.clear_touch_history()
            await m.touch(m.point, False)
            if not self.active():
                raise NotReady(RESET_QUEUE)
        if action == "down" and self.cover_contact is not None:
            # Commands use prepare_input("down") directly and never get this exception.
            action = "cover_touch"
        elif action in ("home", "switcher") and m.cover.visible:
            # Request the normal swipe to authenticate. iOS decides whether to open. There is no app
            # switcher over the Lock Screen, and `_send` swipes up for both.
            action = "cover_home"
        if action == "down" and self._unlocked():
            if m.need_refresh or m.cover.slept:
                self.clear_touch_history()
            else:
                self._check_touch_response(stamp)
        mode = await m.prepare_input(action)
        if not self.active() or self.engine.minimized or stamp <= self.engine.input_cutoff:
            raise NotReady(RESET_QUEUE)
        # A queued dismissal must not become a Home press or reopen the
        # panel if it disappeared while another input or HID setup ran.
        if stamp < m.cover.changed_at:
            raise NotReady("화면이 바뀌었습니다. 다시 시도해 주세요.")
        if not self.engine.can_control(self.generation, stamp):
            raise NotReady(STALE_FRAME)
        if time.monotonic() - stamp > INPUT_TTL:
            raise NotReady(STALE_INPUT)
        return mode

    async def _transfer(self, action, payload):
        if action == "typing":
            await self.mirror.transfer(payload, restore=True, typing=True)
            message = ""
        elif action == "paste":
            await self.mirror.paste(payload)
            message = "텍스트 붙여넣기 키를 보냈습니다."
        else:
            await self.mirror.transfer(payload, paste=action == "clipboard")
            message = (
                "iPhone에 이미지 복사 완료" if isinstance(payload, bytes) else "iPhone에 텍스트 복사 완료"
            )
            if action == "clipboard":
                message += "  ·  붙여넣기 키 전송"
        self.result(action, True, message)

    async def _move(self, point, stamp):
        m = self.mirror
        first = self.contact_origin is not None and is_drag(self.contact_origin, point)
        if first and is_drag(m.point, point):
            # Qt can deliver only a press and a release. Space the first
            # samples on the same contact instead of jumping at lift-off.
            midpoint = tuple((a + b) // 2 for a, b in zip(m.point, point, strict=True))
            await self._sample(midpoint, stamp, self.down_at + DRAG_INTERVAL)
            self.move_after = time.monotonic() + DRAG_INTERVAL
        await self._sample(point, stamp, self.move_after)
        if first:
            self.contact_origin = None
            self.move_after = time.monotonic() + DRAG_INTERVAL

    async def _sample(self, point, stamp, earliest):
        delay = earliest - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)
        if time.monotonic() - stamp > INPUT_TTL:
            raise NotReady(STALE_INPUT)
        # Mirror.touch rechecks the session, frame and cover after each wait.
        await self.mirror.touch(point)

    async def _touch(self, action, args, stamp, late):
        m = self.mirror
        if action == "down":
            self._touch_screen = (m.cover.revision, m.s._display_rotation) if self._unlocked() else None
            await m.touch(*args)
            self.down_at = time.monotonic()
            self.contact_origin = m.point
            self.move_after = 0.0
        elif action == "move" and m.point is not None:
            await self._move(args[0], stamp)
        elif action in ("up", "release") and m.point is not None:
            if action == "up" and not late and self._can_control(action, stamp) and m.point != args[0]:
                await self._move(args[0], stamp)
            release_at = max(self.down_at + 0.055, self.move_after)
            await asyncio.sleep(max(0, release_at - time.monotonic()))
            await m.touch(m.point, False)
            if (
                action == "up"
                and not late
                and self.contact_origin is not None
                and self._same_screen()
                and self.engine.can_control(self.generation, stamp)
            ):
                self._watch_click()
            else:
                self.clear_touch_history()

    async def _send(self, action, args, stamp, late):
        from iphonedesk.device.link import COVER_BUTTONS, SIDE_BUTTONS

        m = self.mirror
        if action in ("down", "move", "up", "release"):
            await self._touch(action, args, stamp, late)
        elif action == "key":
            await m.key(*args)
        elif action == "control_center" and m.point is None:
            await m.swipe_cover(opening=True, control_center=True)
        elif action == "notifications" or (action in COVER_BUTTONS and m.cover.visible):
            # A manual Home swipe can also bring up the iPhone's own authentication UI.
            if m.point is None:
                opening = not m.cover.visible
                plain = None if opening else self._lock_picture()
                await m.swipe_cover(opening=opening)
                self._watch_passcode(plain)
        elif action == "home":
            await m.home()
        elif action == "switcher" and m.point is None:
            await m.switcher()
        elif action in ("scroll", "gesture") and m.point is None:
            await m.gesture(*args, kind=action)
        elif action in SIDE_BUTTONS and m.point is None:
            if action == "lock":
                self.last_power = time.monotonic()
            await m.button(action)
        elif action in TRANSFER_ACTIONS:
            await self._transfer(action, args[0])
        elif action in ("keyboard", "reset"):
            self.clear_touch_history()
            await m.reset_input()
            message = "가상 키보드를 분리했습니다." if action == "keyboard" else RESET_OK
            self.result(action, True, message)

    async def _recover(self, action, exc):
        from iphonedesk.device.link import TRANSPORT_ERRORS, LinkLost

        if not self.active():
            return
        if action in TRANSFER_ACTIONS:
            self.mirror.need_refresh = True
            self.result(action, False, "전송 결과를 확인하지 못했습니다. (" + type(exc).__name__ + ")")
            return
        self.discard()
        try:
            await asyncio.wait_for(self.mirror.reset_input(), 4.5)
            self.discard()
        except TRANSPORT_ERRORS as lost:
            # A cable can disappear during a gesture, before the video timeout.
            raise LinkLost("iPhone 연결이 끊겼습니다.") from lost
        except Exception:  # noqa: BLE001 - the stream must close if reattachment fails
            raise NotReady("입력 연결이 중단되었습니다. 화면 공유를 다시 시작해 주세요.") from exc
        self.result(action, False, "입력을 다시 연결했습니다. 동작을 한 번 더 해 주세요.")

    async def _wake(self, stamp):
        """A sleeping display has no current picture. Only an explicit wake may proceed."""
        from iphonedesk.device.link import WAKE_FAILED

        m, e = self.mirror, self.engine

        def valid():
            return (
                self.active()
                and not e.minimized
                and m.cover.can_check_wake
                and stamp > e.input_cutoff
                and stamp >= m.cover.changed_at
                and time.monotonic() - stamp <= INPUT_TTL
            )

        if m.point is not None or not valid() or stamp - self.last_power < POWER_COOLDOWN:
            return
        self.last_power = time.monotonic()
        m.input_valid = valid
        m.input_revision = m.cover.revision
        try:
            async with asyncio.timeout(INPUT_TTL):
                await m.wake()
        except Exception:  # noqa: BLE001 - never reattach or replay a power toggle
            self.result("wake", False, WAKE_FAILED)
        else:
            self.result("wake", True, "iPhone에 화면 깨우기를 요청했습니다.")
        finally:
            m.input_valid = None
            m.input_revision = None

    async def _manual(self, action, args, stamp):
        if action == "wake":
            await self._wake(stamp)
            return
        if action == "lock" and stamp - self.last_power < POWER_COOLDOWN:
            return
        late = time.monotonic() - stamp > INPUT_TTL
        m = self.mirror
        if action == "down":
            self.pull = None
        if not self._accept(action, stamp, late):
            if action == "down" and m.point is not None:
                # The last mouse-up was lost. Its finger must not follow this press.
                self.pending.appendleft(("release", (), 0.0))
            return
        if action == "down":
            self.pull = self._from_top(args[0])
            self.cover_contact = (m.cover.revision, m.s._display_rotation) if m.cover.visible else None

        def valid():
            if action == "lock" and time.monotonic() - stamp > INPUT_TTL:
                return False
            # Keep the initial screen throughout a drag, even if another input
            # refreshes the mirror's revision while the left button is held.
            if (
                action in ("down", "move", "up")
                and self.cover_contact is not None
                and self.cover_contact != (m.cover.revision, m.s._display_rotation)
            ):
                return False
            if action in ("move", "up") and self.pull is not None and not self._pulling():
                return False
            return self.active() and self._can_control(action, stamp)

        m.input_valid = valid
        try:
            async with asyncio.timeout(15 if action in ("copy", "clipboard") else 6):
                wheel = action == "scroll" and m.cover.visible and len(args[0]) == 1
                mode = await self._prepare("cover_scroll" if wheel else action, stamp)
                if wheel and mode == "browse":
                    await m.browse_cover(args[0][0])
                else:
                    await self._send(action, args, stamp, late)
                    if action == "down" and self.pull is not None:
                        m.input_revision = None  # valid() decides for the rest of this drag.
        except NotReady as exc:
            self.clear_touch_history()
            if action in ("up", "move", "down") and m.point is not None:
                try:
                    await asyncio.wait_for(m.touch(m.point, False), 0.5)
                except Exception as failed:  # noqa: BLE001 - a lost phone must reach the same recovery
                    await self._recover(action, failed)
                    return
            self.result(action, False, str(exc))
        except Exception as exc:  # noqa: BLE001 - isolate service failures without logging payloads
            await self._recover(action, exc)

    async def _unlock(self, passcode):
        from iphonedesk.unlock import Unlock

        self._watch_passcode(None)
        await Unlock(self, passcode).run()

    def _lock_picture(self):
        from iphonedesk.unlock import lock_picture

        return lock_picture(self) if self.mirror.cover.can_unlock else None

    def found_passcode_screen(self, picture):
        self.passcode_screen, self.passcode_revision = picture, self.mirror.cover.revision

    def _watch_passcode(self, before):
        """Look for the passcode screen after a swipe up. None only ends the search."""
        from iphonedesk.unlock import opened, watch

        if before is not None:
            self.passcode_revision = None
        running, self._passcode_watch = self._passcode_watch, None
        if running is not None and not running.done():
            running.cancel()
            if before is not None and opened(self._before_swipe, before):
                # The first swipe has already opened it. Compare with the Lock Screen before both.
                before = self._before_swipe
        self._before_swipe = before
        if before is not None:
            self._passcode_watch = asyncio.create_task(watch(self, before))

    async def run(self):
        try:
            while self.engine.current(self.generation) and not self.engine.view_only:
                await self.available.wait()
                if not self.active():
                    return
                if not self.pending:
                    self.available.clear()
                    continue
                action, args, stamp = self.pending.popleft()
                self.processing = True
                try:
                    if action not in ("down", "move", "up", "check_touch"):
                        self.clear_touch_history()
                    if action == "prime":
                        await self._prime(stamp)
                    elif action == "check_touch":
                        await self._check_touch(stamp)
                    elif action == "command":
                        job = args[0]
                        if self.engine.control is job.session:
                            await job.session.perform(job, stamp)
                        else:
                            job.cancel()
                    elif action == "unlock":
                        await self._unlock(*args)
                    else:
                        await self._manual(action, args, stamp)
                finally:
                    self.processing = False
        finally:
            self._cancel_unlock_prime()
            self._watch_passcode(None)
            self.discard()
