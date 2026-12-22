"""Consent for media belongs to one live generation and one uninterrupted visible app."""

import asyncio

from pymobiledevice3.remote.core_device.screen_capture_service import ScreenCaptureService

from iphonedesk.device.clipboard import publish_screenshot
from iphonedesk.media import State, audio
from iphonedesk.media.capture import (
    BUSY,
    PNG_COPY_FAILED,
    PNG_FAILED,
    PNG_FILE_FAILED,
    PNG_SAVED,
    PNG_SAVED_COPIED,
    Capture,
)
from iphonedesk.media.diagnostics import Meter, clock_ms
from iphonedesk.media.movie import Sample, save_png

UNAVAILABLE = "잠금을 풀고 새 화면이 보이면 다시 시도하세요."
STOPPED = "녹화와 오디오를 멈췄습니다."


async def native_png(rsd, valid):
    """Ask iOS for its original pixels, independent of the preview, DPI and video quality."""
    async with ScreenCaptureService(rsd) as service:
        display = await service.active_display_unique_id()
        if not valid():
            return None
        reply = await service.capture_screenshot(display_unique_id=display, requested_format="png")
        data = reply["image"]
    if not valid():
        return None
    if (
        not isinstance(data, bytes)
        or not 32 < len(data) <= 64 * 1024 * 1024
        or not data.startswith(b"\x89PNG\r\n\x1a\n")
        or data[-8:-4] != b"IEND"
    ):
        raise ValueError("Invalid PNG")
    return data


def export_png(folder, data, clipboard, valid):
    """Use the same native pixels for both outputs, even if one destination fails."""
    if clipboard is None:
        return PNG_SAVED, save_png(folder, data)
    try:
        copied = publish_screenshot(data, *clipboard, valid)
    except Exception:  # noqa: BLE001 - clipboard errors must not prevent saving the file
        copied = False
    try:
        path = save_png(folder, data)
    except (OSError, RuntimeError, ValueError):
        return (PNG_FILE_FAILED if copied else PNG_FAILED), None
    return (PNG_SAVED_COPIED if copied else PNG_COPY_FAILED), path


class MediaSession:
    def __init__(self, engine, mirror, generation):
        self.engine, self.mirror, self.gen = engine, mirror, generation
        self.saves = engine.saves
        self.capture = None
        self.sound = "off"
        self.playback = self.screenshot = None
        self.latest = None
        self.meter = Meter()
        self.closed = False
        mirror.on_sent = self.sent
        mirror.cover.on_media = self.revoke

    def visible(self):
        cover = self.mirror.cover
        return bool(
            not self.closed
            and self.engine.current(self.gen)
            and self.engine.running
            and not self.engine.paused
            and cover.visible is False
            and cover.awake
            and not cover.standby
        )

    def ready(self):
        return self.visible() and self.latest is not None and self.engine.picture_current()

    def changed(self):
        state = State(recording=self.capture is not None, sound=self.sound)
        self.engine.media_changed.emit(self.gen, state)

    def message(self, text):
        self.engine.media_notice.emit(self.gen, text)

    def sent(self, kind, paths=()):
        if self.capture is not None and self.visible():
            self.capture.sent(clock_ms(), kind, paths)
        if kind == "lock":
            self.revoke()

    def observe(self, frame, revision, start, skipped):
        if revision != self.mirror.cover.revision or not self.visible():
            return
        now = clock_ms()
        self.latest = frame
        self.meter.add(now, now - start, skipped)
        if self.capture is not None:
            self.offer(now, still=False)

    def offer(self, now, *, still):
        source, _, _, turn = self.latest
        viewport = self.engine.viewport
        offset = viewport[1] if viewport else 0
        sample = Sample(now, source, (turn + offset) % 360, self.meter.read(now))
        self.capture.offer(sample, still=still)

    async def watch(self):
        while self.engine.current(self.gen):
            await asyncio.sleep(0.10)
            if self.capture is None:
                continue
            if self.capture.failed:
                self.stop("record")
            elif self.ready():
                self.offer(clock_ms(), still=True)

    def request(self, action, enabled, folder, options, revision, clipboard=None):
        if self.closed or not self.engine.current(self.gen) or revision != self.mirror.cover.revision:
            return
        if not enabled:
            self.stop(action)
            return
        if not self.ready():
            self.message(UNAVAILABLE)
            return
        if action == "record":
            if self.capture is not None:
                return
            if self.saves.pending("record"):
                self.message(BUSY)
                return
            self.capture = Capture(folder, options, self.saves)
            self.offer(clock_ms(), still=False)
            self.changed()
        elif action == "png":
            if self.screenshot is not None or self.saves.pending("png"):
                self.message(BUSY)
                return
            self.screenshot = asyncio.create_task(self.take_png(folder, revision, clipboard))
            self.screenshot.add_done_callback(self.finished)
        elif action == "audio" and self.playback is None:
            self.sound = "starting"
            self.changed()
            self.playback = asyncio.create_task(self.listen(revision))
            self.playback.add_done_callback(self.finished)

    def finished(self, task):
        # Cancellation may precede the coroutine's first instruction.
        if task is self.playback:
            self.sound = "off"
            self.playback = None
            self.changed()
        if task is self.screenshot:
            self.screenshot = None

    async def take_png(self, folder, revision, clipboard):
        def valid():
            return self.ready() and self.mirror.cover.revision == revision

        try:
            data = await asyncio.wait_for(native_png(self.mirror.s._rsd, valid), 5)
            if data and valid():
                self.saves.submit("png", lambda: export_png(folder, data, clipboard, valid), PNG_FAILED)
            elif self.engine.current(self.gen):
                self.message(UNAVAILABLE)
        except Exception:  # noqa: BLE001 - do not expose device or file information
            self.message(PNG_FAILED)

    async def listen(self, revision):
        def valid():
            return self.visible() and self.mirror.cover.revision == revision and self.sound != "off"

        def started():
            self.sound = "on"
            self.changed()

        try:
            await audio.play(self.mirror, valid, started)
        except Exception:  # noqa: BLE001 - no audio exception may stop the stream
            if valid():
                self.message(audio.AUDIO_FAILED)

    def stop(self, action):
        if action == "record" and self.capture is not None:
            self.capture.stop(clock_ms())
            self.capture = None
        elif action == "audio" and self.playback is not None:
            self.sound = "off"
            self.playback.cancel()
        self.changed()

    def revoke(self):
        active = self.capture is not None or self.sound != "off"
        self.engine.preview = None
        self.latest = None
        self.meter = Meter()
        if self.capture is not None:
            self.stop("record")
        if self.playback:
            self.stop("audio")
        if self.screenshot:
            self.screenshot.cancel()
        if active and not self.closed:
            self.message(STOPPED)

    async def close(self):
        self.closed = True
        self.mirror.cover.on_media = self.mirror.on_sent = None
        tasks = [t for t in (self.playback, self.screenshot) if t is not None]
        self.revoke()
        await asyncio.gather(*tasks, return_exceptions=True)
