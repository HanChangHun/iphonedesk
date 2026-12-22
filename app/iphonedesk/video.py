"""Per-stream video decoding, liveness checks and recovery scheduling."""

from iphonedesk.device.link import VIDEO_QUEUE_SIZE, LinkLost, NotReady
from iphonedesk.device.picture import DetailRefresh, Render
from iphonedesk.inputs import INPUT_TTL

REFRESH_LEAD = 0.6
MIN_REFRESH_INTERVAL = 1.0
POLL_INTERVAL = 0.6


class StreamInterrupted(NotReady):
    """Screen media stopped. The authenticated tunnel may still be alive."""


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

    def receiving(self):
        """A recent frame cannot overrule a known transport or decoder failure."""
        task = self.s._active_recv_task
        subscriber = self.s._subscribers.get(self.q)
        return bool(
            task is not None
            and not task.done()
            and not self.s._device_disconnected.is_set()
            and not self.s._device_silent
            and subscriber is not None
            and not subscriber.needs_key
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
            and self.receiving()
        )


class Playback:
    """Keep recovery timing and HEVC state local to one video subscription."""

    def __init__(self, mirror, now):
        self.s, self.q = mirror.s, mirror.q
        self.idle = IdleFrame(mirror)
        self.render = Render()
        self.detail = DetailRefresh()
        self.key = False
        self.first = self.last_ok = self.last_healthy = now
        self.last_refresh = now - MIN_REFRESH_INTERVAL
        self.last_sleep = None

    def _check_stream(self, now, loop_time, running):
        if running and self.idle.quiet():
            self.last_healthy = now
        if running and now - self.last_healthy > 7:
            raise StreamInterrupted("새 화면이 없어 공유가 끝났습니다. 다시 연결하세요.")
        if self.s._device_disconnected.is_set():
            raise LinkLost("iPhone 연결이 끊겼습니다.")
        if (
            self.s._device_silent
            or self.s._active_recv_task is None
            or loop_time - max(self.s._last_packet_t, self.s._stream_started_t, self.last_sleep or 0) > 4
        ):
            raise StreamInterrupted("iPhone 연결이 끊겼습니다.")
        if self.s._active_recv_task.done():
            raise StreamInterrupted("영상 스트림이 중단되었습니다.")
        if running and now - self.last_healthy > 3.5 and self.s._subscribers[self.q].needs_key:
            raise StreamInterrupted("영상 수신이 중단되었습니다. 다시 연결해 주세요.")
        if not running and now - self.first > 8:
            raise NotReady("화면을 기다리고 있습니다. iPhone 잠금을 풀어 주세요.")

    def _refresh(self, now, reason):
        self.s._request_recovery_idr(reason=reason)
        self.last_refresh = now
        self.detail.requested()

    def poll(self, now, loop_time, *, running, viewing, view_only, sleeping=False):
        """Return the time until the next health, recovery or quality check."""
        # A sleeping phone may stop sending video. Restarting the stream here
        # would detach the HID service the user needs to wake the same phone.
        if sleeping:
            self.last_sleep = loop_time
            self.last_healthy = now
        self._check_stream(now, loop_time, running)
        if sleeping:
            return POLL_INTERVAL
        if not running:
            return POLL_INTERVAL
        if self.idle.confirmed(now):
            # Reading a still picture needs only an occasional keyframe.
            due = max(self.last_ok, self.last_refresh) + 10.0
        else:
            delay = 2.0 if view_only or not viewing else INPUT_TTL - REFRESH_LEAD
            due = max(self.last_ok + delay, self.last_refresh + MIN_REFRESH_INTERVAL)
        if now >= due:
            self._refresh(now, "desktop-wait")
            return POLL_INTERVAL

        wait = min(POLL_INTERVAL, due - now)
        # Restore detail once motion settles. Loss recovery takes priority.
        if (
            viewing
            and self.q.empty()
            and not self.s._subscribers[self.q].needs_key
            and not getattr(self.s, "_rtp_cur_frame_pkts", 0)
        ):
            delay = self.detail.delay(now, max(self.last_refresh, getattr(self.s, "_last_refresh_t", 0)))
            if delay == 0:
                self._refresh(now, "desktop-detail")
            elif delay is not None:
                wait = min(wait, delay)
        return wait

    async def decode(self, packet, viewport, loop, pool):
        packets = decode_batch(self.q, packet)
        if not packets:
            return None
        # Packets that arrive during decoding belong to a later picture.
        snapshot = self.idle.snapshot()
        self.idle.decoded = None
        self.render.viewport = viewport
        frame = await loop.run_in_executor(
            pool, self.render.draw, packets, self.s._display_size, self.s._display_rotation
        )
        if frame is not None:
            self.idle.decoded = snapshot
            self.key = packets[-1][4] != 1
        return frame

    def delivered(self, now):
        self.last_ok = self.last_healthy = now
        self.detail.picture(now, moving=self.render.moving, reduced=self.render.reduced, key=self.key)

    def decoder_failed(self, now, loop_time):
        self.s._subscribers[self.q].mark_needs_key(loop_time)
        if now - self.last_refresh >= MIN_REFRESH_INTERVAL:
            self._refresh(now, "desktop-decoder")
        self.render = Render()
        self.detail = DetailRefresh()
