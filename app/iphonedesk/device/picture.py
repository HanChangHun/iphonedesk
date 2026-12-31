"""HEVC decoding, pixel geometry, one-pass video scaling and bounded refresh after screen changes."""

from dataclasses import dataclass

import av
from av.video.reformatter import Interpolation, VideoReformatter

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


def shades(frame):
    """A 24 by 52 grey copy of a shared picture, enough to tell one screen from another."""
    video = frame.original if isinstance(frame, Picture) else frame
    # The window may be scaling the same frame, so never use the frame's own scaler here. One thread,
    # because starting one per processor takes up to a second on a busy PC.
    small = VideoReformatter().reformat(video, 24, 52, "gray", interpolation=Interpolation.AREA, threads=1)
    plane = small.planes[0]
    data, stride = bytes(plane), plane.line_size
    return b"".join(data[y * stride : y * stride + small.width] for y in range(small.height))


def annex_b(data):
    data = memoryview(data)
    out = bytearray()
    while len(data):
        count = int.from_bytes(data[:4], "big")
        if count < 2 or count > len(data) - 4:
            raise ValueError("HEVC length")
        out.extend(b"\x00\x00\x00\x01")
        out.extend(data[4 : count + 4])
        data = data[4 + count :]
    return out


class Video:
    def __init__(self):
        self.codec = None

    def decode(self, packet):
        if self.codec is None or packet[4] == 2:
            self.codec = av.CodecContext.create("hevc", "r")
            self.codec.thread_count = 4
            self.codec.thread_type = "SLICE"
            self.codec.flags |= av.codec.context.Flags.low_delay
        frames = self.codec.decode(av.Packet(annex_b(packet[5:])))
        return frames[-1] if frames else None


class Motion:
    """Compare a small luma grid. Encoder byte bursts alone do not mean the screen moved."""

    def __init__(self):
        self.previous = None
        self.different = False

    def changed(self, source):
        # Without comparable samples, don't assume the phone ignored a click.
        self.different = True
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
        # A button highlight can be too small to warrant a video refresh.
        self.different = count >= 2
        return False


def display_geometry(frame, size, rotation):
    """Resolve missing or stale orientation metadata before scaling."""
    if (
        not isinstance(size, (tuple, list))
        or len(size) != 2
        or not all(isinstance(n, int) and n > 0 for n in size)
    ):
        size = frame.width, frame.height
    width, height = size
    if rotation == -90:  # pymobiledevice3 reports rot270 as a signed angle.
        rotation = 270
    elif rotation not in (0, 90, 180, 270):
        rotation = 0
    if (frame.width > frame.height) != (width > height):
        width, height = height, width
        rotation = 0
    return width, height, rotation


def content_size(frame, w, h):
    """Detect encoder padding without changing the logical screen aspect ratio."""
    # The encoder can shrink the picture into the top-left corner mid-swipe.
    # Detect the gray padding in the luma plane before mapping clicks.
    p = frame.planes[0]
    stride = p.line_size
    gray = memoryview(p)

    def matte(x, y):
        return abs(gray[y * stride + x] - 128) <= 4

    if (
        frame.format.name in ("yuv420p", "yuvj420p")
        and min(w, h) > 12
        and all(matte(w - 5, h * i // 7) and matte(w * i // 7, h - 5) for i in range(1, 7))
    ):

        def edge(length, horizontal):
            for i in range(length - 6, length // 4, -6):
                if (
                    sum(
                        not matte(i, h * k // 9) if horizontal else not matte(w * k // 9, i)
                        for k in range(1, 9)
                    )
                    >= 4
                ):
                    return i + 3
            return length

        cx, cy = edge(w, True), edge(h, False)
        if cx < w * 0.97 and abs(cx / w - cy / h) < 0.025:
            return cx, cy
    return w, h


class Render:
    def __init__(self):
        self.video = Video()
        self.rescale = av.video.reformatter.VideoReformatter()
        self.viewport = None
        self.motion = Motion()
        self.moving = self.reduced = False

    def draw(self, packets, size, rotation):
        last = None
        for pkt in packets:
            result = self.video.decode(pkt)
            if result is not None:
                last = result
        if last is None:
            return None
        width, height, rotation = display_geometry(last, size, rotation)
        scale = min(1.0, last.width / width, last.height / height)
        aspect = (
            max(1, min(last.width, round(width * scale))),
            max(1, min(last.height, round(height * scale))),
        )
        w, h = content_size(last, *aspect)
        self.reduced = w < width * 0.97 or h < height * 0.97
        # right/bottom cropping narrows the decoder's frame without another pixel copy.
        # Filter this region only, or the gray border bleeds into the phone edges.
        if (w, h) != (last.width, last.height):
            last.crop_right = last.width - w
            last.crop_bottom = last.height - h
            last.apply_cropping()
        self.moving = self.motion.changed(last)
        if self.viewport is None:
            return scale_rgb(last, (w, h), self.rescale), w, h, rotation
        box, offset = self.viewport
        pixels = output_size(*aspect, box, rotation + offset) if min(box) else (w, h)
        rgb = scale_rgb(last, pixels, self.rescale)
        return Picture(last, rgb), *aspect, rotation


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
