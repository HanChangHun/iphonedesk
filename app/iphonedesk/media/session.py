"""Consent for media belongs to one live generation and one uninterrupted visible app."""

import asyncio
from dataclasses import dataclass

from pymobiledevice3.remote.core_device.screen_capture_service import ScreenCaptureService

from iphonedesk.media import audio
from iphonedesk.media.capture import BUSY, PNG_FAILED, PNG_SAVED, Capture
from iphonedesk.media.diagnostics import Meter, clock_ms
from iphonedesk.media.movie import Sample, save_png

UNAVAILABLE = "잠금이 해제된 앱에서 새 화면을 받은 뒤 다시 시도하세요."
STOPPED = "화면 상태가 바뀌어 녹화와 재생을 중지하고 미저장 버퍼를 비웠습니다."


@dataclass(frozen=True, slots=True)
class State:
    recording: bool = False
    buffering: bool = False
    sound: str = "off"
    frozen: bool = False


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


class MediaSession:
    def __init__(self, engine, mirror, generation):
        self.engine, self.mirror, self.gen = engine, mirror, generation
        self.saves = engine.saves
        self.captures = {}
        self.sound = "off"
        self.playback = self.screenshot = None
        self.latest = None
        self.meter = Meter()
        self.closed = False
        mirror.on_sent = self.sent
        mirror.cover.on_media = self.revoke

    def unlocked(self):
        cover = self.mirror.cover
        return bool(
            not self.closed
            and self.engine.current(self.gen)
            and self.engine.running
            and cover.visible is False
            and cover.awake
            and not cover.standby
        )

    def visible(self):
        return self.unlocked() and not self.engine.paused

    def ready(self):
        return self.visible() and self.latest is not None and self.engine.picture_current()

    def changed(self):
        replay = self.captures.get("replay")
        state = State(
            "record" in self.captures,
            replay is not None,
            self.sound,
            replay is not None and replay.frozen_at is not None,
        )
        self.engine.media_changed.emit(self.gen, state)

    def message(self, text):
        self.engine.media_notice.emit(self.gen, text)

    def sent(self, kind, paths=()):
        if self.captures and self.visible():
            now = clock_ms()
            for capture in self.captures.values():
                capture.sent(now, kind, paths)
        if kind == "lock":
            self.revoke()

    def observe(self, frame, revision, start, skipped):
        if revision != self.mirror.cover.revision or not self.visible():
            return
        now = clock_ms()
        self.latest = frame
        self.meter.add(now, now - start, skipped)
        if self.captures:
            self.offer(now, still=False)

    def offer(self, now, *, still):
        source, _, _, turn = self.latest
        viewport = self.engine.viewport
        offset = viewport[1] if viewport else 0
        sample = Sample(now, source, (turn + offset) % 360, self.meter.read(now))
        for capture in self.captures.values():
            capture.offer(sample, still=still)

    async def watch(self):
        while self.engine.current(self.gen):
            await asyncio.sleep(0.10)
            for mode, capture in list(self.captures.items()):
                if capture.failed or capture.expire(clock_ms()):
                    self.stop(mode)
            if self.captures and self.ready():
                self.offer(clock_ms(), still=True)

    def request(self, action, enabled, folder, options, revision):
        if self.closed or not self.engine.current(self.gen) or revision != self.mirror.cover.revision:
            return
        if not enabled:
            self.stop(action)
            return
        if action == "save" and "replay" in self.captures and self.unlocked():
            self.message(self.captures["replay"].save_recent(clock_ms()))
            return
        if not self.ready():
            self.message(UNAVAILABLE)
            return
        if action in ("record", "replay"):
            if action in self.captures:
                return
            if action == "record" and self.saves.pending("record"):
                self.message(BUSY)
                return
            self.captures[action] = Capture(folder, options, action == "replay", self.saves)
            self.offer(clock_ms(), still=False)
            self.changed()
        elif action == "png":
            if self.screenshot is not None or self.saves.pending("png"):
                self.message(BUSY)
                return
            self.screenshot = asyncio.create_task(self.take_png(folder, revision))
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

    async def take_png(self, folder, revision):
        def valid():
            return self.ready() and self.mirror.cover.revision == revision

        try:
            data = await asyncio.wait_for(native_png(self.mirror.s._rsd, valid), 5)
            if data and valid():
                self.saves.submit("png", lambda: save_png(folder, data), PNG_SAVED, PNG_FAILED)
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
        if action in self.captures:
            self.captures.pop(action).stop(clock_ms())
        elif action == "audio" and self.playback is not None:
            self.sound = "off"
            self.playback.cancel()
        self.changed()

    def revoke(self, *, stall=False):
        active = bool(self.captures) or self.sound != "off"
        self.engine.preview = None
        self.latest = None
        self.meter = Meter()
        for action in list(self.captures):
            if stall and action == "replay" and self.unlocked():
                self.captures[action].freeze(clock_ms())
                self.changed()
            else:
                self.stop(action)
        if self.playback:
            self.stop("audio")
        if self.screenshot:
            self.screenshot.cancel()
        if active and not self.closed:
            self.message(
                "영상이 멈추기 전의 기록만 남았습니다. F9로 저장하세요."
                if "replay" in self.captures
                else STOPPED
            )

    async def close(self):
        self.closed = True
        self.mirror.cover.on_media = self.mirror.on_sent = None
        tasks = [t for t in (self.playback, self.screenshot) if t is not None]
        self.revoke()
        await asyncio.gather(*tasks, return_exceptions=True)
