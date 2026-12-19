"""One input queue per shared screen, consumed only by the connection worker."""

import asyncio
import time
from collections import deque

from iphonedesk.device.link import SIDE_BUTTONS, TRANSPORT_ERRORS, LinkLost, NotReady

MAX_PENDING = 64
TRANSFER_ACTIONS = ("typing", "copy", "paste", "clipboard")
INPUT_TTL = 1.8
STALE_FRAME = "화면 수신이 늦어 입력을 취소했습니다. 화면이 움직이면 다시 시도하세요."
STALE_INPUT = "입력이 지연되어 취소했습니다. 다시 시도해 주세요."
RESET_QUEUE = "입력 연결이 바뀌어 대기 중인 동작을 취소했습니다."


class InputQueue:
    def __init__(self, engine, mirror, generation):
        self.engine = engine
        self.mirror = mirror
        self.generation = generation
        self.pending = deque()
        self.available = asyncio.Event()
        self.processing = False
        self.down_at = 0.0

    def active(self):
        e = self.engine
        return e.inputs is self and e.current(self.generation) and e.running and not e.view_only

    @property
    def busy(self):
        return self.processing or bool(self.pending) or self.mirror.point is not None

    def result(self, action, ok, message):
        if self.active():
            self.engine.input_result.emit(self.generation, action, ok, message)

    def submit(self, job):
        """Local commands share the queue but carry their own permission and frame checks."""
        if not self.active() or self.busy:
            job.cancel()
            return
        self.pending.append(("command", (job,), time.monotonic()))
        self.available.set()

    def enqueue(self, action, args, stamp):
        if not self.active():
            return
        if self.engine.minimized or stamp <= self.engine.input_cutoff:
            if action in TRANSFER_ACTIONS:
                self.result(action, False, RESET_QUEUE)
            return
        if self.engine.control is not None:
            self.engine.control.changed()
        if action in ("move", "scroll") and self.pending and self.pending[-1][0] == action:
            self.pending.pop()
        if len(self.pending) >= MAX_PENDING:
            # A reset releases any half-finished gesture. Never replay the backlog.
            self.discard()
            self.pending.append(("reset", (), stamp))
            if action not in ("reset", "up"):
                self.result(action, False, "입력 대기열이 가득 차서 취소했습니다.")
        else:
            self.pending.append((action, args, stamp))
        self.available.set()

    def discard(self, *, keep_commands=False):
        for _ in range(len(self.pending)):
            item = self.pending.popleft()
            action, args, _stamp = item
            if action == "command":
                if keep_commands:
                    self.pending.append(item)
                else:
                    args[0].cancel()
            elif action in TRANSFER_ACTIONS:
                self.result(action, False, RESET_QUEUE)

    def suspend(self, *, keep_commands=True):
        if self.active():
            self.discard(keep_commands=keep_commands)
            # Release the last contact, even on an immediate restore.
            self.pending.appendleft(("release", (), 0.0))
            self.available.set()

    def _accept(self, action, stamp, late):
        if action in ("up", "release"):
            return True
        if self.engine.minimized or stamp <= self.engine.input_cutoff:
            if action in TRANSFER_ACTIONS:
                self.result(action, False, RESET_QUEUE)
            return False
        if action != "reset" and (late or not self.engine.can_control(self.generation, stamp)):
            self.result(action, False, STALE_INPUT if late else STALE_FRAME)
            return False
        return True

    async def _prepare(self, action, stamp):
        """Recheck the session and deadline after waiting for the device."""
        if action in ("move", "up", "release", "keyboard", "reset"):
            return
        m = self.mirror
        if action == "down" and m.point is not None:
            # A lost Windows mouse-up must not turn the next tap into a drag.
            await m.touch(m.point, False)
            if not self.active():
                raise NotReady(RESET_QUEUE)
        await m.prepare_input(action)
        if not self.active() or self.engine.minimized or stamp <= self.engine.input_cutoff:
            raise NotReady(RESET_QUEUE)
        if not self.engine.can_control(self.generation, stamp):
            raise NotReady(STALE_FRAME)
        if time.monotonic() - stamp > INPUT_TTL:
            raise NotReady(STALE_INPUT)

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

    async def _touch(self, action, args, stamp, late):
        m = self.mirror
        if action == "down":
            await m.touch(*args)
            self.down_at = time.monotonic()
        elif action == "move" and m.point is not None:
            await m.touch(*args)
        elif action in ("up", "release") and m.point is not None:
            if (
                action == "up"
                and not late
                and self.engine.can_control(self.generation, stamp)
                and m.point != args[0]
            ):
                await m.touch(*args)
            await asyncio.sleep(max(0, 0.055 + self.down_at - time.monotonic()))
            await m.touch(m.point, False)

    async def _send(self, action, args, stamp, late):
        m = self.mirror
        if action in ("down", "move", "up", "release"):
            await self._touch(action, args, stamp, late)
        elif action == "key":
            await m.key(*args)
        elif action == "notifications" or (action in ("home", "switcher") and m.cover.visible):
            # Home and the switcher only dismiss Notification Center.
            if m.point is None:
                await m.swipe_cover(opening=not m.cover.visible)
        elif action == "home":
            await m.home()
        elif action == "switcher" and m.point is None:
            await m.switcher()
        elif action in ("scroll", "gesture") and m.point is None:
            await m.gesture(*args, kind=action)
        elif action in SIDE_BUTTONS and m.point is None:
            await m.button(action)
        elif action in TRANSFER_ACTIONS:
            await self._transfer(action, args[0])
        elif action in ("keyboard", "reset"):
            await m.reset_input()
            message = (
                "가상 키보드를 분리했습니다."
                if action == "keyboard"
                else "터치와 키보드를 다시 연결했습니다."
            )
            self.result(action, True, message)

    async def _recover(self, action, exc):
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
        self.result(action, False, "입력을 다시 연결했습니다. 방금 한 동작을 다시 시도해 주세요.")

    async def _manual(self, action, args, stamp):
        late = time.monotonic() - stamp > INPUT_TTL
        if not self._accept(action, stamp, late):
            return
        m = self.mirror
        # A minimize/restore must still invalidate the pending operation after I/O.
        m.input_valid = lambda: self.active() and self.engine.can_control(self.generation, stamp)
        try:
            async with asyncio.timeout(15 if action in ("copy", "clipboard") else 6):
                await self._prepare(action, stamp)
                await self._send(action, args, stamp, late)
        except NotReady as exc:
            if action in ("up", "move", "down") and m.point is not None:
                await asyncio.wait_for(m.touch(m.point, False), 0.5)
            self.result(action, False, str(exc))
        except Exception as exc:  # noqa: BLE001 - isolate service failures without logging payloads
            await self._recover(action, exc)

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
                    if action == "command":
                        job = args[0]
                        if self.engine.control is job.session:
                            await job.session.perform(job, stamp)
                        else:
                            job.cancel()
                    else:
                        await self._manual(action, args, stamp)
                finally:
                    self.processing = False
        finally:
            self.discard()
