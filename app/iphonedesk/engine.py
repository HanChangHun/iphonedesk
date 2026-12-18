"""One worker owns the RSD tunnel and serializes the user's input."""

import asyncio
import contextlib
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

import av
from pymobiledevice3.exceptions import PyMobileDevice3Exception
from pymobiledevice3.remote.core_device.display_service import is_media_in_use_error
from pymobiledevice3.services.power_assertion import PowerAssertionService
from PySide6.QtCore import QObject, Signal

from iphonedesk.commands.control import Commands
from iphonedesk.connection import ConnectionAttempt
from iphonedesk.device import wireless
from iphonedesk.device.clipboard import Receiver
from iphonedesk.device.link import VIDEO_QUEUE_SIZE, Mirror, NotReady
from iphonedesk.device.picture import DetailRefresh, Render

READY = "연결할 iPhone을 선택하세요."
STOP_UNCONFIRMED = "iPhone의 공유 종료를 확인하지 못했습니다. 기기 허브에서 확인해 주세요."
MAX_PENDING = 64
TRANSFER_ACTIONS = ("typing", "copy", "paste", "clipboard")
INPUT_TTL = 1.8
REFRESH_LEAD = 0.6
MIN_REFRESH_INTERVAL = 1.0
STALE_FRAME = "화면 수신이 늦어 입력을 취소했습니다. 화면이 움직이면 다시 시도하세요."
STALE_INPUT = "입력이 지연되어 취소했습니다. 다시 시도해 주세요."
RESET_QUEUE = "입력 연결이 바뀌어 대기 중인 동작을 취소했습니다."


def status_for(e, transport="usb"):
    if isinstance(e, NotReady):
        return str(e)
    if is_media_in_use_error(e):
        return "카메라나 마이크를 사용 중입니다. 사용을 마치면 다시 연결해 주세요."
    if transport in ("wifi", "check_wifi"):
        return wireless.NO_ROUTE
    if any(
        word in str(e).lower() + type(e).__name__.lower()
        for word in ("password", "locked", "lockdown", "passcode", "pairing", "trust")
    ):
        return "iPhone 잠금을 풀고 신뢰 요청을 확인해 주세요."
    if isinstance(e, TimeoutError):
        return "응답이 없습니다. iPhone 잠금과 USB 연결을 확인해 주세요."
    return "USB 연결을 확인해 주세요. (" + type(e).__name__ + ")"


def decode_batch(queue, packet):
    """Drop malformed packets and start at the newest independent frame."""
    packets = [packet]
    while not queue.empty() and len(packets) < VIDEO_QUEUE_SIZE:
        packets.append(queue.get_nowait())
    packets = [
        p
        for p in packets
        if isinstance(p, (bytes, bytearray, memoryview)) and len(p) > 5 and p[4] in (0, 1, 2)
    ]
    if not packets:
        return []
    key = max((i for i, p in enumerate(packets) if p[4] in (0, 2)), default=0)
    return packets[key:]


class IdleFrame:
    """Keep a quiet stream alive. Require a matching sender count for stale-frame input."""

    def __init__(self, mirror):
        self.s, self.q = mirror.s, mirror.q
        self.decoded = None

    def snapshot(self):
        stream = self.s
        count = getattr(stream, "_rtp_packets_received", 0)
        if not count or getattr(stream, "_rtp_cur_frame_pkts", 0):
            return None
        cover = getattr(stream, "cover", None)
        return count, getattr(cover, "revision", None), stream._display_size, stream._display_rotation

    def quiet(self):
        # Even without Sender Reports, no new media is a valid reason to
        # keep viewing the last picture while the transport is still healthy.
        sub = self.s._subscribers.get(self.q)
        return bool(
            self.decoded
            and sub
            and not sub.needs_key
            and self.q.empty()
            and self.s._rtp_packets_received == self.decoded[0]
        )

    def confirmed(self, now):
        report = getattr(self.s, "reports", None)
        return bool(
            report
            and report.count
            and 0 <= now - report.seen <= INPUT_TTL
            and self.quiet()
            and self.snapshot() == self.decoded
            and report.count == self.decoded[0]
            and not self.s._device_disconnected.is_set()
            and not self.s._device_silent
            and self.s._active_recv_task is not None
            and not self.s._active_recv_task.done()
        )


class Engine(QObject):
    status = Signal(int, str, str)
    usb_ready = Signal(int, object)
    discovered = Signal(int, object, str)
    verified_name = Signal(str, str)
    share_pending = Signal(str, bool)
    note = Signal(str)
    finished = Signal()
    pasted = Signal()
    transfer_done = Signal(bool, str)
    typed = Signal(bool, str)
    phone_copy = Signal(object)
    receiving_error = Signal(object)

    def __init__(self):
        super().__init__()
        self.enabled = False
        self.view_only = False
        self.minimized = False
        self.input_cutoff = float("-inf")
        self.frame_time = 0.0
        self.idle_frame = None
        self.closing = False
        # Only hold this lock for synchronous state changes shared with Qt.
        # Never hold it across I/O, signal emission or command listener shutdown.
        self._selection_lock = threading.Lock()
        self.generation = 0
        self.running = False
        self.frames = deque(maxlen=1)
        self.viewport = None
        self.control = None
        self.manual_active = False
        self.received = 0
        self.loop = None
        self.pending = deque()
        self.transport = "usb"
        self.target = None
        self.address = None
        self.receiver = None
        self.receive_token = None
        self.scan_task = None
        self.thread = threading.Thread(target=self.run, name="iPhone Desk", daemon=True)
        self.wakeup = None
        self.last_status = None
        self.reason = ""

    def current(self, gen):
        return gen == self.generation and self.enabled and not self.closing

    def say(self, state, message, gen=None):
        status = (self.generation if gen is None else gen, state, message)
        if status != self.last_status:
            self.last_status = status
            self.status.emit(*status)

    def change(self, enabled, transport=None, target=None, *, view_only=False, address=None):
        with self._selection_lock:
            self.generation += 1
            self.running = False
            self.receive_token = None
            self.frames.clear()
            self.reason = ""
            self.address = address
            self.enabled = enabled
            if enabled:
                self.target = target
                self.view_only = bool(view_only)
            if transport is not None:
                self.transport = transport
            control = self.control
        if control is not None:
            control.disable()
        if self.wakeup is not None and self.loop and not self.loop.is_closed():
            with contextlib.suppress(RuntimeError):
                self.loop.call_soon_threadsafe(self.wakeup.set)

    def set_receiving(self, enabled):
        # A new token revokes any queued result from an earlier opt-in, even on the same phone.
        self.receive_token = (
            object()
            if enabled and self.running and self.enabled and self.target and not self.view_only
            else None
        )
        receiver, loop = self.receiver, self.loop
        if receiver and loop and not loop.is_closed():
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(receiver.changed.set)

    def receiving(self, gen):
        if self.current(gen) and self.running and not self.view_only:
            return self.receive_token
        return None

    def set_minimized(self, value):
        """Keep the media session alive, but invalidate input from the previous window state."""
        if self.minimized == value:
            return
        self.minimized = value
        if not value:
            return
        self.input_cutoff = time.monotonic()
        if self.running and not self.view_only and self.loop and not self.loop.is_closed():
            with contextlib.suppress(RuntimeError):
                self.loop.call_soon_threadsafe(self.suspend_input, self.generation)

    def suspend_input(self, gen):
        if gen != self.generation or not self.running or self.view_only:
            return
        self.discard_pending(keep_commands=True)
        # Release the last contact at its actual location, even on an immediate restore.
        self.pending.appendleft(("release", (), 0.0))
        self.available.set()

    def send(self, action, *args):
        if self.running and not self.view_only and not self.minimized:
            gen = self.generation
            with contextlib.suppress(RuntimeError):
                self.loop.call_soon_threadsafe(self.enqueue, gen, action, args, time.monotonic())

    def enqueue(self, gen, action, args, stamp):
        if not self.running or gen != self.generation or self.view_only:
            return
        if self.minimized or stamp <= self.input_cutoff:
            if action in TRANSFER_ACTIONS:
                self.failed(action, RESET_QUEUE)
            return
        if self.control is not None:
            self.control.changed()
        if action in ("move", "scroll") and self.pending and self.pending[-1][0] == action:
            self.pending.pop()
        if len(self.pending) >= MAX_PENDING:
            # Drop the entire backlog, including any orphaned half-gestures.
            # A single reset will release an in-flight contact.
            self.discard_pending()
            self.pending.append(("reset", (), stamp))
            self.available.set()
            if action not in ("reset", "up"):
                self.failed(action, "입력 대기열이 가득 차서 취소했습니다.")
            return
        self.pending.append((action, args, stamp))
        self.available.set()

    def discard_pending(self, *, keep_commands=False):
        for _ in range(len(self.pending)):
            item = self.pending.popleft()
            kind, args, _stamp = item
            if kind == "command":
                if keep_commands:
                    self.pending.append(item)
                else:
                    args[0].cancel()
            elif kind in TRANSFER_ACTIONS:
                self.failed(kind, RESET_QUEUE)

    def can_control(self, gen, stamp=None, *, background=False):
        return (
            gen == self.generation
            and self.running
            and not self.view_only
            and (background or not self.minimized)
            and (stamp is None or stamp > self.input_cutoff)
            and (
                not self.frame_time
                or time.monotonic() - self.frame_time <= INPUT_TTL
                or (self.idle_frame is not None and self.idle_frame.confirmed(time.monotonic()))
            )
        )

    def failed(self, action, message):
        if action == "typing":
            self.typed.emit(False, message)
        elif action in ("copy", "paste", "clipboard"):
            self.transfer_done.emit(False, message)
        else:
            self.note.emit(message)

    def _accept_input(self, action, gen, stamp, late):
        # Release a held contact even if the input that started it has expired.
        if action not in ("up", "release") and (self.minimized or stamp <= self.input_cutoff):
            if action in TRANSFER_ACTIONS:
                self.failed(action, RESET_QUEUE)
            return False
        if action not in ("up", "release", "reset") and (late or not self.can_control(gen, stamp)):
            self.failed(action, STALE_INPUT if late else STALE_FRAME)
            return False
        return True

    async def _prepare_input(self, m, action, gen, stamp):
        """Recheck the session and deadline after waiting for the device."""
        if action in ("move", "up", "release", "keyboard", "reset"):
            return True
        if action == "down" and m.point is not None:
            # A lost Windows mouse-up must not turn the next tap into a drag.
            await m.touch(m.point, False)
        await m.prepare_input(action)
        if gen != self.generation or not self.running:
            return False
        if self.minimized or stamp <= self.input_cutoff:
            raise NotReady(RESET_QUEUE)
        if not self.can_control(gen, stamp):
            raise NotReady(STALE_FRAME)
        if time.monotonic() - stamp > INPUT_TTL:
            raise NotReady(STALE_INPUT)
        return True

    async def _send_transfer(self, m, action, args):
        if action == "typing":
            await m.transfer(args[0], restore=True, typing=True)
            self.typed.emit(True, "")
        elif action == "paste":
            await m.paste(*args)
            self.pasted.emit()
            self.transfer_done.emit(True, "텍스트 붙여넣기 키를 보냈습니다.")
        elif action in ("copy", "clipboard"):
            await m.transfer(args[0], paste=action == "clipboard")
            result = (
                "iPhone에 이미지 복사 완료" if isinstance(args[0], bytes) else "iPhone에 텍스트 복사 완료"
            )
            if action == "clipboard":
                result += "  ·  붙여넣기 키 전송"
            self.transfer_done.emit(True, result)

    async def _send_action(self, m, action, args):
        if action == "key":
            await m.key(*args)
        elif action == "notifications" or (action in ("home", "switcher") and m.cover.visible):
            # The bell toggles Notification Center. Home and the
            # switcher only dismiss it, with no second command.
            if m.point is None:
                await m.swipe_cover(opening=not m.cover.visible)
        elif action == "home":
            await m.home()
        elif action == "switcher" and m.point is None:
            await m.switcher()
        elif action in ("scroll", "gesture") and m.point is None:
            await m.gesture(*args)
        elif action in TRANSFER_ACTIONS:
            await self._send_transfer(m, action, args)
        elif action in ("keyboard", "reset"):
            await m.reset_input()
            if action == "keyboard":
                self.note.emit("가상 키보드를 분리했습니다.")
            else:
                self.note.emit("터치와 키보드를 다시 연결했습니다.")

    async def _recover_input(self, m, action, exc):
        if action in TRANSFER_ACTIONS:
            m.need_refresh = True
            self.failed(action, "전송 결과를 확인하지 못했습니다. (" + type(exc).__name__ + ")")
        else:
            self.discard_pending()
            try:
                await asyncio.wait_for(m.reset_input(), 4.5)
                self.discard_pending()
            except Exception:  # noqa: BLE001 - the stream must close if reattachment fails
                raise NotReady("입력 연결이 중단되었습니다. 화면 공유를 다시 시작해 주세요.") from exc
            self.note.emit("입력을 다시 연결했습니다. 방금 한 동작을 다시 시도해 주세요.")

    async def inputs(self, m):
        down_at = 0.0
        gen = self.generation
        stamp = None
        # A minimize/restore during an awaited HID or pasteboard call must
        # invalidate that command even when the stream generation stays the same.
        m.input_valid = lambda: self.can_control(gen, stamp)
        while gen == self.generation and not self.view_only:
            await self.available.wait()
            if gen != self.generation or not self.running or self.view_only:
                return
            if not self.pending:
                self.available.clear()
                continue
            action, args, stamp = self.pending.popleft()
            if action == "command":
                job = args[0]
                if self.control is not None and self.control is job.session:
                    await self.control.perform(job, stamp)
                else:
                    job.cancel()
                continue
            late = time.monotonic() - stamp > INPUT_TTL
            if not self._accept_input(action, gen, stamp, late):
                continue
            self.manual_active = True
            try:
                async with asyncio.timeout(15 if action in ("copy", "clipboard") else 6):
                    if not await self._prepare_input(m, action, gen, stamp):
                        return
                    if action == "down":
                        await m.touch(*args)
                        down_at = time.monotonic()
                    elif action == "move" and m.point is not None:
                        await m.touch(*args)
                    elif action in ("up", "release") and m.point is not None:
                        if (
                            action == "up"
                            and not late
                            and self.can_control(gen, stamp)
                            and m.point != args[0]
                        ):
                            await m.touch(*args)
                        await asyncio.sleep(max(0, 0.055 + down_at - time.monotonic()))
                        await m.touch(m.point, False)
                    else:
                        await self._send_action(m, action, args)
            except NotReady as exc:
                if action in ("up", "move", "down") and m.point is not None:
                    await asyncio.wait_for(m.touch(m.point, False), 0.5)
                self.failed(action, str(exc))
            except Exception as exc:  # noqa: BLE001 - isolate service failures without logging payloads
                await self._recover_input(m, action, exc)
            finally:
                self.manual_active = False

    def _check_stream(self, m, first, now, last_healthy):
        if self.running and now - last_healthy > 7:
            raise NotReady("새 화면을 받지 못해 공유를 종료했습니다. 다시 연결해 주세요.")
        if (
            m.s._device_disconnected.is_set()
            or m.s._device_silent
            or m.s._active_recv_task is None
            or self.loop.time() - max(m.s._last_packet_t, m.s._stream_started_t) > 4
        ):
            raise NotReady("iPhone 연결이 끊겼습니다.")
        if m.s._active_recv_task.done():
            raise NotReady("영상 스트림이 중단되었습니다.")
        if self.running and time.monotonic() - last_healthy > 3.5 and m.s._subscribers[m.q].needs_key:
            raise NotReady("영상 수신이 중단되었습니다. 다시 연결해 주세요.")
        if not self.running and time.monotonic() - first > 8:
            raise NotReady("화면을 기다리고 있습니다. iPhone 잠금을 풀어 주세요.")

    def _schedule_refresh(self, m, idle, detail, now, last_ok, last_refresh):
        """Return the receive timeout and the time of the latest keyframe request."""
        wait = 0.6
        if self.running:
            viewing = not self.minimized or (self.control is not None and self.control.enabled)
            # If the sender confirms a still picture, avoid sending a
            # keyframe request every second while the user is reading.
            if idle.confirmed(now):
                due = max(last_ok, last_refresh) + 10.0
            else:
                delay = 2.0 if self.view_only or not viewing else INPUT_TTL - REFRESH_LEAD
                due = max(last_ok + delay, last_refresh + MIN_REFRESH_INTERVAL)
            if now >= due:
                m.s._request_recovery_idr(reason="desktop-wait")
                detail.requested()
                last_refresh = now
            else:
                wait = min(wait, due - now)
                # One scheduler handles refinement and liveness. Loss recovery
                # takes priority and its request also counts toward the cooldown.
                if (
                    viewing
                    and m.q.empty()
                    and not m.s._subscribers[m.q].needs_key
                    and not getattr(m.s, "_rtp_cur_frame_pkts", 0)
                ):
                    delay = detail.delay(now, max(last_refresh, getattr(m.s, "_last_refresh_t", 0)))
                    if delay == 0:
                        m.s._request_recovery_idr(reason="desktop-detail")
                        detail.requested()
                        last_refresh = now
                    elif delay is not None:
                        wait = min(wait, delay)
        return wait, last_refresh

    async def pump(self, m, gen, version):
        render = Render()
        detail = DetailRefresh()
        first = time.monotonic()
        last_ok = last_healthy = first
        idle = self.idle_frame = IdleFrame(m)
        last_refresh = first - MIN_REFRESH_INTERVAL
        while gen == self.generation:
            now = time.monotonic()
            if self.running and idle.quiet():
                last_healthy = now
            self._check_stream(m, first, now, last_healthy)
            wait, last_refresh = self._schedule_refresh(m, idle, detail, now, last_ok, last_refresh)
            try:
                packet = await asyncio.wait_for(m.q.get(), wait)
            except TimeoutError:
                continue
            packets = decode_batch(m.q, packet)
            if not packets:
                continue
            # Capture counters before yielding to the decoder. Later packets
            # must never be attributed to the picture currently being drawn.
            snapshot = idle.snapshot()
            revision = m.cover.revision if self.control is not None else None
            idle.decoded = None
            render.viewport = self.viewport
            try:
                frame = await self.loop.run_in_executor(
                    self.pool, render.draw, packets, m.s._display_size, m.s._display_rotation
                )
            except (av.error.FFmpegError, ValueError):
                m.s._subscribers[m.q].mark_needs_key(self.loop.time())
                if now - last_refresh >= MIN_REFRESH_INTERVAL:
                    m.s._request_recovery_idr(reason="desktop-decoder")
                    last_refresh = now
                render = Render()
                detail = DetailRefresh()
                continue
            if frame is not None and gen == self.generation and not self.closing:
                last_ok = last_healthy = self.frame_time = time.monotonic()
                idle.decoded = snapshot
                detail.picture(last_ok, moving=render.moving, reduced=render.reduced, key=packets[-1][4] != 1)
                if self.control is not None:
                    self.control.observe(frame, render.moving, revision)
                self.frames.append(frame)
                self.received += 1
                if not self.running:
                    self.running = True
                    transport = "Wi-Fi" if self.transport == "wifi" else "USB"
                    self.say("live", transport + "  ·  iOS " + version, gen)

    async def awake(self, rsd):
        while True:
            try:
                async with (
                    PowerAssertionService(rsd) as svc,
                    svc.create_power_assertion(
                        "PreventUserIdleSystemSleep", "iPhone Desk", 35, "Screen mirroring"
                    ),
                ):
                    await asyncio.sleep(27)
            except (PyMobileDevice3Exception, OSError, asyncio.IncompleteReadError):
                await asyncio.sleep(15)

    async def stream(self, rsd, gen, version):
        if not self.current(gen):
            return
        m = Mirror(rsd)
        m.session_valid = lambda: self.current(gen)
        m.view_only = self.view_only
        target = self.target
        if target:
            m.on_open = lambda: self.share_pending.emit(target, True)
        self.frame_time = 0.0
        monitor = None
        tasks = []
        try:
            self.say(
                "loading",
                "보기 전용으로 연결하는 중입니다."
                if self.view_only
                else "화면과 터치 입력을 연결하는 중입니다.",
                gen,
            )
            await asyncio.wait_for(m.start(), 16)
            if not self.current(gen):
                return
            self.pending.clear()
            self.available = asyncio.Event()
            tasks = [asyncio.create_task(self.pump(m, gen, version)), asyncio.create_task(self.awake(rsd))]
            if not m.view_only:
                self.control = Commands(self, m, gen)
                tasks.append(asyncio.create_task(self.inputs(m)))
                self.receiver = m.receiver = Receiver(
                    rsd, m.cover, lambda: self.receiving(gen), self.phone_copy.emit, self.receiving_error.emit
                )
                # A clipboard service failure must never terminate screen sharing.
                monitor = asyncio.create_task(self.receiver.run())
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                await t
        finally:
            self.running = False
            if self.control is not None:
                self.control.close()
                self.control = None
            self.receive_token = self.receiver = None
            if monitor is not None:
                tasks.append(monitor)
            self.idle_frame = None
            self.frames.clear()
            self.discard_pending()
            self.say("off", "연결을 종료하는 중입니다.", gen)
            for task in tasks:
                task.cancel()

            async def finish():
                await asyncio.gather(*tasks, return_exceptions=True)
                released = await m.close()
                if released is False and not self.closing:
                    with self._selection_lock:
                        if self.current(gen) or (not self.enabled and target == self.target):
                            self.reason = STOP_UNCONFIRMED
                elif released and target and m.owned:
                    self.share_pending.emit(target, False)

            # A stop arriving while a failing stream is already unwinding must
            # not interrupt the ownership check or orphan its input devices.
            cleanup = asyncio.create_task(finish())
            try:
                await asyncio.shield(cleanup)
            except asyncio.CancelledError:
                await cleanup
                raise

    def request_scan(self):
        if self.enabled or self.closing or not self.loop or self.loop.is_closed():
            return False
        try:
            self.loop.call_soon_threadsafe(self.begin_scan, self.generation)
        except RuntimeError:
            return False
        return True

    def begin_scan(self, gen):
        if gen != self.generation or self.enabled or self.closing:
            return
        if self.scan_task is None or self.scan_task.done():
            self.scan_task = asyncio.create_task(self.scan(gen))

    async def scan(self, gen):
        def report_usb(phone):
            if self.generation == gen and not self.enabled and not self.closing:
                self.usb_ready.emit(gen, phone)

        try:
            phones, hint = await asyncio.wait_for(wireless.discover(on_usb=report_usb), 6)
        except Exception as exc:  # noqa: BLE001 - no device data or network errors in the UI
            phones = []
            hint = str(exc) if isinstance(exc, NotReady) else "기기를 찾지 못했습니다. 새로고침하세요."
        if self.generation == gen and not self.enabled and not self.closing:
            self.discovered.emit(gen, phones, hint)

    async def session(self, gen):
        with self._selection_lock:
            request = ConnectionAttempt(self, gen)
        message = await request.run()
        if message:
            with self._selection_lock:
                if self.current(gen):
                    self.reason = message
                    if request.transport == "register":
                        self.transport = "wifi"

    async def _wait_for_change(self, gen):
        # A delayed call_soon_threadsafe from an older selection can wake the
        # worker after the new one has started. Only the generation is authoritative.
        while gen == self.generation and not self.closing:
            await self.wakeup.wait()
            self.wakeup.clear()

    async def _wait_at_picker(self, gen):
        self.last_status = None
        self.say("pause", self.reason or READY, gen)
        try:
            await self._wait_for_change(gen)
        finally:
            if self.scan_task is not None:
                self.scan_task.cancel()
                await asyncio.gather(self.scan_task, return_exceptions=True)
                self.scan_task = None

    async def _run_session(self, gen):
        failure = None
        session = asyncio.create_task(self.session(gen))
        changed = asyncio.create_task(self._wait_for_change(gen))
        try:
            done, _ = await asyncio.wait((session, changed), return_when=asyncio.FIRST_COMPLETED)
            if session in done and self.current(gen):
                await session
        except Exception as exc:  # noqa: BLE001 - show only sanitized session failures
            if self.current(gen):
                failure = status_for(exc, self.transport)
        finally:
            # Even cancellation of the worker itself must drain the tunnel and stream.
            session.cancel()
            changed.cancel()
            await asyncio.gather(session, changed, return_exceptions=True)
        with self._selection_lock:
            if self.generation == gen:
                self.enabled = False
                if failure and not self.reason:
                    self.reason = failure

    async def main(self):
        self.wakeup = asyncio.Event()
        self.loop = asyncio.get_running_loop()
        while not self.closing:
            with self._selection_lock:
                gen, enabled = self.generation, self.enabled
            if enabled:
                await self._run_session(gen)
            else:
                await self._wait_at_picker(gen)

    def run(self):
        try:
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix="HEVC") as self.pool:
                asyncio.run(self.main())
        finally:
            self.finished.emit()
