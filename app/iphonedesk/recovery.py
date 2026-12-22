"""Keep video recovery on the current tunnel separate from reconnecting the phone."""

import asyncio
import time

import av
from pymobiledevice3.remote.core_device.display_service import DisplayService, is_media_in_use_error

from iphonedesk.device.link import TRANSPORT_ERRORS, LinkLost, NotReady, owned_sessions
from iphonedesk.media.session import native_png

RETRY_DELAYS = (1, 2, 4, 8, 12)
RETRYING = "같은 iPhone에 재연결 중…"
DISCONNECTED = "iPhone 연결이 끊겼습니다."


def next_attempt(engine, error):
    """Only a previously live, explicit selection may enter the bounded retry loop."""
    if (
        not engine.auto_reconnect
        or not engine.target
        or engine.closing
        or engine.transport not in ("usb", "wifi")
        or engine.live_path != (engine.transport, engine.target, engine.view_only)
        or engine.retry >= len(RETRY_DELAYS)
    ):
        return 0
    if isinstance(error, LinkLost) or (engine.retry and isinstance(error, (*TRANSPORT_ERRORS, TimeoutError))):
        return engine.retry + 1
    return 0


def decode_still(data):
    image = av.CodecContext.create("png", "r").decode(av.Packet(data))[0]
    return image.reformat(format="bgra"), image.width, image.height, 0


class VideoRecovery:
    """Try the same HD subscription first. Optional stills never enter control or recording."""

    def __init__(self, engine, mirror, gen):
        self.engine, self.mirror, self.gen = engine, mirror, gen

    async def check_sleep(self):
        """Bound silent sleep by a live display query, not the last video packet."""
        revision = self.mirror.cover.revision
        try:
            sleeping = await asyncio.wait_for(self.mirror.sleeping_display(), 2)
        except (*TRANSPORT_ERRORS, OSError) as exc:
            raise LinkLost(DISCONNECTED) from exc
        if not sleeping and self.mirror.cover.revision == revision and self.engine.can_wake():
            raise NotReady("iPhone 화면 상태를 확인하지 못했습니다. 다시 연결해 주세요.")

    async def check_owner(self):
        mirror, stream = self.mirror, self.mirror.s
        async with DisplayService(stream._rsd) as service:
            mirror.ensure_session()
            status = await service.get_media_stream_server_status()
        mirror.ensure_session()
        rows = status.get("sessions") if isinstance(status, dict) else None
        if rows != [] and not owned_sessions(rows, stream._shared_session_id, mirror.audio_owned):
            raise NotReady("기존 화면 공유 상태를 확인할 수 없습니다.")

    async def still(self):
        m, e = self.mirror, self.engine
        rev = m.cover.revision

        def valid():
            return (
                e.current(self.gen)
                and e.paused
                and e.allow_stills
                and not e.minimized
                and m.cover.revision == rev
                and m.cover.awake
                and not m.cover.standby
                and m.cover.visible is False
            )

        if not valid():
            return
        try:
            data = await asyncio.wait_for(native_png(m.s._rsd, valid), 1.6)
            if data and valid():
                frame = await e.loop.run_in_executor(e.pool, decode_still, data)
                if valid():
                    e.preview = (time.monotonic(), rev, frame)
        except Exception:  # noqa: BLE001 - unsupported still capture cannot block the HD retry
            e.preview = None

    async def wait_for_media(self):
        # A busy media service does not tell us whether a call is active.
        # Keep checking HD even if the user declined temporary stills.
        for _ in range(5):
            self.mirror.ensure_session()
            start = time.monotonic()
            await self.still()
            await asyncio.sleep(max(0, 1.0 - (time.monotonic() - start)))

    async def restart(self):
        m, stream = self.mirror, self.mirror.s
        for attempt in range(3):
            while self.engine.current(self.gen):
                try:
                    await asyncio.wait_for(self.check_owner(), 3)
                    m.ensure_session()
                    m.need_refresh = True
                    await asyncio.wait_for(stream._ensure_fresh_stream(force=True), 8)
                    m.ensure_session()
                    await asyncio.wait_for(stream._stream_ready.wait(), 6)
                    m.ensure_session()
                    stream._device_silent = False
                    return
                except Exception as exc:
                    if is_media_in_use_error(exc):
                        await self.wait_for_media()
                        continue
                    if isinstance(exc, (*TRANSPORT_ERRORS, OSError)):
                        if isinstance(exc, TimeoutError) and attempt < 2:
                            await asyncio.sleep(1)
                            break
                        raise LinkLost(DISCONNECTED) from exc
                    raise
            else:
                return
        raise LinkLost(DISCONNECTED)
