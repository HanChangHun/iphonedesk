"""Pixel geometry, one-pass video scaling and bounded refresh after screen changes."""

from dataclasses import dataclass

import av
from av.video.reformatter import Interpolation

# Keep very large windows from turning a small stream into an unbounded allocation.
MAX_OUTPUT_PIXELS = 4_500_000
SETTLE = 0.24
DETAIL_COOLDOWN = 1.0


@dataclass(slots=True)
class Picture:
    """Retain the source for a DPI, size or orientation change while the stream is quiet."""

    original: av.VideoFrame
    rgb: av.VideoFrame


def fit(width, height, box, angle):
    """Return the unrotated image dimensions in physical pixels."""
    x, y = box
    if angle % 180:
        x, y = y, x
    # libswscale loses its fast 4:2:0 conversion path at odd output widths.
    # Fit an even row into the available pixels without stretching the picture.
    limit = x - (x % 2) if x >= 2 else 1
    scale = min(limit / width, max(1, y) / height)
    w = min(limit, max(1, 2 * round(width * scale / 2)))
    return w, max(1, round(height * scale))


def output_size(width, height, box, angle):
    w, h = fit(width, height, box, angle)
    if w * h > MAX_OUTPUT_PIXELS:
        limit = (MAX_OUTPUT_PIXELS / (w * h)) ** 0.5
        w, h = max(1, 2 * int(w * limit / 2)), max(1, int(h * limit))
    return w, h


def scale_rgb(source, pixels, scaler=None):
    """Resample luma before conversion to RGB. Honor the source's range and color matrix."""
    converter = scaler.reformat if scaler else source.reformat
    args = (source,) if scaler else ()
    return converter(
        *args,
        width=pixels[0],
        height=pixels[1],
        format="bgra",
        src_color_range=source.color_range,
        interpolation=Interpolation.LANCZOS,
        threads=3,
    )


class Motion:
    """Compare a small luma grid. Encoder byte bursts alone do not mean the screen moved."""

    def __init__(self):
        self.previous = None

    def changed(self, source):
        plane = source.planes[0]
        if source.format.bits_per_pixel > 12 or min(source.width, source.height) < 32:
            self.previous = None
            return False
        raw = memoryview(plane)
        stride = plane.line_size
        # Use the same normalized positions even if the transmitted resolution changes.
        columns = [((2 * i + 1) * source.width) // 48 for i in range(24)]
        rows = [((2 * i + 1) * source.height // 80) * stride for i in range(40)]
        sample = bytes(raw[y + x] for y in rows for x in columns)
        previous, self.previous = self.previous, sample
        if previous is None:
            return False
        count = 0
        for a, b in zip(previous, sample, strict=True):
            if abs(a - b) >= 10:
                count += 1
                if count >= 24:
                    return True
        return False


class DetailRefresh:
    """A burst of changes earns one fresh picture after it settles, not one per second."""

    def __init__(self):
        self.due = None
        self.reduced = False

    def picture(self, now, *, moving, reduced, key):
        if key and not reduced:
            self.due = None
        elif moving or (reduced and not self.reduced):
            self.due = now + SETTLE
        self.reduced = reduced

    def delay(self, now, last_request):
        if self.due is None:
            return None
        return max(0, self.due - now, last_request + DETAIL_COOLDOWN - now)

    def requested(self):
        self.due = None
