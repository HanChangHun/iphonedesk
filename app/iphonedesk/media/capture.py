"""Bounded capture workers. Only an explicit save can move replay data out of memory."""

import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor

import av

from iphonedesk.media.diagnostics import Event
from iphonedesk.media.movie import Movie, ReportError, export_replay

HISTORY_MS = 30_000
MEMORY_LIMIT = 96 * 1024 * 1024
SAVED = "영상을 저장했습니다. 메뉴에서 저장 폴더를 열 수 있습니다."
REPORT_SAVED = "영상과 진단 ZIP을 저장했습니다. 공유하기 전에 영상을 확인하세요."
REPORT_FAILED = "영상은 저장했지만 진단 ZIP을 만들지 못했습니다. 디스크 공간을 확인하세요."
WRITE_FAILED = "영상을 저장하지 못했습니다. 저장 폴더와 디스크 공간을 확인하세요."
BUFFER_FAILED = "최근 화면을 보관하지 못해 버퍼를 비웠습니다."
NOT_READY = "아직 저장할 화면이 없습니다. 잠시 후 다시 시도하세요."
BUSY = "이전 파일을 저장하고 있습니다. 잠시 후 다시 시도하세요."
PNG_SAVED = "원본 크기 PNG를 저장했습니다. 메뉴에서 저장 폴더를 열 수 있습니다."
PNG_FAILED = "스크린샷을 저장하지 못했습니다. iPhone 화면 상태와 저장 폴더를 확인하세요."


class ReplayRing:
    """The time and memory bounds apply together. All samples are independent JPEGs."""

    def __init__(self, limit=MEMORY_LIMIT):
        self.limit = limit
        self.size = 0
        self.frames = deque()
        self.events = deque(maxlen=8192)

    def trim(self, now):
        while self.frames and (self.frames[0].at < now - HISTORY_MS or self.size > self.limit):
            self.size -= len(self.frames.popleft().source)
        cutoff = self.frames[0].at if self.frames else now - HISTORY_MS
        while self.events and self.events[0].at < cutoff:
            self.events.popleft()

    def add(self, sample):
        self.frames.append(sample)
        self.size += len(sample.source)
        self.trim(sample.at)

    def snapshot(self, end):
        self.trim(end)
        samples = tuple(s for s in self.frames if s.at < end)
        events = tuple(e for e in self.events if samples and samples[0].at <= e.at <= end)
        return samples, events

    def clear(self):
        self.frames.clear()
        self.events.clear()
        self.size = 0


class Saves:
    """Track outstanding writes even after the session or the Qt window has ended."""

    def __init__(self, notify):
        self.notify = notify
        self.workers = ThreadPoolExecutor(max_workers=2, thread_name_prefix="Media export")
        self.lock = threading.Lock()
        self.busy = set()

    def submit(self, name, work, success, failure):
        with self.lock:
            if name in self.busy:
                return False
            self.busy.add(name)

        def run():
            try:
                path = work()
            except ReportError as exc:
                self.notify(REPORT_FAILED, exc.path)
            except Exception:  # noqa: BLE001 - never send paths or OS errors to diagnostics
                self.notify(failure, None)
            else:
                self.notify(success, path)
            finally:
                with self.lock:
                    self.busy.remove(name)

        self.workers.submit(run)
        return True

    def pending(self, name=None):
        with self.lock:
            return bool(self.busy) if name is None else name in self.busy

    def close(self):
        self.workers.shutdown(wait=True)


class Capture:
    """One writer per mode. Slow encoders drop samples without blocking decoding or input."""

    def __init__(self, folder, options, replay, saves):
        self.folder, self.options, self.saves = folder, options, saves
        self.ring = ReplayRing() if replay else None
        self.scaler = av.video.reformatter.VideoReformatter() if replay else None
        self.movie = None if replay else Movie(folder, options)
        self.events = deque(maxlen=8192)
        self.lock = threading.Lock()
        self.slots = threading.BoundedSemaphore(2)
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="Replay" if replay else "MP4")
        self.last = None
        self.frozen_at = None
        self.due = 0.0
        self.failed = self.closed = False

    @property
    def success(self):
        return REPORT_SAVED if self.options.report else SAVED

    def sent(self, now, kind, paths):
        if self.closed or self.frozen_at is not None or not (self.options.touches or self.options.report):
            return
        event = Event.sent(now, kind, paths, touches=self.options.touches)
        if event:
            if self.ring:
                with self.lock:
                    self.ring.events.append(event)
            else:
                self.events.append(event)

    def offer(self, sample, *, still=False):
        if self.closed or self.failed or self.frozen_at is not None:
            return
        if self.ring:
            with self.lock:
                self.ring.trim(sample.at)
        gap = 1000 / (12 if self.ring else 30)
        if sample.at < self.due:
            return
        if (
            still
            and self.last is not None
            and sample.at - self.last < (100 if self.options.metrics or self.options.touches else 500)
        ):
            return
        if not self.slots.acquire(blocking=False):
            return
        self.last = sample.at
        # Stay on the original cadence across small variations in delivery time,
        # but never try to encode a backlog after a stall.
        self.due = max(self.due + gap, sample.at + gap * 0.5) if self.due else sample.at + gap
        events = tuple(self.events)
        self.events.clear()
        self.worker.submit(self._write, sample, events)

    def _write(self, sample, events):
        try:
            if self.failed:
                return
            if self.ring:
                image = sample.compressed(self.scaler)
                with self.lock:
                    if not self.closed:
                        self.ring.add(image)
            else:
                self.movie.write(sample, events)
        except Exception:  # noqa: BLE001 - optional media must never take down mirroring
            self.failed = True
        finally:
            self.slots.release()

    def freeze(self, now):
        if self.frozen_at is None:
            self.frozen_at = now

    def expire(self, now):
        if self.frozen_at is None or not self.ring:
            return False
        with self.lock:
            self.ring.trim(now)
        return self.last is None or now - self.last > HISTORY_MS

    def save_recent(self, end):
        if self.closed or self.failed or not self.ring:
            return NOT_READY
        with self.lock:
            # A paused session may save only what is still in the window at
            # the time of the click. Never stretch the last picture to now.
            self.ring.trim(end)
            if self.frozen_at is not None:
                end = min(end, self.frozen_at)
            samples, events = self.ring.snapshot(end)
        if not samples:
            return NOT_READY
        if not self.saves.submit(
            "replay",
            lambda: export_replay(self.folder, self.options, samples, events, end),
            self.success,
            WRITE_FAILED,
        ):
            return BUSY
        return "최근 화면을 저장하고 있습니다."

    def stop(self, end):
        if self.closed:
            return
        self.closed = True
        self.worker.shutdown(wait=False, cancel_futures=self.ring is not None)
        if self.ring:
            with self.lock:
                self.ring.clear()
            if self.failed:
                self.saves.notify(BUFFER_FAILED, None)
            return
        events = tuple(self.events)
        self.events.clear()

        def finish():
            self.worker.shutdown(wait=True)
            try:
                if self.failed:
                    raise OSError("Video encoder failed")
                return self.movie.finish(end, events)
            finally:
                self.movie.close()

        # A new recording is blocked only while the old one is being finalized.
        self.saves.submit("record", finish, self.success, WRITE_FAILED)
