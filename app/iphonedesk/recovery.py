"""Keep video recovery on the current tunnel separate from reconnecting the phone."""

import asyncio

from pymobiledevice3.remote.core_device.display_service import DisplayService, is_media_in_use_error

from iphonedesk.device.link import TRANSPORT_ERRORS, LinkLost, NotReady, owned_sessions
from iphonedesk.diagnostics import Code

RETRY_DELAYS = (1, 2, 4, 8, 12)
RETRYING = "같은 iPhone에 재연결 중…"
DISCONNECTED = "iPhone 연결이 끊겼습니다."


class MediaBusy(NotReady):
    """Camera or microphone is in use on the iPhone (CoreDevice 9022)."""


def next_attempt(engine, error):
    """A pending media wait may lose its tunnel before the first live frame."""
    waiting = engine.wait_path is not None
    path = engine.wait_path if waiting else engine.live_path
    if (
        not engine.enabled
        or engine.minimized
        or not (waiting or engine.auto_reconnect)
        or not engine.target
        or engine.closing
        or engine.transport not in ("usb", "wifi")
        or path != (engine.transport, engine.target, engine.view_only)
        or engine.retry >= len(RETRY_DELAYS)
    ):
        return 0
    if isinstance(error, LinkLost) or (
        (waiting or engine.retry) and isinstance(error, (*TRANSPORT_ERRORS, TimeoutError))
    ):
        return engine.retry + 1
    return 0


class VideoRecovery:
    """Try the same HD subscription first, handing media conflicts back to the engine."""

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

    async def restart(self):
        m, stream = self.mirror, self.mirror.s
        timeouts = 0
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
                    raise MediaBusy(code=Code.MEDIA_BUSY) from exc
                elif isinstance(exc, TimeoutError) and timeouts < 2:
                    timeouts += 1
                    await asyncio.sleep(1)
                elif isinstance(exc, (*TRANSPORT_ERRORS, OSError)):
                    raise LinkLost(DISCONNECTED) from exc
                else:
                    raise
