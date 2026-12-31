"""One worker owns the RSD tunnel and serializes the user's input."""

import asyncio
import contextlib
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module

import av
from PySide6.QtCore import QObject, Signal

from iphonedesk.diagnostics import Code, ConnectionLog, Scan, Stage
from iphonedesk.inputs import INPUT_TTL, STILL_TTL, InputQueue
from iphonedesk.media.capture import Saves
from iphonedesk.media.diagnostics import clock_ms

READY = "연결할 iPhone을 선택하세요."
STOP_UNCONFIRMED = "공유가 끝났는지 iPhone의 기기 허브에서 확인하세요."
WAIT_POLL_SECONDS = 5.0
WAIT_POST_CAMERA_POLL = 1.5
CAMERA_CLEAR_DEBOUNCE = 0.8
FRONT_CAMERA_SETTLE = 1.5
WAIT_AUTO_LIMIT = 1800.0
WAIT_RESUMED = "화면 공유로 돌아왔습니다. 다시 멈추려면 Ctrl+Shift+C를 누르세요."


class _CameraBusy(Exception):
    pass


class _ManualMediaWait(Exception):
    pass


async def _wait_any(*events, timeout=None):
    tasks = [asyncio.create_task(event.wait()) for event in events]
    try:
        done, _ = await asyncio.wait(tasks, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
        return bool(done)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def failure_code(error):
    from pymobiledevice3.remote.core_device.display_service import is_media_in_use_error

    from iphonedesk.device.link import LinkLost, NotReady, pairing_issue

    if error is None:
        return Code.NO_FRAME
    if isinstance(error, TimeoutError):
        return Code.TIMEOUT
    if isinstance(error, LinkLost):
        return Code.LINK_LOST
    if isinstance(error, NotReady):
        return error.code if isinstance(error.code, Code) else Code.NOT_READY
    if is_media_in_use_error(error):
        return Code.MEDIA_BUSY
    return pairing_issue(error) or Code.ERROR


def status_for(e, transport="usb"):
    from pymobiledevice3.remote.core_device.display_service import is_media_in_use_error

    from iphonedesk.device import wireless
    from iphonedesk.device.link import NotReady, pairing_issue

    if isinstance(e, NotReady):
        return str(e)
    if is_media_in_use_error(e):
        return "카메라나 마이크 사용이 끝나면 다시 연결하세요."
    if transport in ("wifi", "check_wifi"):
        return wireless.NO_ROUTE
    issue = pairing_issue(e)
    if issue:
        return wireless.USB_HINTS[issue]
    if isinstance(e, TimeoutError):
        return "응답이 없습니다. 잠금을 풀고 USB를 확인하세요."
    return "USB 연결을 확인해 주세요. (" + type(e).__name__ + ")"


class Engine(QObject):
    status = Signal(int, str, str)
    usb_ready = Signal(int, object)
    discovered = Signal(int, object, str)
    verified_name = Signal(str, str)
    share_pending = Signal(str, bool)
    input_result = Signal(int, str, bool, str)
    finished = Signal()
    phone_copy = Signal(object)
    copy_refused = Signal(object, str, str)
    receiving_error = Signal(object)
    media_changed = Signal(int, object)
    media_notice = Signal(int, str)
    file_result = Signal(str, object)
    video_changed = Signal(int, bool)
    wait_changed = Signal(int, str, str)
    wait_notice = Signal(int, str)
    unlock_changed = Signal(object, str)
    passcode_shown = Signal(int)

    def __init__(self):
        super().__init__()
        self.enabled = False
        self.view_only = False
        self.minimized = False
        self.input_cutoff = float("-inf")
        self.frame_time = 0.0
        self.still_time = 0.0  # When the iPhone last confirmed a still picture.
        self.frame_revision = None
        self.idle_frame = None
        self.closing = False
        # Only hold this lock for synchronous state changes shared with Qt.
        # Never hold it across I/O, signal emission or command listener shutdown.
        self._selection_lock = threading.Lock()
        self._diagnostics = ConnectionLog()
        self.generation = 0
        self.running = False
        self.paused = False
        self.saves = Saves(self.file_result.emit)
        self.media = None
        self._clear_wait()
        self._wait_timer = None
        self._manual_wait = False
        self._pause_event = None
        self._pause_requested = False
        self.auto_reconnect = False
        self.retry = 0
        self.live_path = self.previous_stream = None
        self.frames = deque(maxlen=1)
        self.viewport = None
        self.control = None
        self.inputs = None
        self.received = 0
        self.loop = None
        self.pool = None
        self.transport = "usb"
        self.target = None
        self.address = None
        self.receiver = None
        self.receive_token = None
        self._copy_epoch = object()
        self._copy_after = 0.0
        self.scan_task = None
        self.thread = threading.Thread(target=self.run, name="iPhoneDesk", daemon=True)
        self.wakeup = None
        self.last_status = None
        self.reason = ""

    def current(self, gen):
        return gen == self.generation and self.enabled and not self.closing

    def connection_report(self):
        with self._selection_lock:
            return self._diagnostics.report()

    def connection_stage(self, gen, stage):
        with self._selection_lock:
            self._diagnostics.stage(gen, stage)

    def say(self, state, message, gen=None):
        if state == "loading" and self.wait_path is not None:
            return
        status = (self.generation if gen is None else gen, state, message)
        if status != self.last_status:
            self.last_status = status
            self.status.emit(*status)

    def change(self, enabled, transport=None, target=None, *, view_only=False, address=None):
        with self._selection_lock:
            if enabled and (self.minimized or self.closing):
                return
            self.generation += 1
            self.running = False
            self.paused = False
            events = self._wait_event, self._pause_event
            self._pause_event = None
            self._pause_requested = False
            self._clear_wait()
            self._manual_wait = False
            self.retry = 0
            self.live_path = self.previous_stream = None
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
            self._diagnostics.select(self.generation, self.transport if enabled else None)
            control = self.control
        if control is not None:
            control.disable()
        for event in events:
            if event is not None and self.loop:
                with contextlib.suppress(RuntimeError):
                    self.loop.call_soon_threadsafe(event.set)
        if self.wakeup is not None and self.loop and not self.loop.is_closed():
            with contextlib.suppress(RuntimeError):
                self.loop.call_soon_threadsafe(self.wakeup.set)

    def _clear_wait(self):
        self.wait_mode = "off"
        self.wait_path = self._wait_event = self._wait_deadline = None
        self._after_camera = False

    def _revoke_live(self):
        # Caller holds _selection_lock. Disable commands after releasing it.
        self.running = self.paused = False
        self.receive_token = None
        self.frames.clear()
        return self.control

    def pause_for_media(self, gen) -> bool:
        with self._selection_lock:
            if (
                not self.current(gen)
                or not self.running
                or self.paused
                or self.minimized
                or self._pause_event is None
            ):
                return False
            control = self._revoke_live()
            event, loop = self._pause_event, self.loop
            # Block late frames even before the worker receives event.set().
            self._pause_requested = True
        if control is not None:
            control.disable()
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(event.set)
        return True

    def retry_wait(self, gen):
        # A click belongs to just one interval, even if delivered after its timer fired.
        with self._selection_lock:
            if not self.current(gen) or self.wait_mode not in ("busy", "manual"):
                return
            event, loop = self._wait_event, self.loop
        if event is not None and loop:
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(event.set)

    def set_receiving(self, enabled):
        # A new token revokes any queued result from an earlier opt-in, even on the same phone.
        self.receive_token = (
            object()
            if enabled and self.running and self.enabled and self.target and not self.view_only
            else None
        )
        self.refresh_receiving()

    def refresh_receiving(self, settle=0.0):
        """Restart from a new baseline, after settle seconds, without changing the user's preference."""
        if settle:
            self._copy_after = time.monotonic() + settle
        self._copy_epoch = object()
        loop = self.loop
        if loop and not loop.is_closed():
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(self._wake_receiver)
                if settle:
                    loop.call_soon_threadsafe(loop.call_later, settle + 0.1, self._wake_receiver)

    def _wake_receiver(self):
        # A new share may have replaced the receiver since this was scheduled.
        if self.receiver is not None:
            self.receiver.changed.set()

    def receiving(self, gen):
        token, epoch = self.receive_token, self._copy_epoch
        commands = self.control
        if (
            token is not None
            and self.current(gen)
            and self.running
            and not self.paused
            and not self.view_only
            and not (commands and commands.acting)
            and time.monotonic() >= self._copy_after
        ):
            return token, epoch
        return None

    def set_minimized(self, value):
        """Minimizing or hiding the window ends the share and cancels any pending reconnect."""
        self.minimized = value
        if value and self.enabled:
            self.change(False)

    def can_wake(self):
        queue = self.inputs
        return bool(
            queue is not None and queue.active() and not self.minimized and queue.mirror.cover.can_wake
        )

    def can_unlock(self):
        queue = self.inputs
        return bool(
            queue is not None and queue.active() and not self.minimized and queue.mirror.cover.can_unlock
        )

    def unlock(self, passcode):
        """Only the passcode sheet calls this. The picture may be paused while the iPhone sleeps."""
        queue = self.inputs
        if self.can_unlock():
            with contextlib.suppress(RuntimeError):
                self.loop.call_soon_threadsafe(queue.unlock, passcode)
                return
        passcode.wipe()
        self.unlock_changed.emit(passcode, "stopped")

    def send(self, action, *args):
        queue = self.inputs
        if (
            self.running
            and (action == "wake" or not self.paused)
            and queue is not None
            and not self.view_only
            and not self.minimized
        ):
            with contextlib.suppress(RuntimeError):
                self.loop.call_soon_threadsafe(queue.enqueue, action, args, time.monotonic())

    def can_control(self, gen, stamp=None, *, dragging=False, pulling=False):
        """A drag moves a still screen, so its next picture may still be on the way.

        `pulling` also allows the change to Notification Center.
        """
        if (
            not self.current(gen)
            or not self.running
            or self.paused
            or self.view_only
            or self.minimized
            or (stamp is not None and stamp <= self.input_cutoff)
            or (
                not pulling
                and self.inputs is not None
                and self.frame_revision is not None
                and self.inputs.mirror.cover.revision != self.frame_revision
            )
        ):
            return False
        return self.picture_current(arriving=dragging)

    def media_request(self, gen, action, enabled, folder, options, *, clipboard=None):
        media = self.media
        if media is not None and media.gen == gen and self.current(gen) and self.running:
            revision = media.mirror.cover.revision
            with contextlib.suppress(RuntimeError):
                self.loop.call_soon_threadsafe(
                    media.request, action, enabled, folder, options, revision, clipboard
                )

    def picture_current(self, *, arriving=False):
        idle = self.idle_frame
        if idle is not None and not idle.receiving():
            return False
        now = time.monotonic()
        return (
            not self.frame_time
            or now - self.frame_time <= INPUT_TTL
            or (arriving and now - self.still_time <= STILL_TTL)
            or (idle is not None and idle.confirmed(now))
        )

    def _display_slept(self, gen):
        if self.inputs is not None:
            # The passcode field is empty when the display lights up again.
            self.inputs.passcode_left = False
        if self.running:
            self.pause_video(gen)

    def pause_video(self, gen):
        if not self.current(gen) or self.paused:
            return
        self.paused = True
        self.input_cutoff = time.monotonic()
        self.frames.clear()
        # The opt-in outlives the pause. Copies made before or during it do not.
        self.refresh_receiving()
        if self.control is not None:
            self.control.disable()
            self.control.latest = None
        if self.inputs is not None:
            self.inputs.suspend()
        if self.media is not None:
            self.media.revoke()
        self.video_changed.emit(gen, True)

    async def pump(self, m, gen, version):
        from iphonedesk.recovery import VideoRecovery
        from iphonedesk.video import Playback, StreamInterrupted

        if not self.current(gen):
            return
        video = Playback(m, time.monotonic())
        self.idle_frame = video.idle
        sleep_probe = 0.0
        cover_probe = 0.0
        while self.current(gen):
            viewing = not self.minimized
            now = time.monotonic()
            sleeping = self.can_wake()
            if (
                self.media is not None
                and not sleeping
                and (
                    m.cover.refresh_pending
                    or (m.cover.visible is None and m.cover.awake and now >= cover_probe)
                )
            ):
                await m.refresh_cover()
                cover_probe = time.monotonic() + 1.0
                continue
            if sleeping:
                self.pause_video(gen)
                if now >= sleep_probe:
                    # A quiet UDP connection alone cannot tell us the phone is still here.
                    await VideoRecovery(self, m, gen).check_sleep()
                    sleep_probe = now + 5
                    continue
            if video.idle.confirmed(now):
                self.still_time = m.s.reports.seen
            if (
                self.media is not None
                and self.running
                and now - self.frame_time > INPUT_TTL
                and now - self.still_time > STILL_TTL
            ):
                self.pause_video(gen)
            try:
                wait = video.poll(
                    now,
                    self.loop.time(),
                    running=self.running,
                    viewing=viewing,
                    view_only=self.view_only,
                    sleeping=sleeping,
                )
            except StreamInterrupted:
                if not self.running or self.media is None:
                    raise
                self.pause_video(gen)
                await VideoRecovery(self, m, gen).restart()
                video = Playback(m, time.monotonic())
                self.idle_frame = video.idle
                continue
            try:
                packet = await asyncio.wait_for(m.q.get(), wait)
            except TimeoutError:
                continue
            if not self.current(gen):
                return
            revision = m.cover.revision if self.control is not None or self.media is not None else None
            start = clock_ms()
            try:
                frame = await video.decode(packet, self.viewport, self.loop, self.pool)
            except (av.error.FFmpegError, ValueError):
                if self.current(gen):
                    video.decoder_failed(time.monotonic(), self.loop.time())
                continue
            if not self.current(gen):
                return
            if frame is not None and clock_ms() - start > INPUT_TTL * 1000:
                # A stalled decoder must not make an old picture current merely
                # because the worker has just returned it.
                if self.running:
                    self.pause_video(gen)
                video.decoder_failed(time.monotonic(), self.loop.time())
                continue
            if self.can_wake() or (revision is not None and m.cover.revision != revision):
                continue
            if frame is not None and (not self.paused or video.idle.receiving()):
                self._publish_frame(gen, version, video, frame, revision, start)

    def _publish_frame(self, gen, version, video, frame, revision, start):
        # Publish atomically with respect to change(), which clears the last frame.
        with self._selection_lock:
            if not self.current(gen):
                return
            if self._pause_requested:
                return
            if self._wait_timer is not None and self._wait_timer.expired():
                return
            self.frame_time = time.monotonic()
            self.frame_revision = revision
            resumed = self.paused
            if resumed:
                self.input_cutoff = self.frame_time
                self.paused = False
            video.delivered(self.frame_time)
            # A periodic keyframe can be identical to the picture before the click.
            if self.inputs is not None and video.render.motion.different:
                self.inputs.clear_touch_history()
            if self.control is not None:
                self.control.observe(frame, video.render.moving, revision)
            skipped = bool(self.frames)
            self.frames.append(frame)
            self.received += 1
            first = not self.running
            waited = first and self.wait_path is not None
            if first:
                if waited:
                    self._wait_timer.reschedule(None)
                    self._clear_wait()
                    # A same-tunnel resume has the same status tuple as before the wait.
                    self.last_status = None
                self._diagnostics.stage(gen, Stage.FRAME)
                self._diagnostics.finish(gen, Code.OK)
                self.live_path = self.transport, self.target, self.view_only
                self.retry = 0
                self.previous_stream = None
            self.running = True
            transport = "Wi-Fi" if self.transport == "wifi" else "USB"
        if self.media is not None:
            self.media.observe(frame, revision, start, skipped)
        if first:
            if self.inputs is not None:
                self.inputs.first_frame()
            if waited:
                self.wait_changed.emit(gen, "off", "")
            self.say("live", transport + "  ·  iOS " + version, gen)
            if waited:
                self.wait_notice.emit(gen, WAIT_RESUMED)
        elif resumed:
            self.refresh_receiving()
            self.video_changed.emit(gen, False)

    async def awake(self, rsd, gen):
        from pymobiledevice3.exceptions import PyMobileDevice3Exception
        from pymobiledevice3.services.power_assertion import PowerAssertionService

        async def request(stack):
            async with asyncio.timeout(4):
                service = await stack.enter_async_context(PowerAssertionService(rsd))
                if not self.current(gen):
                    return False
                assertion = service.create_power_assertion(
                    "PreventUserIdleSystemSleep", "iPhoneDesk", 35, "Screen mirroring"
                )
                await stack.enter_async_context(assertion)
                return self.current(gen)

        async with contextlib.AsyncExitStack() as active:
            retry_soon = False
            while self.current(gen):
                try:
                    # Keep the previous connection open until the next assertion is in place.
                    async with contextlib.AsyncExitStack() as pending:
                        if not await request(pending):
                            return
                        await active.aclose()
                        active.push_async_exit(pending.pop_all())
                    # Leave time for one failed renewal and a quick retry before expiry.
                    delay = 23
                    retry_soon = True
                except (PyMobileDevice3Exception, OSError, asyncio.IncompleteReadError, KeyError, ValueError):
                    if not retry_soon:
                        await active.aclose()
                    delay = 2 if retry_soon else 15
                    retry_soon = False
                if self.current(gen):
                    await asyncio.sleep(delay)

    @contextlib.asynccontextmanager
    async def _wait_limit(self, gen):
        # A replacement tunnel and its stream share the original deadline, including
        # backoff, negotiation and decoding. Only the first frame disarms the timer.
        if self._wait_timer is not None:
            yield
            return
        timer = asyncio.timeout_at(self._wait_deadline)
        self._wait_timer = timer
        try:
            async with timer:
                yield
        except asyncio.CancelledError:
            with self._selection_lock:
                if gen == self.generation:
                    self._clear_wait()
            raise
        except TimeoutError:
            if not timer.expired():
                raise
            with self._selection_lock:
                if not self.current(gen) or self.reason:
                    return
                self._clear_wait()
                self._manual_wait = True
            self.wait_changed.emit(gen, "manual", "")
        finally:
            self._wait_timer = None

    def _begin_manual_wait(self, gen, path):
        return self._begin_wait(gen, path, manual=True)

    def _begin_wait(self, gen, path, *, manual=False, emit=True):
        with self._selection_lock:
            if not self.current(gen) or self.minimized:
                return False
            if self.wait_path is None:
                self.wait_path = path
                self._wait_deadline = asyncio.get_running_loop().time() + WAIT_AUTO_LIMIT
                self._wait_timer.reschedule(self._wait_deadline)
                if not manual:
                    self._diagnostics.finish(gen, Code.MEDIA_BUSY)
            self.wait_mode = "manual" if manual else "busy"
            self._wait_event = asyncio.Event()
        if emit and not manual:
            self.wait_changed.emit(gen, "busy", "")
        return True

    async def wait_manual(self, gen, camera):
        event = self._wait_event
        disconnected = getattr(camera, "disconnected", None)
        events = (event,) if disconnected is None else (event, disconnected)
        while self.current(gen) and not self.minimized:
            if event.is_set():
                return "reconnect"
            if disconnected is not None and disconnected.is_set():
                return None
            if camera.back:
                return "busy"
            if not camera.front:
                await _wait_any(*events, camera.activated)
                continue
            # Ignore brief Face ID activity, but react immediately to the rear camera.
            camera.changed.clear()
            changed = await _wait_any(*events, camera.cleared, camera.changed, timeout=FRONT_CAMERA_SETTLE)
            if not changed and camera.active and not any(item.is_set() for item in events):
                return "busy"
        return None

    async def wait_busy(self, gen, camera=None):
        event = self._wait_event
        explicit = False
        while self.current(gen) and not self.minimized:
            if camera is not None and camera.supported and camera.active:
                self._after_camera = True
                await _wait_any(event, camera.cleared)
                if event.is_set():
                    break
                if not camera.supported:
                    continue
                # A lens switch may briefly turn both sensors off.
                changed = await _wait_any(event, camera.activated, timeout=CAMERA_CLEAR_DEBOUNCE)
                if not event.is_set() and (changed or camera.active or not camera.supported):
                    continue
                explicit = True
                break
            events = (event,) if camera is None else (event, camera.activated)
            delay = min(WAIT_POST_CAMERA_POLL, WAIT_POLL_SECONDS) if self._after_camera else WAIT_POLL_SECONDS
            self._after_camera = False
            await _wait_any(*events, timeout=delay)
            if event.is_set() or camera is None or not (camera.supported and camera.active):
                break
        if event.is_set():
            explicit = True
            if camera is not None and camera.supported:
                await camera.refresh()
        return self._reconnecting(gen, explicit=explicit)

    async def _watch_camera_or_pause(self, m, gen, camera, pause_event):
        while self.current(gen):
            await _wait_any(pause_event, camera.activated)
            while self.current(gen) and (pause_event.is_set() or camera.active):
                if pause_event.is_set():
                    raise _ManualMediaWait
                if camera.back:
                    raise _CameraBusy
                # Face ID can power the front camera on the Lock Screen.
                unlocked = m.cover.visible is False
                camera.changed.clear()
                changed = await _wait_any(pause_event, camera.changed, timeout=FRONT_CAMERA_SETTLE)
                if not changed and unlocked and camera.active and m.cover.visible is False:
                    raise _CameraBusy

    def _reconnecting(self, gen, *, explicit=True):
        with self._selection_lock:
            if (
                not self.current(gen)
                or self.minimized
                or self.wait_path != (self.transport, self.target, self.view_only)
            ):
                return False
            self._wait_event = None
            if not explicit:
                return True
            self.wait_mode = "reconnecting"
        self.wait_changed.emit(gen, "reconnecting", "")
        return True

    async def stream(self, rsd, gen, version):
        from pymobiledevice3.remote.core_device.display_service import is_media_in_use_error

        from iphonedesk.device.link import CameraPower, Mirror
        from iphonedesk.recovery import MediaBusy

        with self._selection_lock:
            if not self.current(gen) or self.minimized:
                return
            self.retry = 0
            self._diagnostics.stage(gen, Stage.OPEN)
            path = self.transport, self.target, self.view_only
            _, target, view_only = path
        self.say(
            "loading",
            "보기 전용으로 연결 중…" if view_only else "화면과 터치 연결 중…",
            gen,
        )
        camera = CameraPower(rsd)
        camera_task = asyncio.create_task(camera.watch())
        try:
            async with self._wait_limit(gen):
                while self.current(gen) and not self.minimized:
                    m = Mirror(rsd)
                    m.previous_stream = self.previous_stream
                    m.session_valid = lambda: self.current(gen)
                    m.view_only = view_only
                    if target:
                        m.on_open = lambda: self.share_pending.emit(target, True)
                    self.frame_time = self.still_time = 0.0
                    self.frame_revision = None
                    tasks = []
                    wait_kind = None
                    try:
                        await asyncio.wait_for(m.start(), 16)
                        if self.current(gen):
                            await self._play_stream(m, rsd, gen, version, tasks, camera)
                        return
                    except _ManualMediaWait:
                        if self._begin_manual_wait(gen, path):
                            wait_kind = "manual"
                    except Exception as exc:
                        if not isinstance(exc, (_CameraBusy, MediaBusy)) and not is_media_in_use_error(exc):
                            raise
                        announce_busy = self.wait_mode != "busy"
                        if self._begin_wait(gen, path, emit=False):
                            wait_kind = "busy"
                            with self._selection_lock:
                                control = self._revoke_live()
                            if control is not None:
                                control.disable()
                    finally:
                        keep_tunnel = wait_kind is not None or self.wait_path is not None
                        released = await self._stop_stream(m, gen, target, tasks, keep_tunnel=keep_tunnel)
                    if not wait_kind or released is not True or not self.current(gen):
                        with self._selection_lock:
                            if gen == self.generation:
                                self._clear_wait()
                        return
                    if wait_kind == "busy" and announce_busy:
                        self.wait_changed.emit(gen, "busy", "")
                    if wait_kind == "manual":
                        self.wait_changed.emit(gen, "manual", "")
                        outcome = await self.wait_manual(gen, camera)
                        if outcome == "reconnect" and self._reconnecting(gen):
                            continue
                        if outcome != "busy" or not self._begin_wait(gen, path):
                            return
                    if not await self.wait_busy(gen, camera):
                        return
        finally:
            camera_task.cancel()
            await asyncio.gather(camera_task, return_exceptions=True)
            offline = False
            with self._selection_lock:
                if gen == self.generation:
                    if self.wait_mode == "manual" and not self.reason:
                        offline = self._manual_wait = True
                        self._clear_wait()
                    self.wait_mode = "off"
                    self._wait_event = None
                    # Keep only the selection and deadline for next_attempt on tunnel loss.
                    if self.reason:
                        self._clear_wait()
            if offline:
                self.wait_changed.emit(gen, "manual", "")

    async def _play_stream(self, m, rsd, gen, version, tasks, camera):
        from iphonedesk.commands.control import Commands
        from iphonedesk.device.clipboard import Receiver
        from iphonedesk.media.session import MediaSession

        self.connection_stage(gen, Stage.FRAME)
        self.media = MediaSession(self, m, gen)
        tasks.append(asyncio.create_task(self.pump(m, gen, version)))
        tasks.append(asyncio.create_task(self.awake(rsd, gen)))
        if not m.view_only:
            self.inputs = InputQueue(self, m, gen)
            m.on_input_reset = self.inputs.clear_touch_history
            # Invalidate queued input before exposing the wake button, even
            # while the decoder is waiting for its next packet.
            m.cover.on_sleep = lambda: self._display_slept(gen)
            m.cover.on_unlock = lambda: (
                self.inputs.schedule_unlock_prime() if self.inputs is not None else None
            )
            self.control = Commands(self, m, gen)
            tasks.append(asyncio.create_task(self.inputs.run()))
            self.receiver = m.receiver = Receiver(
                rsd,
                m.cover,
                lambda: self.receiving(gen),
                self.phone_copy.emit,
                self.copy_refused.emit,
                self.receiving_error.emit,
            )
        with self._selection_lock:
            if not self.current(gen):
                return
            self._pause_event = pause_event = asyncio.Event()
        tasks.append(asyncio.create_task(self._watch_camera_or_pause(m, gen, camera, pause_event)))
        # A clipboard or media monitor failure must never terminate screen sharing.
        watched = tasks.copy()
        tasks.append(asyncio.create_task(self.media.watch()))
        if self.receiver is not None:
            tasks.append(asyncio.create_task(self.receiver.run()))
        try:
            done, _ = await asyncio.wait(watched, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                await task
        except Exception:
            if self._pause_requested:
                raise _ManualMediaWait from None
            raise
        finally:
            with self._selection_lock:
                requested = self._pause_requested
                self._pause_event = None
                self._pause_requested = False
        # InputQueue can exit on revocation before the pause watcher runs.
        if requested:
            raise _ManualMediaWait

    async def _stop_stream(self, mirror, gen, target, tasks, *, keep_tunnel=False):
        from iphonedesk.device.link import finish_cleanup

        self.running = False
        self.paused = False
        media = self.media
        if self.control is not None:
            self.control.close()
            self.control = None
        self.receive_token = self.receiver = None
        self.idle_frame = self.inputs = None
        self.frames.clear()
        if not keep_tunnel:
            self.say("off", "연결 종료 중…", gen)
        for task in tasks:
            task.cancel()

        async def finish():
            if media is not None:
                try:
                    await media.close()
                finally:
                    # A pending recording is now tracked by Saves. No untracked gap at exit.
                    if self.media is media:
                        self.media = None
            await asyncio.gather(*tasks, return_exceptions=True)
            released = await mirror.close()
            if released is False and not self.closing:
                with self._selection_lock:
                    if self.current(gen) or (not self.enabled and target == self.target):
                        self.reason = STOP_UNCONFIRMED
                        if self.current(gen) and self.live_path and mirror.owned and not keep_tunnel:
                            self.previous_stream = mirror.s._shared_session_id, mirror.audio_owned
            elif released and target and mirror.owned:
                self.share_pending.emit(target, False)
            return released

        # A stop arriving while a failing stream is already unwinding must
        # not interrupt the ownership check or orphan its input devices.
        return await finish_cleanup(finish())

    def request_scan(self):
        if self.enabled or self.closing or self.minimized or not self.loop or self.loop.is_closed():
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
        from iphonedesk.device import pairing, wireless
        from iphonedesk.device.profile import NotReady

        def report_usb(phone):
            with self._selection_lock:
                if self.generation != gen or self.enabled or self.closing:
                    return
                self._diagnostics.scan = Scan(usb=Code.OK)
            self.usb_ready.emit(gen, phone)

        try:
            pairing.require_ready()
            phones, hint, scan = await asyncio.wait_for(wireless.discover(on_usb=report_usb), 6)
        except Exception as exc:  # noqa: BLE001 - no device data or network errors in the UI
            phones = []
            hint = str(exc) if isinstance(exc, NotReady) else "기기를 찾지 못했습니다. 새로고침하세요."
            code = failure_code(exc)
            scan = Scan(code, code)
        with self._selection_lock:
            if self.generation != gen or self.enabled or self.closing:
                return
            self._diagnostics.scan = scan
        self.discovered.emit(gen, phones, hint)

    async def session(self, gen):
        from iphonedesk.connection import ConnectionAttempt
        from iphonedesk.device import pairing
        from iphonedesk.recovery import RETRY_DELAYS, RETRYING

        pairing.require_ready()
        with self._selection_lock:
            request = ConnectionAttempt(self, gen)
            waiting = self.wait_path is not None
        message = None
        async with self._wait_limit(gen) if waiting else contextlib.nullcontext():
            if request.retry:
                if waiting:
                    if not self._reconnecting(gen):
                        return
                else:
                    self.say("loading", RETRYING, gen)
                await asyncio.sleep(RETRY_DELAYS[request.retry - 1])
                if not self.current(gen) or self.minimized or not (waiting or self.auto_reconnect):
                    return
                if waiting and self.wait_path != (self.transport, self.target, self.view_only):
                    return
            message = await request.run()
        if message:
            with self._selection_lock:
                if self.current(gen):
                    self.reason = message
                    if request.transport in ("allow", "register"):
                        self._diagnostics.finish(gen, Code.OK)
                    if request.transport == "register":
                        self.transport = "wifi"

    async def _wait_for_change(self, gen):
        # A delayed call_soon_threadsafe from an older selection can wake the
        # worker after the new one has started. Only the generation is authoritative.
        while gen == self.generation and not self.closing:
            await self.wakeup.wait()
            self.wakeup.clear()

    async def _wait_at_picker(self, gen):
        # Import the iOS stack on the worker, before the first scan starts its timeout.
        from iphonedesk.device import pairing
        from iphonedesk.device.profile import NotReady

        self.last_status = None
        try:
            interrupted = pairing.recover_interrupted()
        except NotReady:
            interrupted = True
            notice = pairing.RECOVERY_FAILED
        else:
            notice = pairing.INTERRUPTED
        if interrupted:
            with self._selection_lock:
                if gen == self.generation:
                    self.reason = notice
        if not self._manual_wait:
            self.say("pause", self.reason or READY, gen)
        if gen == 0 and self.pool is not None and not self.closing:
            # Load the tunnel code while discovery waits for USB and Wi-Fi replies.
            # This idle decoder thread opens no connection. The selected transport
            # still imports the module itself so any import failure is reported there.
            self.pool.submit(import_module, "pymobiledevice3.remote.userspace_tunnel")
        try:
            await self._wait_for_change(gen)
        finally:
            if self.scan_task is not None:
                self.scan_task.cancel()
                await asyncio.gather(self.scan_task, return_exceptions=True)
                self.scan_task = None

    async def _run_session(self, gen):
        from iphonedesk.recovery import next_attempt

        failure = None
        error = None
        session = asyncio.create_task(self.session(gen))
        changed = asyncio.create_task(self._wait_for_change(gen))
        try:
            done, _ = await asyncio.wait((session, changed), return_when=asyncio.FIRST_COMPLETED)
            if session in done and self.current(gen):
                await session
        except Exception as exc:  # noqa: BLE001 - show only sanitized session failures
            if self.current(gen):
                error = exc
                failure = status_for(exc, self.transport)
        finally:
            # Even cancellation of the worker itself must drain the tunnel and stream.
            session.cancel()
            changed.cancel()
            await asyncio.gather(session, changed, return_exceptions=True)
        code = failure_code(error)
        with self._selection_lock:
            if self.generation == gen:
                if self.current(gen):
                    # A first frame already consumed the attempt, even if the stream then failed.
                    self._diagnostics.finish(gen, code)
                retry = 0 if self._manual_wait else next_attempt(self, error)
                if self.reason == STOP_UNCONFIRMED and self.previous_stream is None:
                    retry = 0
                self.wait_mode = "off"
                if retry:
                    self.generation += 1
                    self.retry = retry
                    self.reason = ""
                    self.receive_token = None
                    self.frames.clear()
                    self.running = False
                    return
                self._clear_wait()
                self.enabled = False
                self.retry = 0
                if failure and not self.reason and not self._manual_wait:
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
            self.saves.close()
            self.finished.emit()
