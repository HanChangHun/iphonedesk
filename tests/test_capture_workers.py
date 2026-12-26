"""Exercise media worker handoffs without opening files, devices or a desktop session."""

import threading
import unittest
from contextlib import contextmanager
from unittest.mock import Mock, patch

from iphonedesk.media import capture
from iphonedesk.media.diagnostics import Options
from iphonedesk.media.movie import ReportError, Sample


class SaveTests(unittest.TestCase):
    def setUp(self):
        self.notify = Mock()
        self.saves = capture.Saves(self.notify)
        self.addCleanup(self.saves.close)

    def test_rejected_save_cannot_run_later_or_release_its_retry(self):
        rejected = Mock(return_value=("stale", None))
        started, release = threading.Event(), threading.Event()

        def retry():
            started.set()
            release.wait(5)
            return "saved", None

        # A pool can queue a callable before it fails to start a new thread.
        with patch.object(threading.Thread, "start", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.saves.submit("png", rejected, capture.PNG_FAILED)
        self.assertFalse(self.saves.pending())
        try:
            self.assertTrue(self.saves.submit("png", retry, capture.PNG_FAILED))
            self.assertTrue(started.wait(2))
            rejected.assert_not_called()
            self.assertTrue(self.saves.pending("png"))
            self.assertFalse(self.saves.submit("png", rejected, capture.PNG_FAILED))
        finally:
            release.set()
        self.saves.close()
        self.assertFalse(self.saves.pending())
        self.notify.assert_called_once_with("saved", None)

    def test_export_errors_keep_only_the_completed_movie_path(self):
        path = object()
        self.saves.submit("record", Mock(side_effect=ReportError(path)), capture.WRITE_FAILED)
        self.saves.submit("png", Mock(side_effect=OSError("private path")), capture.PNG_FAILED)
        self.saves.close()
        self.assertFalse(self.saves.pending())
        self.assertCountEqual(
            [call.args for call in self.notify.call_args_list],
            [(capture.REPORT_FAILED, path), (capture.PNG_FAILED, None)],
        )

    def test_notification_error_releases_the_export(self):
        self.notify.side_effect = RuntimeError
        self.saves.submit("png", lambda: ("saved", None), capture.PNG_FAILED)
        self.saves.close()
        self.assertFalse(self.saves.pending())
        self.notify.assert_called_once_with("saved", None)


class CaptureWorkerTests(unittest.TestCase):
    def setUp(self):
        self.notify = Mock()
        self.saves = capture.Saves(self.notify)
        self.addCleanup(self.saves.close)
        with patch.object(capture, "Movie") as movie:
            self.recording = capture.Capture(None, Options(report=True), self.saves)
        self.movie = movie.return_value
        self.addCleanup(self.recording.worker.shutdown)

    @contextmanager
    def stalled_encoder(self, *, error=None):
        started, release = threading.Event(), threading.Event()

        def write(sample, events):
            started.set()
            release.wait(5)
            if error is not None:
                raise error

        self.movie.write.side_effect = write
        self.recording.offer(Sample(100, None, 0, None))
        try:
            self.assertTrue(started.wait(2))
            yield
        finally:
            release.set()

    def test_rejected_frame_keeps_cadence_and_events_and_returns_its_slot(self):
        lane = self.recording
        lane.sent(10, "home", ())
        events = tuple(lane.events)
        with patch.object(lane.worker, "submit", side_effect=RuntimeError):
            lane.offer(Sample(20, None, 0, None))
        self.assertTrue(lane.failed)
        self.assertIsNone(lane.last)
        self.assertEqual(lane.due, 0)
        self.assertEqual(tuple(lane.events), events)
        self.assertTrue(lane.slots.acquire(blocking=False))
        self.assertTrue(lane.slots.acquire(blocking=False))
        lane.slots.release(2)
        lane.stop(50)
        self.saves.close()
        self.movie.write.assert_not_called()
        self.movie.finish.assert_not_called()
        self.movie.close.assert_called_once_with()
        self.notify.assert_called_once_with(capture.WRITE_FAILED, None)

    def test_duplicate_recording_cannot_release_the_existing_export(self):
        release = threading.Event()

        def finish_previous():
            release.wait(5)
            return capture.SAVED, None

        self.saves.submit("record", finish_previous, capture.WRITE_FAILED)
        self.movie.close.side_effect = OSError("private path")
        try:
            self.recording.stop(100)
            self.assertTrue(self.saves.pending("record"))
            self.movie.finish.assert_not_called()
            self.movie.close.assert_called_once_with()
            self.notify.assert_called_once_with(capture.WRITE_FAILED, None)
        finally:
            release.set()
        self.saves.close()
        self.assertFalse(self.saves.pending())
        self.notify.assert_called_with(capture.SAVED, None)

    def test_backpressure_preserves_events_for_finalization(self):
        lane = self.recording
        with self.stalled_encoder():
            lane.offer(Sample(140, None, 0, None))
            lane.sent(160, "home", ())
            events = tuple(lane.events)
            lane.offer(Sample(180, None, 0, None))
            self.assertEqual(lane.last, 140)
            lane.stop(200)
            self.assertTrue(self.saves.pending("record"))
            self.movie.finish.assert_not_called()
        self.saves.close()
        self.assertEqual([call.args[0].at for call in self.movie.write.call_args_list], [100, 140])
        self.movie.finish.assert_called_once_with(200, events)
        self.movie.close.assert_called_once_with()
        self.notify.assert_called_once_with(capture.REPORT_SAVED, self.movie.finish.return_value)

    def test_rejected_finalizer_closes_only_after_the_last_write(self):
        with self.stalled_encoder():
            self.saves.close()
            self.recording.stop(120)
            self.recording.stop(130)
            self.movie.close.assert_not_called()
        self.recording.worker.shutdown()
        self.assertFalse(self.saves.pending())
        self.movie.finish.assert_not_called()
        self.movie.close.assert_called_once_with()
        self.notify.assert_called_once_with(capture.WRITE_FAILED, None)

    def test_encoder_error_skips_queued_frames_and_closes_once(self):
        with self.stalled_encoder(error=OSError("private path")):
            self.recording.offer(Sample(140, None, 0, None))
            self.recording.stop(150)
        self.saves.close()
        self.assertTrue(self.recording.failed)
        self.assertFalse(self.saves.pending())
        self.movie.write.assert_called_once()
        self.movie.finish.assert_not_called()
        self.movie.close.assert_called_once_with()
        self.notify.assert_called_once_with(capture.WRITE_FAILED, None)

    def test_successful_stop_drains_frames_and_flushes_remaining_events_once(self):
        lane = self.recording
        sample = Sample(100, None, 0, None)
        lane.offer(sample)
        lane.sent(110, "home", ())
        events = tuple(lane.events)
        lane.offer(Sample(120, None, 0, None))
        lane.stop(125)
        lane.stop(150)
        self.saves.close()
        self.movie.write.assert_called_once_with(sample, ())
        self.movie.finish.assert_called_once_with(125, events)
        self.movie.close.assert_called_once_with()
        self.notify.assert_called_once_with(capture.REPORT_SAVED, self.movie.finish.return_value)
