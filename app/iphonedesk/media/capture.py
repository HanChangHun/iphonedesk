"""Bounded workers for screenshots and video recording."""

import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress

from iphonedesk.media.diagnostics import Event
from iphonedesk.media.movie import Movie, ReportError

SAVED = "영상을 저장했습니다."
REPORT_SAVED = "영상과 진단 ZIP을 저장했습니다. 공유 전 영상을 확인하세요."
REPORT_FAILED = "영상만 저장했습니다. 진단 ZIP을 저장할 공간이 있는지 확인하세요."
WRITE_FAILED = "영상 저장에 실패했습니다. 폴더와 남은 공간을 확인하세요."
BUSY = "이전 파일 저장이 끝나면 다시 시도하세요."
PNG_SAVED = "원본 크기로 PNG를 저장했습니다."
PNG_SAVED_COPIED = "PNG를 저장하고 클립보드에 복사했습니다."
PNG_COPY_FAILED = "PNG를 저장했지만 클립보드에 복사하지 못했습니다."
PNG_FILE_FAILED = "클립보드에 복사했지만 PNG를 저장하지 못했습니다."
PNG_FAILED = "스크린샷 저장에 실패했습니다. 화면과 저장 폴더를 확인하세요."


class Saves:
    """Track outstanding writes even after the session or the Qt window has ended."""

    def __init__(self, notify):
        self.notify = notify
        self.workers = ThreadPoolExecutor(max_workers=2, thread_name_prefix="Media export")
        self.lock = threading.Lock()
        self.busy = set()

    def submit(self, name, work, failure):
        export = None

        def run():
            # A pool can enqueue this call before failing to start a thread.
            # Only hand over the payload after a successful submission.
            with self.lock:
                if export is None:
                    return
            try:
                self._export(*export)
            finally:
                with self.lock:
                    self.busy.remove(name)

        with self.lock:
            if name in self.busy:
                return False
            self.workers.submit(run)
            self.busy.add(name)
            export = work, failure
        return True

    def _export(self, work, failure):
        try:
            message, path = work()
        except ReportError as exc:
            message, path = REPORT_FAILED, exc.path
        except Exception:  # noqa: BLE001 - never send paths or OS errors to diagnostics
            message, path = failure, None
        self.notify(message, path)

    def pending(self, name=None):
        with self.lock:
            return bool(self.busy) if name is None else name in self.busy

    def close(self):
        self.workers.shutdown(wait=True)


class Capture:
    """Slow encoders drop samples without blocking decoding or input."""

    def __init__(self, folder, options, saves):
        self.options, self.saves = options, saves
        self.movie = Movie(folder, options)
        self.events = deque(maxlen=8192)
        self.slots = threading.BoundedSemaphore(2)
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="MP4")
        self._last_write = None
        self.last = None
        self.due = 0.0
        self.failed = self.closed = False

    @property
    def success(self):
        return REPORT_SAVED if self.options.report else SAVED

    def sent(self, now, kind, paths):
        if self.closed or not (self.options.touches or self.options.report):
            return
        event = Event.sent(now, kind, paths, touches=self.options.touches)
        if event:
            self.events.append(event)

    def offer(self, sample, *, still=False):
        if self.closed or self.failed:
            return
        gap = 1000 / 30
        if sample.at < self.due:
            return
        if (
            still
            and self.last is not None
            and sample.at - self.last < (100 if self.options.metrics or self.options.touches else 500)
        ):
            return
        if not self._submit_frame(sample):
            return
        self.last = sample.at
        # Stay on the original cadence across small variations in delivery time,
        # but never try to encode a backlog after a stall.
        self.due = max(self.due + gap, sample.at + gap * 0.5) if self.due else sample.at + gap

    def _submit_frame(self, sample):
        """Transfer the pending input events only when the encoder accepts the frame."""
        if not self.slots.acquire(blocking=False):
            return False
        try:
            self._last_write = self.worker.submit(self._write, sample, tuple(self.events))
        except RuntimeError:
            self.slots.release()
            self.failed = True
            return False
        self.events.clear()
        return True

    def _write(self, sample, events):
        try:
            if not self.failed:
                self.movie.write(sample, events)
        except Exception:  # noqa: BLE001 - optional media must never take down mirroring
            self.failed = True
        finally:
            self.slots.release()

    def stop(self, end):
        if self.closed:
            return
        self.closed = True
        self.worker.shutdown(wait=False)
        last_write, self._last_write = self._last_write, None
        events = tuple(self.events)
        self.events.clear()

        # A new recording is blocked only while the old one is being finalized.
        try:
            if self.saves.submit("record", lambda: self._finish(end, events), WRITE_FAILED):
                return
        except RuntimeError:  # The export pool may already be shutting down.
            pass
        # The single encoder runs writes in order. Don't close a movie under
        # an active write or wait for that write on the connection thread.
        if last_write is None:
            self._abandon()
        else:
            last_write.add_done_callback(self._abandon)

    def _finish(self, end, events):
        try:
            self.worker.shutdown(wait=True)
            if self.failed:
                raise OSError("Video encoder failed")
            return self.success, self.movie.finish(end, events)
        finally:
            self.movie.close()

    def _abandon(self, _future=None):
        try:
            self.movie.close()
        except Exception:  # noqa: BLE001 - report the same failure even if flushing fails
            pass
        with suppress(RuntimeError):  # The window may already be gone during shutdown.
            self.saves.notify(WRITE_FAILED, None)
