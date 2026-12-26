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

from iphonedesk.device.profile import NotReady
from iphonedesk.diagnostics import Code, ConnectionLog, Scan, Stage
from iphonedesk.inputs import INPUT_TTL, InputQueue
from iphonedesk.media.capture import Saves
from iphonedesk.media.diagnostics import clock_ms

READY = "연결할 iPhone을 선택하세요."
STOP_UNCONFIRMED = "공유가 끝났는지 iPhone의 기기 허브에서 확인하세요."


def failure_code(error):
    from pymobiledevice3.remote.core_device.display_service import is_media_in_use_error

    from iphonedesk.device.link import LinkLost, pairing_issue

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

    from iphonedesk.device import pairing, wireless
    from iphonedesk.device.link import pairing_issue

    if isinstance(e, NotReady):
        return str(e)
    if transport == "pair":
        return pairing.FAILED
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
    pairing_step = Signal(int, str, str)
    paired = Signal(int, str, str)
    share_pending = Signal(str, bool)
    input_result = Signal(int, str, bool, str)
    finished = Signal()
    phone_copy = Signal(object)
    receiving_error = Signal(object)
    media_changed = Signal(int, object)
    media_notice = Signal(int, str)
    file_result = Signal(str, object)
    video_changed = Signal(int, bool)

    def __init__(self):
        super().__init__()
        self.enabled = False
        self.view_only = False
        self.minimized = False
        self.input_cutoff = float("-inf")
        self.frame_time = 0.0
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
        self.preview = None
        self.allow_stills = False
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
        self.scan_task = None
        self._pairing_review = None
        self._saved_pairing = None
        self.thread = threading.Thread(target=self.run, name="iPhoneDesk", daemon=True)
        self.wakeup = None
        self.last_status = None
        self.reason = ""

    def current(self, gen):
        return gen == self.generation and self.enabled and not self.closing

    async def review_pairing(self, gen, name):
        """Wait for the PC to approve this exact phone after the iPhone accepted the code."""
        decision = asyncio.get_running_loop().create_future()
        self._pairing_review = decision
        try:
            self.pairing_step.emit(gen, "review", name)
            await decision
        finally:
            self._pairing_review = None

    def approve_pairing(self, gen):
        def accept():
            decision = self._pairing_review
            if (
                self.current(gen)
                and self.transport == "pair"
                and decision is not None
                and not decision.done()
            ):
                decision.set_result(None)

        if self.loop and self.current(gen):
            with contextlib.suppress(RuntimeError):
                self.loop.call_soon_threadsafe(accept)

    def commit_pairing(self, gen, keep):
        """Order the in-memory commit and its receipt against cancellation. All writes are done."""
        with self._selection_lock:
            if not self.current(gen) or self.transport != "pair":
                return False
            keep()
            self._saved_pairing = gen
            self._diagnostics.finish(gen, Code.OK)
            return True

    def take_late_pairing_notice(self):
        """A selection change can discard the success signal after the record was committed."""
        with self._selection_lock:
            saved, self._saved_pairing = self._saved_pairing, None
            return saved is not None and saved != self.generation

    def connection_report(self):
        with self._selection_lock:
            return self._diagnostics.report()

    def connection_stage(self, gen, stage):
        with self._selection_lock:
            self._diagnostics.stage(gen, stage)

    def say(self, state, message, gen=None):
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
            self.preview = None
            self.allow_stills = False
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
        self.refresh_receiving()

    def refresh_receiving(self):
        """Restart from a new baseline without changing the user's auto-copy preference."""
        self._copy_epoch = object()
        receiver, loop = self.receiver, self.loop
        if receiver and loop and not loop.is_closed():
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(receiver.changed.set)

    def receiving(self, gen):
        token, epoch = self.receive_token, self._copy_epoch
        commands = self.control
        if (
            token is not None
            and self.current(gen)
            and self.running
            and not self.paused
            and not self.view_only
            and not (commands and commands.controlling)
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

    def can_control(self, gen, stamp=None):
        if (
            not self.current(gen)
            or not self.running
            or self.paused
            or self.view_only
            or self.minimized
            or (stamp is not None and stamp <= self.input_cutoff)
            or (
                self.inputs is not None
                and self.frame_revision is not None
                and self.inputs.mirror.cover.revision != self.frame_revision
            )
        ):
            return False
        return self.picture_current()

    def media_request(self, gen, action, enabled, folder, options, *, clipboard=None):
        media = self.media
        if media is not None and media.gen == gen and self.current(gen) and self.running:
            revision = media.mirror.cover.revision
            with contextlib.suppress(RuntimeError):
                self.loop.call_soon_threadsafe(
                    media.request, action, enabled, folder, options, revision, clipboard
                )

    def picture_current(self):
        idle = self.idle_frame
        if idle is not None and not idle.receiving():
            return False
        now = time.monotonic()
        return (
            not self.frame_time
            or now - self.frame_time <= INPUT_TTL
            or (idle is not None and idle.confirmed(now))
        )

    def pause_video(self, gen):
        if not self.current(gen) or self.paused:
            return
        self.paused = True
        self.input_cutoff = time.monotonic()
        self.frames.clear()
        self.receive_token = None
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
        while self.current(gen):
            viewing = not self.minimized
            now = time.monotonic()
            if self.media is not None and m.cover.refresh_pending:
                await m.refresh_cover()
                continue
            sleeping = self.can_wake()
            if sleeping:
                self.pause_video(gen)
                if now >= sleep_probe:
                    # A quiet UDP connection alone cannot tell us the phone is still here.
                    await VideoRecovery(self, m, gen).check_sleep()
                    sleep_probe = now + 5
                    continue
            if (
                self.media is not None
                and self.running
                and now - self.frame_time > INPUT_TTL
                and not video.idle.confirmed(now)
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
            self.frame_time = time.monotonic()
            self.frame_revision = revision
            resumed = self.paused
            if resumed:
                self.input_cutoff = self.frame_time
                self.paused = False
                self.preview = None
            video.delivered(self.frame_time)
            if self.control is not None:
                self.control.observe(frame, video.render.moving, revision)
            skipped = bool(self.frames)
            self.frames.append(frame)
            self.received += 1
            first = not self.running
            if first:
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
            self.say("live", transport + "  ·  iOS " + version, gen)
        elif resumed:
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

    async def stream(self, rsd, gen, version):
        from iphonedesk.commands.control import Commands
        from iphonedesk.device.clipboard import Receiver
        from iphonedesk.device.link import Mirror
        from iphonedesk.media.session import MediaSession

        with self._selection_lock:
            if not self.current(gen):
                return
            self._diagnostics.stage(gen, Stage.OPEN)
            target, view_only = self.target, self.view_only
        m = Mirror(rsd)
        m.previous_stream = self.previous_stream
        m.session_valid = lambda: self.current(gen)
        m.view_only = view_only
        if target:
            m.on_open = lambda: self.share_pending.emit(target, True)
        self.frame_time = 0.0
        self.frame_revision = None
        monitor = None
        monitor_media = None
        tasks = []
        try:
            self.say(
                "loading",
                "보기 전용으로 연결 중…" if view_only else "화면과 터치 연결 중…",
                gen,
            )
            await asyncio.wait_for(m.start(), 16)
            if not self.current(gen):
                return
            self.connection_stage(gen, Stage.FRAME)
            self.media = MediaSession(self, m, gen)
            monitor_media = asyncio.create_task(self.media.watch())
            tasks.append(asyncio.create_task(self.pump(m, gen, version)))
            tasks.append(asyncio.create_task(self.awake(rsd, gen)))
            if not m.view_only:
                self.inputs = InputQueue(self, m, gen)
                # Invalidate queued input before exposing the wake button, even
                # while the decoder is waiting for its next packet.
                m.cover.on_sleep = lambda: self.pause_video(gen) if self.running else None
                self.control = Commands(self, m, gen)
                tasks.append(asyncio.create_task(self.inputs.run()))
                self.receiver = m.receiver = Receiver(
                    rsd, m.cover, lambda: self.receiving(gen), self.phone_copy.emit, self.receiving_error.emit
                )
                # A clipboard service failure must never terminate screen sharing.
                monitor = asyncio.create_task(self.receiver.run())
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                await t
        finally:
            if monitor is not None:
                tasks.append(monitor)
            if monitor_media is not None:
                tasks.append(monitor_media)
            await self._stop_stream(m, gen, target, tasks)

    async def _stop_stream(self, mirror, gen, target, tasks):
        from iphonedesk.device.link import finish_cleanup

        self.running = False
        self.paused = False
        self.preview = None
        media = self.media
        if self.control is not None:
            self.control.close()
            self.control = None
        self.receive_token = self.receiver = None
        self.idle_frame = self.inputs = None
        self.frames.clear()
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
                        if self.current(gen) and self.live_path and mirror.owned:
                            self.previous_stream = mirror.s._shared_session_id, mirror.audio_owned
            elif released and target and mirror.owned:
                self.share_pending.emit(target, False)

        # A stop arriving while a failing stream is already unwinding must
        # not interrupt the ownership check or orphan its input devices.
        await finish_cleanup(finish())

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
        if request.retry:
            self.say("loading", RETRYING, gen)
            await asyncio.sleep(RETRY_DELAYS[request.retry - 1])
            if not self.current(gen) or not self.auto_reconnect:
                return
        message = await request.run()
        if message:
            with self._selection_lock:
                if self.current(gen):
                    self.reason = message
                    if request.transport in ("allow", "register"):
                        self._diagnostics.finish(gen, Code.OK)
                    if request.transport in ("register", "pair"):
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
                    self._saved_pairing = None
                    self.reason = notice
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
                retry = next_attempt(self, error)
                if retry:
                    self.generation += 1
                    self.retry = retry
                    self.reason = ""
                    self.allow_stills = False
                    self.receive_token = None
                    self.frames.clear()
                    self.running = False
                    return
                self.enabled = False
                self.retry = 0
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
            self.saves.close()
            self.finished.emit()
