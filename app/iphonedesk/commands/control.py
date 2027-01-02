"""One opt-in command session. Only the engine thread reads frames or drives the phone."""

import asyncio
import base64
import concurrent.futures
import secrets
import threading
import time
from dataclasses import dataclass, field

from av.video.reformatter import VideoReformatter
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage, QTransform

from iphonedesk.commands import local_pipe
from iphonedesk.commands.cli import validate
from iphonedesk.device.link import NotReady, hid
from iphonedesk.device.picture import Picture, fit, scale_rgb

BLOCKED = "Phone unavailable. Check sharing, lock state and the incoming video."
STALE = "Screen changed or view expired. Read the screen again before acting."
BUSY = "Another input is in progress. Check the phone and take a new view."
INTERRUPTED = "Input interrupted. Check the phone before trying again."
VIEW_SECONDS = 45.0
PAIR_SECONDS = 60.0
IDLE_SECONDS = 300.0
# What an automated input copies must not reach the PC. A task in the app also ends its own hold.
TASK_HOLD = 60.0
TOOL_HOLD = 15.0
COPY_SETTLE = 3.0
READ_ONLY = "Screen access only. A new approval in iPhoneDesk is required to control the phone."
UNAUTHORIZED = "Client not approved. Request status and compare the code in iPhoneDesk."
KEYS = {"backspace": 42, "return": 40, "space": 44, "tab": 43}


def fail(message):
    return {"ok": False, "error": message}


def image_data(frame):
    """Use only the authorized video. Do not capture desktop pixels or the iPhone clipboard."""
    video, w, h, turn = frame
    src = video.original if isinstance(video, Picture) else video
    limit = min(1440, max(src.width, src.height))
    rgb = scale_rgb(src, fit(w, h, (limit, limit), 0), VideoReformatter())
    plane = rgb.planes[0]
    image = QImage(memoryview(plane), rgb.width, rgb.height, plane.line_size, QImage.Format.Format_RGB32)
    if turn:
        image = image.transformed(QTransform().rotate(turn))
    buffer = QBuffer()
    if not buffer.open(QIODevice.OpenModeFlag.WriteOnly) or not image.save(buffer, "PNG"):
        raise ValueError
    return image.width(), image.height(), base64.b64encode(bytes(buffer.data())).decode("ascii")


@dataclass(frozen=True, slots=True)
class Pairing:
    peer: local_pipe.Peer
    code: str
    program: str = field(repr=False)


@dataclass(frozen=True, slots=True, eq=False)
class Grant:
    peer: local_pipe.Peer | None  # In-app chat has no pipe peer.
    control: bool
    cover_revision: int | None = None


@dataclass(frozen=True, slots=True)
class View:
    token: str
    epoch: int
    revision: int
    angle: int
    width: int
    height: int
    expires: float
    frame: tuple | None = field(default=None, repr=False, compare=False)

    def point(self, x, y):
        if not (0 <= x < self.width and 0 <= y < self.height):
            raise ValueError
        return hid((x + 0.5) / self.width, (y + 0.5) / self.height, self.angle)


@dataclass(slots=True)
class Input:
    session: object
    permission: object
    view: View
    operation: str
    args: dict
    result: asyncio.Future

    def finish(self, reply):
        if not self.result.done():
            self.result.set_result(reply)

    def cancel(self):
        self.finish(fail(INTERRUPTED))


class Commands:
    def __init__(self, engine, mirror, generation):
        self.engine, self.mirror, self.generation = engine, mirror, generation
        self.guard = threading.RLock()
        self.gate = None
        self.pairing = None
        self.permission = None
        self.deadline = 0.0
        self.activity = ("", 0.0)
        self.listener = None
        self.latest = None
        self.revision = None
        self.epoch = 0
        self.view = None
        self.repeat = None
        self.settle_until = 0.0
        self.acting_until = 0.0

    @property
    def enabled(self):
        # The GUI timer is only for prompt teardown and display. Every request,
        # queued input and gesture checks its own deadline.
        with self.guard:
            if self.listener is None and (self.permission is None or self.permission.peer is not None):
                return False
            stopped = self.listener is not None and self.listener.stop.is_set()
            if stopped or time.monotonic() >= self.deadline or not self.live():
                self.disable()
                return False
            return True

    def enable(self):
        """Invoked only by the user's click in the live control window."""
        with self.guard:
            if self.enabled:
                return self.listener is not None
            if not self.live():
                return False
            gate = object()
            try:
                listener = local_pipe.Listener(lambda peer, body: self.dispatch(gate, peer, body))
                self.gate = gate
                self.listener = listener
                self.deadline = time.monotonic() + PAIR_SECONDS
                if not self.live():
                    self.disable()
                    listener.pipe.Close()
                    return False
                listener.start()
            except Exception:  # noqa: BLE001 - an IPC failure must leave sharing usable
                self.disable()
                return False
            return True

    def _unlocked_revision(self):
        cover = getattr(self.mirror, "cover", None)
        if cover is None or cover.visible is not False or not cover.awake or cover.standby:
            return None
        return cover.revision

    @property
    def acting(self):
        """Whether an AI task or a local tool has just used the iPhone. Auto-copy waits meanwhile."""
        return time.monotonic() < self.acting_until

    def _hold_copies(self, token):
        with self.guard:
            hold = TASK_HOLD if token.peer is None else TOOL_HOLD
            self.acting_until = time.monotonic() + hold
            self.engine.refresh_receiving(hold)

    def release_copies(self):
        """The task is over. The iPhone may still finish a copy that its last tap started."""
        with self.guard:
            if self.acting and self.engine.control is self:
                self.engine.refresh_receiving(COPY_SETTLE)
            self.acting_until = 0.0

    def _set_permission(self, grant):
        if repeat := self.repeat:
            repeat.stopped = True
        self.permission = grant
        self.release_copies()

    def _replace_chat(self, control, revision):
        # A different identity invalidates queued input and in-flight screen replies.
        self.view = None
        self.activity = ("", 0.0)
        self._set_permission(Grant(None, control, revision))
        return self.permission

    def grant_chat(self, previous, *, control):
        """Only the owner can replace an active in-app grant. Never open a pipe for chat."""
        with self.guard:
            if self.enabled and (self.listener is not None or self.permission is not previous):
                return None
            if not self.live() or self.engine.minimized or type(control) is not bool:
                return None
            self.deadline = time.monotonic() + IDLE_SECONDS
            return self._replace_chat(control, self._unlocked_revision())

    def extend_chat(self, token):
        with self.guard:
            if self.permitted(token) and token.peer is None:
                self.deadline = time.monotonic() + IDLE_SECONDS

    def transfer_chat(self, previous):
        """Rotate an owned, live chat grant without renewing its idle deadline."""
        with self.guard:
            if (
                self.listener is not None
                or not self.permitted(previous)
                or previous.peer is not None
                or self.engine.minimized
                or previous.cover_revision is None
                or previous.cover_revision != self._unlocked_revision()
            ):
                return None
            return self._replace_chat(previous.control, previous.cover_revision)

    def approve(self, pairing, *, control):
        """Approve only the exact request the user inspected, once, in this share."""
        with self.guard:
            if (
                not self.enabled
                or pairing is None
                or pairing is not self.pairing
                or type(control) is not bool
            ):
                return False
            self._set_permission(Grant(pairing.peer, control))
            self.pairing = None
            self.deadline = time.monotonic() + IDLE_SECONDS
            return True

    def disable(self):
        with self.guard:
            self.gate = self.pairing = self.view = None
            self._set_permission(None)
            self.deadline = 0.0
            self.activity = ("", 0.0)
            listener, self.listener = self.listener, None
            if listener is not None:
                listener.close()

    def close(self):
        self.disable()
        self.latest = None

    def live(self):
        e = self.engine
        return bool(
            e.control is self
            and e.current(self.generation)
            and e.running
            and not e.paused
            and not e.view_only
            and not self.mirror.view_only
            and not self.mirror.closed
        )

    def permitted(self, token):
        with self.guard:
            return token is not None and token is self.permission and self.enabled

    def record(self, token, op):
        with self.guard:
            if not self.permitted(token):
                return False
            now = time.monotonic()
            self.activity = (op, now + 2.0)
            # Reading the screen is activity for an in-app task. An external
            # client may only extend its grant with a successful input.
            if token.peer is None or (op != "screen" and token.control):
                self.deadline = now + IDLE_SECONDS
            return True

    def ready(self, token):
        m, e = self.mirror, self.engine
        return bool(
            self.permitted(token)
            and self.latest is not None
            and e.frame_time
            and m.cover.visible is False
            and m.cover.awake
            and not m.cover.standby
            and self.revision == m.cover.revision
            and not m.s._device_silent
            and not m.s._device_disconnected.is_set()
            and m.s._active_recv_task is not None
            and not m.s._active_recv_task.done()
            and m.q in m.s._subscribers
            and not m.s._subscribers[m.q].needs_key
            and e.can_control(self.generation)
        )

    def changed(self, *, manual=False):
        if manual and self.repeat is not None:
            self.repeat.stopped = True
        self.epoch += 1
        self.view = None

    def observe(self, frame, moving, revision):
        # Keep one reference to the current decoder result.
        reset = self.revision != revision or self.latest is None or self.latest[1:] != frame[1:]
        if reset and self.repeat is not None:
            self.repeat.stopped = True
        if moving or reset:
            self.changed()
        self.latest = frame
        self.revision = revision

    def _pairing_status(self, peer):
        """Called under the permission guard. Rechecking must not extend the deadline."""
        if self.pairing is None:
            program = peer.program()
            if not program or not self.enabled:
                return fail("Cannot identify the requesting program. Check the client and try again.")
            self.pairing = Pairing(peer, f"{secrets.randbelow(1000000):06d}", program)
            self.deadline = time.monotonic() + PAIR_SECONDS
        if not peer.same_client(self.pairing.peer):
            return fail("Another client is waiting. Turn off local commands to start over.")
        return {
            "ok": True,
            "access": False,
            "ready": False,
            "code": self.pairing.code,
            "message": "Show the code to the user. Wait for them to compare it and approve access in the iPhoneDesk menu.",
        }

    def dispatch(self, gate, peer, body):
        """Windows pipe thread. Hand off once and never replay a timed-out input."""
        try:
            op, _ = validate(body)
        except ValueError:
            return fail("Invalid command or arguments.")
        with self.guard:
            if gate is None or gate is not self.gate or not self.enabled:
                return fail(BLOCKED)
            token = self.permission
            if token is None:
                if op != "status":
                    return fail(UNAUTHORIZED)
                return self._pairing_status(peer)
            if not peer.same_client(token.peer):
                return fail(UNAUTHORIZED)
        coro = self.handle(token, body)
        try:
            pending = asyncio.run_coroutine_threadsafe(coro, self.engine.loop)
        except RuntimeError:
            coro.close()
            return fail(BLOCKED)
        try:
            result = pending.result(timeout=8)
            return result if self.permitted(token) else fail(BLOCKED)
        except (concurrent.futures.CancelledError, TimeoutError):
            pending.cancel()
            return fail(INTERRUPTED)
        except Exception:  # noqa: BLE001 - no device data in IPC errors
            return fail(INTERRUPTED)

    async def handle(self, token, body, *, repeat=None):
        if not self.permitted(token):
            return fail(BLOCKED)
        op, args = validate(body, chat=repeat is not None and token.peer is None)
        e = self.engine
        if op == "status":
            return {
                "ok": True,
                "access": True,
                "ready": self.ready(token),
                "minimized": e.minimized,
                "control": token.control,
                "expires_in": max(0, int(self.deadline - time.monotonic())),
            }
        if op != "screen" and not token.control:
            return fail(READ_ONLY)
        if op == "screen":
            await asyncio.sleep(max(0, self.settle_until - time.monotonic()))
        if not self.ready(token):
            return fail(BLOCKED)
        queue = e.inputs
        if queue is None or not queue.active():
            return fail(BLOCKED)
        if queue.busy or self.repeat is not None:
            return fail(BUSY)
        if op == "screen":
            return await self._screen(token, queue)
        view = self.view
        if not view or not secrets.compare_digest(args["view"], view.token) or not self.current(view):
            return fail(STALE)
        self.view = None
        if op == "repeat_tap":
            self.repeat = repeat
            try:
                return await repeat.run(self, token, queue, view, args)
            finally:
                self.repeat = None
        return await self.submit(queue, token, view, op, args)

    async def submit(self, queue, token, view, op, args):
        future = asyncio.get_running_loop().create_future()
        job = Input(self, token, view, op, args, future)
        queue.submit(job)
        return await asyncio.wait_for(future, 7)

    async def _screen(self, token, queue):
        self.view = None
        revision = self.revision
        # An app transition may finish while encoding. Retry a read only,
        # never an input, and never cross a lock or permission change.
        for delay in (0, 0.12, 0.20):
            if delay:
                await asyncio.sleep(delay)
            if not self.ready(token) or revision != self.revision:
                return fail(BLOCKED)
            if queue.busy or self.repeat is not None:
                return fail(BUSY)
            frame, epoch = self.latest, self.epoch
            width, height, png = await asyncio.to_thread(image_data, frame)
            if not self.ready(token) or revision != self.revision:
                return fail(BLOCKED)
            if queue.busy or self.repeat is not None:
                return fail(BUSY)
            if self.epoch == epoch:
                break
        else:
            return fail(STALE)
        with self.guard:
            if not self.record(token, "screen"):
                return fail(BLOCKED)
            reply = {"ok": True, "width": width, "height": height, "png": png, "control": token.control}
            if token.control:
                now = time.monotonic()
                self.view = View(
                    secrets.token_hex(16),
                    epoch,
                    revision,
                    frame[3],
                    width,
                    height,
                    min(self.deadline, now + VIEW_SECONDS),
                    frame if token.peer is None else None,
                )
                reply.update(view=self.view.token, expires_in=int(self.view.expires - now))
            return reply

    def current(self, view):
        # The chat review can inspect freshness while the device worker tears down its frame.
        latest = self.latest
        return (
            view.epoch == self.epoch
            and view.revision == self.revision
            and latest is not None
            and view.angle == latest[3]
            and time.monotonic() < view.expires
        )

    async def perform(self, job, stamp):
        """Run on the same single input consumer as the mouse and IME."""
        m = self.mirror
        previous = m.input_valid
        view = job.view
        # A drag or double Home press changes its own screen. Other actions,
        # including text waiting on the pasteboard, still require the same view.
        switching = False

        def valid():
            return (
                not job.result.done()
                and (
                    self.repeat is None
                    or (not self.repeat.stopped and (m.point is not None or view.frame is self.latest))
                )
                and self.ready(job.permission)
                and job.permission.control
                and view.revision == self.revision
                and self.latest[3] == view.angle
                and (switching or m.point is not None or self.current(view))
            )

        if not valid() or m.point is not None or time.monotonic() - stamp > 0.8:
            job.finish(fail(STALE))
            return
        m.input_valid = valid
        try:
            async with asyncio.timeout(6):
                await m.prepare_input("typing" if job.operation == "type" else "down")
                if not valid() or time.monotonic() - stamp > 1.8:
                    job.finish(fail(STALE))
                    return
                switching = job.operation == "button" and job.args["button"] == "switcher"
                self._hold_copies(job.permission)
                await self.apply(job.operation, job.args, view)
            if not self.record(job.permission, job.operation):
                job.cancel()
                return
            self.settle_until = time.monotonic() + 0.18
            job.finish(
                {"ok": True, "sent": job.operation, "message": "Read the screen to confirm the result."}
            )
        except ValueError:
            job.finish(fail("Invalid coordinates or input. Read the screen again."))
        except NotReady:
            job.finish(fail(BLOCKED))
        except Exception:  # noqa: BLE001 - do not replay or reset a possibly delivered action
            m.need_refresh = True
            job.cancel()
        finally:
            m.input_valid = previous
            self.changed()
            job.cancel()

    async def apply(self, op, args, view):
        m = self.mirror
        if op == "type":
            await m.transfer(args["text"], restore=True, typing=True)
        elif op == "button":
            key = args["button"]
            if key == "home":
                await m.home()
            elif key == "switcher":
                await m.switcher()
            elif key == "back":
                await self.drag(hid(0.001, 0.48, view.angle), hid(0.76, 0.48, view.angle), 0.29)
            else:
                await m.key(KEYS[key])
        elif op in ("tap", "swipe"):
            start = view.point(args["x"], args["y"])
            if op == "tap":
                await self.drag(start, start, 0.055)
            else:
                await self.drag(start, view.point(args["to_x"], args["to_y"]), args.get("ms", 300) / 1000)
        else:
            raise ValueError

    async def drag(self, start, end, duration):
        m = self.mirror
        try:
            await m.touch(start)
            if start == end:
                await asyncio.sleep(duration)
            else:
                steps = max(6, round(duration * 55))
                for i in range(1, steps + 1):
                    await asyncio.sleep(duration / steps)
                    m.ensure_current()
                    point = tuple(round(a + (b - a) * i / steps) for a, b in zip(start, end, strict=True))
                    await m.touch(point)
        finally:
            if m.point is not None:
                async with asyncio.timeout(0.5):
                    await m.touch(m.point, False)
