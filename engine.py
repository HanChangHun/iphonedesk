"""One worker owns the RSD tunnel and serializes the user's input."""

import asyncio
import contextlib
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

import av
from pymobiledevice3.exceptions import PyMobileDevice3Exception
from pymobiledevice3.remote.core_device.display_service import (
    DisplayService,
    is_media_in_use_error,
)
from pymobiledevice3.services.cryptexd import CryptexdService
from pymobiledevice3.services.mobile_image_mounter import auto_mount
from pymobiledevice3.services.power_assertion import PowerAssertionService
from PySide6.QtCore import QObject, Signal

import wireless
from link import Mirror, NotReady, Video, check_phone, find_phone, tunnel
from phone_clipboard import Receiver
from phone_commands import Commands
from picture import DetailRefresh, Motion, Picture, output_size, scale_rgb
from probe import probe

READY = "연결할 iPhone을 선택하세요."
STOP_UNCONFIRMED = "iPhone의 공유 종료를 확인하지 못했습니다. 기기 허브에서 확인해 주세요."
MAX_PENDING = 64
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


class Render:
    def __init__(self):
        self.video = Video()
        self.rescale = av.video.reformatter.VideoReformatter()
        self.viewport = None
        self.motion = Motion()
        self.moving = self.reduced = False

    def draw(self, packets, size, rotation):
        last = None
        for pkt in packets:
            result = self.video.decode(pkt)
            if result is not None:
                last = result
        if last is None:
            return None
        if (
            not isinstance(size, (tuple, list))
            or len(size) != 2
            or not all(isinstance(n, int) and n > 0 for n in size)
        ):
            size = last.width, last.height
        width, height = size
        if rotation not in (0, 90, 180, 270):
            rotation = 0
        if (last.width > last.height) != (width > height):
            width, height = height, width
            rotation = 0
        scale = min(1.0, last.width / width, last.height / height)
        w = max(1, min(last.width, round(width * scale)))
        h = max(1, min(last.height, round(height * scale)))
        aspect = w, h
        # The encoder can shrink the picture into the top-left corner mid-swipe.
        # Detect the gray padding in the luma plane before mapping clicks.
        p = last.planes[0]
        stride = p.line_size
        gray = memoryview(p)

        def matte(x, y):
            return abs(gray[y * stride + x] - 128) <= 4

        if (
            last.format.name in ("yuv420p", "yuvj420p")
            and min(w, h) > 12
            and all(matte(w - 5, h * i // 7) and matte(w * i // 7, h - 5) for i in range(1, 7))
        ):

            def edge(length, horizontal):
                for i in range(length - 6, length // 4, -6):
                    if (
                        sum(
                            not matte(i, h * k // 9) if horizontal else not matte(w * k // 9, i)
                            for k in range(1, 9)
                        )
                        >= 4
                    ):
                        return i + 3
                return length

            cx, cy = edge(w, True), edge(h, False)
            if cx < w * 0.97 and abs(cx / w - cy / h) < 0.025:
                w, h = cx, cy
        self.reduced = w < width * 0.97 or h < height * 0.97
        # right/bottom cropping narrows the decoder's frame without another pixel copy.
        # Filter this region only, or the gray border bleeds into the phone edges.
        if (w, h) != (last.width, last.height):
            last.crop_right = last.width - w
            last.crop_bottom = last.height - h
            last.apply_cropping()
        self.moving = self.motion.changed(last)
        if self.viewport is None:
            return scale_rgb(last, (w, h), self.rescale), w, h, rotation
        box, offset = self.viewport
        pixels = output_size(*aspect, box, rotation + offset) if min(box) else (w, h)
        rgb = scale_rgb(last, pixels, self.rescale)
        return Picture(last, rgb), *aspect, rotation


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
    status = Signal(str, str)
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
        self.stop = None
        self.last_status = None
        self.reason = ""

    def say(self, state, message):
        if (state, message) != self.last_status:
            self.status.emit(state, message)
            self.last_status = state, message

    def change(self, enabled, transport=None, target=None, *, view_only=False, address=None):
        if self.control is not None:
            self.control.disable()
        self.address = address
        if enabled:
            self.target = target
            self.view_only = bool(view_only)
        if transport is not None:
            self.transport = transport
        self.generation += 1
        self.receive_token = None
        self.enabled = enabled
        self.reason = ""
        self.running = False
        self.frames.clear()
        if self.stop is not None and self.loop and not self.loop.is_closed():
            with contextlib.suppress(RuntimeError):
                self.loop.call_soon_threadsafe(self.stop.set)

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
        if (
            gen == self.generation
            and self.enabled
            and self.running
            and not self.view_only
            and not self.closing
        ):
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
            if action in ("typing", "copy", "paste", "clipboard"):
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
            elif kind in ("typing", "copy", "paste", "clipboard"):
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
            if action not in ("up", "release") and (self.minimized or stamp <= self.input_cutoff):
                if action in ("typing", "copy", "paste", "clipboard"):
                    self.failed(action, RESET_QUEUE)
                continue
            if action not in ("up", "release", "reset") and (late or not self.can_control(gen, stamp)):
                self.failed(action, STALE_INPUT if late else STALE_FRAME)
                continue
            self.manual_active = True
            try:
                async with asyncio.timeout(15 if action in ("copy", "clipboard") else 6):
                    if action not in ("move", "up", "release", "keyboard", "reset"):
                        if action == "down" and m.point is not None:
                            # A lost Windows mouse-up must not turn the next tap into a drag.
                            await m.touch(m.point, False)
                        await m.prepare_input(action)
                        if gen != self.generation or not self.running:
                            return
                        if self.minimized or stamp <= self.input_cutoff:
                            raise NotReady(RESET_QUEUE)
                        if not self.can_control(gen, stamp):
                            raise NotReady(STALE_FRAME)
                        if time.monotonic() - stamp > INPUT_TTL:
                            raise NotReady(STALE_INPUT)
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
                    elif action == "key":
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
                    elif action == "typing":
                        await m.transfer(args[0], restore=True, typing=True)
                        self.typed.emit(True, "")
                    elif action == "paste":
                        await m.paste(*args)
                        self.pasted.emit()
                        self.transfer_done.emit(True, "텍스트 붙여넣기 키를 보냈습니다.")
                    elif action in ("copy", "clipboard"):
                        await m.transfer(args[0], paste=action == "clipboard")
                        result = (
                            "iPhone에 이미지 복사 완료"
                            if isinstance(args[0], bytes)
                            else "iPhone에 텍스트 복사 완료"
                        )
                        if action == "clipboard":
                            result += "  ·  붙여넣기 키 전송"
                        self.transfer_done.emit(True, result)
                    elif action in ("keyboard", "reset"):
                        await m.reset_input()
                        if action == "keyboard":
                            self.note.emit("가상 키보드를 분리했습니다.")
                        else:
                            self.note.emit("터치와 키보드를 다시 연결했습니다.")
            except NotReady as exc:
                if action in ("up", "move", "down") and m.point is not None:
                    await asyncio.wait_for(m.touch(m.point, False), 0.5)
                self.failed(action, str(exc))
            except Exception as exc:  # noqa: BLE001 - isolate service failures without logging payloads
                if action in ("typing", "copy", "paste", "clipboard"):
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
            finally:
                self.manual_active = False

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
            try:
                packet = await asyncio.wait_for(m.q.get(), wait)
            except TimeoutError:
                continue
            packets = [packet]
            while not m.q.empty() and len(packets) < 96:
                packets.append(m.q.get_nowait())
            packets = [
                p
                for p in packets
                if isinstance(p, (bytes, bytearray, memoryview)) and len(p) > 5 and p[4] in (0, 1, 2)
            ]
            if not packets:
                continue
            key = max((i for i, p in enumerate(packets) if p[4] in (0, 2)), default=0)
            # Capture counters before yielding to the decoder. Later packets
            # must never be attributed to the picture currently being drawn.
            snapshot = idle.snapshot()
            revision = m.cover.revision if self.control is not None else None
            idle.decoded = None
            render.viewport = self.viewport
            try:
                frame = await self.loop.run_in_executor(
                    self.pool, render.draw, packets[key:], m.s._display_size, m.s._display_rotation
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
                    self.say("live", transport + "  ·  iOS " + version)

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
        m = Mirror(rsd)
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
            )
            await asyncio.wait_for(m.start(), 16)
            if gen != self.generation or not self.enabled or self.closing:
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
            self.say("off", "연결을 종료하는 중입니다.")
            for task in tasks:
                task.cancel()

            async def finish():
                await asyncio.gather(*tasks, return_exceptions=True)
                released = await m.close()
                if released is False and not self.closing:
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

    async def inspect(self, gen, wifi):
        self.say("loading", "화면 공유 상태를 확인하고 있습니다.")
        info = await asyncio.wait_for(probe(wifi, self.target), 20)
        if self.generation != gen:
            return
        if info["sessions"]:
            message = (
                "활성 미디어 세션 "
                + str(info["sessions"])
                + "개가 있습니다. iPhone에서 연결 기록을 확인하세요."
            )
        elif info["running"]:
            message = "화면 서비스가 실행 중입니다. iPhone에서 연결 기록을 확인하세요."
        else:
            message = "현재 기기 허브 화면 공유가 없습니다."
            if self.target:
                self.share_pending.emit(self.target, False)
        self.reason = time.strftime("%H:%M:%S") + "  ·  " + message

    async def session(self, gen):
        if self.transport in ("check_usb", "check_wifi"):
            await self.inspect(gen, self.transport == "check_wifi")
            return
        if self.transport == "address":
            target, value = self.target, self.address
            self.say("loading", "IP 주소를 확인하고 있습니다.")
            await wireless.verify_address(target, value)
            if self.generation == gen and self.enabled and not self.closing:
                wireless.save_address(target, value)
                self.reason = (
                    "이 PC에 주소를 저장했습니다. Wi-Fi 연결을 누르세요."
                    if value
                    else "저장한 주소를 지웠습니다. 자동 검색은 계속됩니다."
                )
            return
        if self.transport == "allow":
            self.say("loading", "USB로 연결한 iPhone을 확인하고 있습니다.")
            await asyncio.wait_for(wireless.add_usb(self.target), 7)
            if self.generation == gen:
                self.reason = "iPhone을 추가했습니다. 연결 방식을 선택하세요."
            return
        if self.transport == "register":
            self.say("loading", "USB로 연결한 iPhone을 Wi-Fi에 등록하고 있습니다.")
            name = await asyncio.wait_for(wireless.register(self.target), 30)
            if self.generation == gen:
                if name:
                    self.verified_name.emit(self.target, name)
                self.reason = "등록했습니다. 이제 Wi-Fi로 연결할 수 있습니다."
                self.transport = "wifi"
            return
        if self.transport == "wifi":
            self.say("loading", "선택한 iPhone의 Wi-Fi 연결을 확인하고 있습니다.")
            async with wireless.connect(self.target) as rsd:
                # Only read the user-facing name after the selected peer has authenticated.
                if self.target:
                    with contextlib.suppress(Exception):
                        name = wireless.display_name(
                            await asyncio.wait_for(rsd.get_value(key="DeviceName"), 1)
                        )
                        if name and gen == self.generation:
                            self.verified_name.emit(self.target, name)
                await self.stream(rsd, gen, rsd.product_version)
            return
        serial = await asyncio.wait_for(find_phone(self.target), 4)
        self.say("loading", "iPhone에 연결하는 중입니다.")
        version = await asyncio.wait_for(check_phone(serial), 6)
        for attempt in range(2):
            conn = tunnel(serial)
            try:
                rsd = await asyncio.wait_for(conn.aopen(), 10)
                if DisplayService.SERVICE_NAME not in rsd.peer_info["Services"]:
                    if attempt or await CryptexdService(rsd)._installed_ddi() is not None:
                        raise NotReady("개발자 이미지 상태를 확인해 주세요. iPhone 재연결이 필요합니다.")
                    self.say("loading", "Apple 개발자 이미지를 준비하고 있습니다.")
                    await asyncio.wait_for(auto_mount(rsd, replace=False), 60)
                    await asyncio.sleep(1)
                    continue
                await self.stream(rsd, gen, version)
                return
            finally:
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(conn.aclose(), 4)

    async def main(self):
        self.stop = asyncio.Event()
        self.loop = asyncio.get_running_loop()
        while not self.closing:
            self.stop.clear()
            if not self.enabled:
                self.last_status = None
                self.say("pause", self.reason or READY)
                await self.stop.wait()
                if self.scan_task is not None:
                    self.scan_task.cancel()
                    await asyncio.gather(self.scan_task, return_exceptions=True)
                    self.scan_task = None
                continue
            gen = self.generation
            session = asyncio.create_task(self.session(gen))
            stopper = asyncio.create_task(self.stop.wait())
            done, _ = await asyncio.wait([session, stopper], return_when=asyncio.FIRST_COMPLETED)
            if stopper in done:
                if not session.done():
                    session.cancel()
                await asyncio.gather(session, return_exceptions=True)
                continue
            stopper.cancel()
            await asyncio.gather(stopper, return_exceptions=True)
            try:
                await session
            except Exception as exc:  # noqa: BLE001 - report failures at the session boundary without device data
                if self.generation == gen and not self.reason:
                    self.reason = status_for(exc, self.transport)
            if self.generation == gen:
                self.enabled = False

    def run(self):
        try:
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix="HEVC") as self.pool:
                asyncio.run(self.main())
        finally:
            self.finished.emit()
