"""Recording annotations use only the phone's output and successfully sent HID actions."""

import json
import time
from collections import deque
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen

TRAIL_MS = 650
# No general-purpose action or argument logging. In particular, keyboard, editor,
# pasteboard and command payloads cannot enter either the overlay or the report.
ACTIONS = frozenset(
    {
        "down",
        "drag",
        "up",
        "scroll",
        "gesture",
        "home",
        "switcher",
        "notifications",
        "control_center",
        "volume_up",
        "volume_down",
        "lock",
        "siri",
    }
)


def clock_ms():
    return time.monotonic_ns() // 1_000_000


@dataclass(frozen=True, slots=True)
class Options:
    touches: bool = False
    metrics: bool = False
    report: bool = False


@dataclass(frozen=True, slots=True)
class Event:
    at: int
    kind: str
    paths: tuple = ()

    @classmethod
    def sent(cls, at, kind, paths, *, touches):
        if kind not in ACTIONS:
            return None
        # Only the overlay needs coordinates. They never go to the JSON writer.
        lines = ()
        if touches and kind in ("down", "drag", "up", "scroll", "gesture"):
            lines = tuple(
                tuple(n / 65535 for n in path)
                for path in paths[:2]
                if len(path) == 4 and all(type(n) is int and 0 <= n <= 65535 for n in path)
            )
        return cls(at, kind, lines)


@dataclass(frozen=True, slots=True)
class Stats:
    fps: int
    decode_ms: int | None
    preview_skipped: int


class Meter:
    """Count completed decodes and overwritten one-slot UI frames in (now-1s, now]."""

    def __init__(self):
        self.frames = deque()
        self.delay = None
        self.skipped = 0

    def add(self, now, decode_ms, skipped):
        self.frames.append((now, skipped))
        self.skipped += int(skipped)
        self.delay = max(0, decode_ms)
        self.read(now)

    def read(self, now):
        while self.frames and self.frames[0][0] <= now - 1000:
            self.skipped -= int(self.frames.popleft()[1])
        return Stats(len(self.frames), self.delay if self.frames else None, self.skipped)


class Timeline:
    """A closed schema, relative to the first MP4 frame, with no device or wall-clock fields."""

    def __init__(self, file):
        self.file = file
        self.write(
            {
                "format": "iphone-desk/1",
                "clock": "ms from first video frame",
                "fields": {
                    "fps": "decoded pictures in the last second",
                    "decode_ms": "last video queue dequeue to decoded preview ready, not end-to-end",
                    "preview_skipped": "unpainted preview slot replacements in the last second, not network loss",
                    "input": "completed phone HID sends, no text, keys or coordinates",
                },
            }
        )

    def write(self, fields):
        self.file.write((json.dumps(fields, separators=(",", ":")) + "\n").encode("ascii"))

    def inputs(self, events, origin):
        for event in events:
            if event.kind in ACTIONS and event.at >= origin:
                self.write({"ms": event.at - origin, "input": event.kind})

    def frame(self, ms, stats):
        self.write(
            {
                "ms": ms,
                "fps": stats.fps,
                "decode_ms": stats.decode_ms,
                "preview_skipped": stats.preview_skipped,
            }
        )


def annotate(image, ms, stats, events, content, turn):
    """Draw only onto the file copy. The live preview and the PNG stay clean."""
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        unit = max(1.0, min(image.width(), image.height()) / 360)

        def point(x, y):
            for _ in range(turn // 90):
                x, y = 1 - y, x
            return QPointF(content.x() + x * content.width(), content.y() + y * content.height())

        for event in events:
            for x, y, x2, y2 in event.paths:
                start, end = point(x, y), point(x2, y2)
                pen = QPen(QColor("#ce85ff"), 3 * unit)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                painter.drawLine(start, end)
                if event.kind != "drag":
                    painter.setPen(QPen(QColor("#ffffff"), 1.4 * unit))
                    painter.setBrush(QColor(153, 75, 244, 165))
                    painter.drawEllipse(end, 8 * unit, 8 * unit)
        if stats is not None:
            delay = "–" if stats.decode_ms is None else str(stats.decode_ms)
            label = (
                f"{ms / 1000:.3f}s   {stats.fps} FPS   decode {delay} ms"
                f"   preview skip {stats.preview_skipped}"
            )
            font = painter.font()
            font.setPixelSize(round(11 * unit))
            font.setBold(True)
            painter.setFont(font)
            width = painter.fontMetrics().horizontalAdvance(label) + 16 * unit
            scale = min(1, (image.width() - 4) / width)
            painter.scale(scale, scale)
            box = QRectF(2, 2, width, 23 * unit)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(17, 15, 29, 220))
            painter.drawRoundedRect(box, 5 * unit, 5 * unit)
            painter.setPen(QColor("#ffffff"))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, label)
    finally:
        painter.end()
