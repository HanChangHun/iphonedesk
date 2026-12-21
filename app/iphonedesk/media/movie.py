"""Variable-rate H.264 with a single time base for video, input and local diagnostics."""

import errno
import shutil
import tempfile
import zipfile
from collections import deque
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction
from pathlib import Path

import av
from PySide6.QtCore import QBuffer, QIODevice, QRect, Qt
from PySide6.QtGui import QImage, QPainter, QTransform

from iphonedesk.device.picture import Picture, scale_rgb
from iphonedesk.media.diagnostics import TRAIL_MS, Stats, Timeline, annotate
from support import APP_NAME, local_data_dir

TIME_BASE = Fraction(1, 1000)
MAX_EDGE = 1920
REPLAY_EDGE = 1280


@dataclass(frozen=True, slots=True)
class Sample:
    at: int
    source: object
    turn: int
    stats: Stats

    def image(self, limit=MAX_EDGE, scaler=None):
        if isinstance(self.source, bytes):
            result = QImage.fromData(self.source, "JPEG")
            if result.isNull():
                raise ValueError("Invalid replay frame")
            return result.convertToFormat(QImage.Format.Format_RGB32)
        frame = self.source.original if isinstance(self.source, Picture) else self.source
        ratio = min(1, limit / max(frame.width, frame.height))
        size = tuple(max(2, 2 * round(n * ratio / 2)) for n in (frame.width, frame.height))
        # Never share PyAV's cached reformatter with a concurrent Qt resize.
        rgb = scale_rgb(frame, size, scaler or av.video.reformatter.VideoReformatter())
        plane = rgb.planes[0]
        view = QImage(memoryview(plane), *size, plane.line_size, QImage.Format.Format_RGB32)
        return view.transformed(QTransform().rotate(self.turn)) if self.turn else view.copy()

    def compressed(self, scaler=None):
        # Independent pictures make the 30-second cut exact without retaining a
        # preceding keyframe, an earlier overlay or an unbounded chain of deltas.
        buffer = QBuffer()
        if not buffer.open(QIODevice.OpenModeFlag.WriteOnly) or not self.image(REPLAY_EDGE, scaler).save(
            buffer, "JPEG", 83
        ):
            raise OSError("Replay encoding failed")
        return Sample(self.at, bytes(buffer.data()), self.turn, self.stats)


def destination(folder, suffix):
    folder.mkdir(exist_ok=True, parents=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    return folder / f"{APP_NAME} {stamp}{suffix}"


def local_capture_folder() -> Path:
    # User media should stay outside both source checkouts and versioned installs.
    return local_data_dir() / "Captures"


def open_capture(folder, suffix):
    """Choose a writable location before handing any bytes to the encoder."""

    def create(directory):
        path = destination(directory, suffix)
        if suffix == ".mp4":
            # Leave completed fragments readable even on an unexpected process exit.
            return path, path.with_suffix(".partial.mp4").open("xb", buffering=0)
        return path, path.open("xb")

    try:
        return create(folder)
    except OSError as exc:
        # Windows Controlled Folder Access can report a missing path (WinError 2)
        # even when the parent exists. Never retry collisions or a full disk.
        if (
            not isinstance(exc, (PermissionError, FileNotFoundError, NotADirectoryError))
            and exc.errno != errno.EROFS
        ):
            raise
        fallback = local_capture_folder()
        if folder == fallback:
            raise
        return create(fallback)


def save_png(folder, data):
    path, file = open_capture(folder, ".png")
    with file:
        file.write(data)
    return path


class ReportError(Exception):
    """The MP4 is complete even if writing the optional archive fails."""

    def __init__(self, path):
        self.path = path


def bundle(path, log):
    """A readable MP4 remains available even on interruption or a full disk during bundling."""
    target = path.with_suffix(".zip")
    partial = target.with_suffix(".partial.zip")
    log.seek(0)
    with zipfile.ZipFile(partial, "x") as archive, path.open("rb") as video:
        for name, source in (("screen.mp4", video), ("timeline.jsonl", log)):
            with archive.open(zipfile.ZipInfo(name), "w", force_zip64=True) as dest:
                shutil.copyfileobj(source, dest, length=1024 * 1024)
    partial.rename(target)
    return target


class Movie:
    def __init__(self, folder, options):
        self.folder, self.options = folder, options
        self.stack = ExitStack()
        self.logs = ExitStack()
        self.origin = self.path = self.pending = self.timeline = None
        self.trail = deque()
        self.scaler = av.video.reformatter.VideoReformatter()

    def start(self, image, at):
        self.origin = at
        self.path, file = open_capture(self.folder, ".mp4")
        self.stack.enter_context(file)
        self.folder = self.path.parent
        self.partial = Path(file.name)
        self.out = self.stack.enter_context(
            av.open(
                file,
                "w",
                format="mp4",
                options={
                    "movflags": "frag_keyframe+empty_moov+default_base_moof",
                    "frag_duration": "1000000",
                    "flush_packets": "1",
                },
            )
        )
        self.stream = self.out.add_stream("libx264", rate=30)
        self.size = image.size()
        codec = self.stream.codec_context
        codec.width, codec.height = image.width(), image.height()
        codec.pix_fmt = "yuv420p"
        self.stream.time_base = codec.time_base = TIME_BASE
        codec.thread_count = 2
        codec.options = {"preset": "ultrafast", "crf": "21", "tune": "zerolatency", "g": "30", "bf": "0"}
        if self.options.report:
            # Keep short timelines in memory. The stack owns any spill file.
            self.log = self.logs.enter_context(
                tempfile.SpooledTemporaryFile(max_size=2 * 1024 * 1024, dir=self.folder)  # noqa: SIM115
            )
            self.timeline = Timeline(self.log)

    def compose(self, image, sample, ms):
        if image.size() != self.size:
            # Keep a single playable track across rotation and changes in iOS resolution.
            canvas = QImage(self.size, QImage.Format.Format_RGB32)
            canvas.fill(Qt.GlobalColor.black)
            rect = QRect(image.rect())
            rect.setSize(image.size().scaled(self.size, Qt.AspectRatioMode.KeepAspectRatio))
            rect.moveCenter(canvas.rect().center())
            painter = QPainter(canvas)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(rect, image)
            painter.end()
            image = canvas
        else:
            rect = image.rect()
        while self.trail and self.trail[0].at < sample.at - TRAIL_MS:
            self.trail.popleft()
        if self.options.metrics or self.trail:
            annotate(image, ms, sample.stats if self.options.metrics else None, self.trail, rect, sample.turn)
        return image

    def _mux_until(self, ms):
        # Packet durations, including the last still, come from the capture clock.
        if self.pending is not None:
            self.pending.duration = max(1, ms - self.pending.pts)
            self.out.mux(self.pending)
            self.pending = None

    def encode(self, packets):
        for packet in packets:
            self._mux_until(packet.pts)
            self.pending = packet

    def write(self, sample, events):
        image = sample.image(scaler=self.scaler)
        if self.origin is None:
            self.start(image, sample.at)
        ms = sample.at - self.origin
        if self.options.touches:
            self.trail.extend(events)
        if self.timeline:
            self.timeline.inputs(events, self.origin)
            self.timeline.frame(ms, sample.stats)
        picture = self.compose(image, sample, ms)
        frame = av.VideoFrame(picture.width(), picture.height(), "bgra")
        plane = frame.planes[0]
        data, row = picture.constBits(), picture.bytesPerLine()
        if plane.line_size == row:
            plane.update(data)
        else:
            dest = memoryview(plane)
            for line in range(picture.height()):
                start = line * plane.line_size
                dest[start : start + row] = data[line * row : (line + 1) * row]
        frame.pts, frame.time_base = ms, TIME_BASE
        self.encode(self.stream.encode(frame))

    def finish(self, end, events):
        if self.origin is None:
            raise ValueError("No video frames")
        duration = max(1, end - self.origin)
        self.encode(self.stream.encode())
        self._mux_until(duration)
        self.stack.close()
        self.partial.rename(self.path)
        if self.timeline:
            try:
                self.timeline.inputs(events, self.origin)
                self.timeline.write({"duration_ms": duration})
                bundle(self.path, self.log)
            except (OSError, ValueError, zipfile.LargeZipFile) as exc:
                raise ReportError(self.path) from exc
        return self.path

    def close(self):
        try:
            self.stack.close()
        finally:
            self.logs.close()


def export_replay(folder, options, samples, events, end):
    movie = Movie(folder, options)
    marks = deque(events)
    try:
        for sample in samples:
            due = []
            while marks and marks[0].at <= sample.at:
                due.append(marks.popleft())
            movie.write(sample, due)
        return movie.finish(end, marks)
    finally:
        movie.close()
