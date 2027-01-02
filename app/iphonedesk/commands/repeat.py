"""Bounded, visually checked taps for one in-app chat request."""

import asyncio
import time
from dataclasses import dataclass, field, replace

from av.video.reformatter import Interpolation, VideoReformatter
from PIL import Image, ImageChops

from iphonedesk.commands import reader
from iphonedesk.device.picture import Picture, fit

REPEAT_SECONDS = 120
RESPONSE_SECONDS = 2.5
QUIET_SECONDS = 0.18
CHANGED = "The button or screen changed."
NO_RESPONSE = "No visible update after the last tap."
STOPPED = "Input interrupted or phone unavailable."


def sample(frame, limit=800):
    """Read the shared video only. Keep a small, upright RGB image in memory, without encoding a PNG."""
    video, width, height, angle = frame
    source = video.original if isinstance(video, Picture) else video
    limit = min(limit, max(source.width, source.height))
    size = fit(width, height, (limit, limit), 0)
    rgb = VideoReformatter().reformat(source, *size, "rgb24", interpolation=Interpolation.AREA, threads=1)
    plane = rgb.planes[0]
    image = Image.frombytes("RGB", size, bytes(plane), "raw", "RGB", plane.line_size)
    return image.rotate(-angle, expand=True) if angle else image


def differences(first, second):
    red, green, blue = ImageChops.difference(first, second).split()
    return ImageChops.lighter(red, ImageChops.lighter(green, blue))


def changed_pixels(diff):
    # Ignore small encoder fluctuations.
    return sum(diff.histogram()[36:])


class Target:
    def __init__(self, view, x, y):
        self.original = sample(view.frame)
        w, h = self.original.size
        x, y = round((x + 0.5) * w / view.width), round((y + 0.5) * h / view.height)
        dx, dy = max(1, round(min(w, h) * 0.13)), max(1, round(min(w, h) * 0.04))
        self.button = max(0, x - dx), max(0, y - dy), min(w, x + dx), min(h, y + dy)
        self.label = self.original.crop(self.button)

    def distinct(self):
        # A blank area provides no evidence that a button is still there.
        return any(hi - lo >= 45 for lo, hi in self.label.getextrema())

    def matches_button(self, image):
        # A tiny layout shift can move every letter by a pixel. Never follow a button to a new location.
        left, top, right, bottom = self.button
        limit = self.label.width * self.label.height * 0.012
        for dy in (0, -1, 1, -2, 2):
            for dx in (0, -1, 1, -2, 2):
                patch = image.crop((left + dx, top + dy, right + dx, bottom + dy))
                if changed_pixels(differences(self.label, patch)) <= limit:
                    return True
        return False

    def check(self, frame, previous):
        image = sample(frame)
        if image.size != self.original.size:
            return CHANGED, None
        # Always compare with the initial target. Small changes must not accumulate into a new button.
        diff = differences(self.original, image)
        # Allow changing rows of results, but catch a banner that occupies little of the entire screen.
        header = diff.crop((0, 0, image.width, round(image.height * 0.14)))
        if (
            changed_pixels(header) > header.width * header.height * 0.22
            or changed_pixels(diff) > image.width * image.height * 0.16
            or not self.matches_button(image)
        ):
            return CHANGED, None
        if previous is not None:
            update = differences(previous, image)
            # A clock tick or a momentary button highlight isn't a response to a tap.
            update.paste(0, self.button)
            if changed_pixels(update.crop((0, round(image.height * 0.06), *image.size))) < 12:
                return NO_RESPONSE, None
        return "", image


@dataclass(slots=True)
class RepeatTap:
    count: int
    sent: int = 0
    stopped: bool = False
    assistant: reader.Reader | None = None
    reading: bool = False
    readings: list = field(default_factory=list)

    def result(self, error=""):
        reply = {"ok": not error, "requested": self.count, "taps_sent": self.sent}
        if self.readings:
            reply["observations"] = self.readings
        if error:
            reply["error"] = error
            reply["message"] = "Inspect the screen. Do not replay taps."
        else:
            reply["visible_updates"] = self.sent
        return reply

    async def _read(self, image, kind, active):
        # Never block the phone worker. Revocation, user input or a changed view cancels a slow CLI.
        self.reading = True
        task = asyncio.create_task(self.assistant.read(image, kind, active))
        try:
            while active():
                done, _ = await asyncio.wait([task], timeout=0.05)
                if done:
                    return task.result()
            return "unknown"
        finally:
            self.reading = False
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _observe(self, frame, view, watch, snapshots, active):
        region = reader.crop(await asyncio.to_thread(sample, frame, 1440), view, watch)
        if not active():
            return "unknown"
        if watch["kind"] == "number" and not {"at_least", "at_most"}.intersection(watch):
            # Only retain the selected regions. Reporting never needs to delay a later tap.
            snapshots.append((self.sent, region))
            if self.sent < self.count:
                return None
            if len(snapshots) > 1:
                return await self._read([part for _, part in snapshots], "number", active)
        return await self._read(region, watch["kind"], active)

    async def run(self, control, token, queue, view, args):
        x, y = args["x"], args["y"]
        if view.frame is None or not (0 <= x < view.width and 0 <= y < view.height):
            return self.result("Invalid target. Read the screen again.")
        watch = args.get("watch")
        if watch and not self.assistant:
            return self.result("Screen reader not enabled.")
        target = await asyncio.to_thread(Target, view, x, y)
        if not target.distinct():
            return self.result("No distinct button at that position. Aim at its label or icon.")
        previous = None
        snapshots = []

        def active():
            return not self.stopped and control.ready(token) and queue.active() and not queue.busy

        while True:
            # Submit one contact at a time. The queue stays free for the user's own input while waiting.
            delay = QUIET_SECONDS if self.sent == self.count else args["interval_ms"] / 1000
            earliest = time.monotonic() + (delay if self.sent else 0)
            epoch, quiet = control.epoch, 0.0
            reason = NO_RESPONSE
            checked = None
            while True:
                now = time.monotonic()
                if not active():
                    return self.result(STOPPED)
                if not self.sent and not control.current(view):
                    return self.result(CHANGED)
                if now > earliest + RESPONSE_SECONDS:
                    return self.result(reason)
                if control.epoch != epoch:
                    epoch, quiet = control.epoch, now + QUIET_SECONDS
                frame = control.latest
                if now < max(earliest, quiet) or frame is checked:
                    await asyncio.sleep(0.05)
                    continue
                checked = frame
                reason, image = await asyncio.to_thread(target.check, frame, previous)
                if control.epoch != epoch or control.latest is not frame:
                    reason = CHANGED
                    continue
                if not reason:
                    break
                if not self.sent:
                    return self.result(reason)
            if not active():
                return self.result(STOPPED)
            # Inspect only settled, locally validated frames. The assistant cannot choose a tap or
            # override a failed visual check. A late answer never authorizes input on a new frame.
            if watch and self.sent and (self.sent % watch["every"] == 0 or self.sent == self.count):

                def unchanged(expected=epoch):
                    return active() and control.epoch == expected

                value = await self._observe(frame, view, watch, snapshots, unchanged)
                if not unchanged():
                    return self.result(STOPPED)
                if value == "unknown":
                    return self.result("Could not verify the watched region.")
                if control.latest is not frame:
                    fresh = control.latest
                    current = await asyncio.to_thread(sample, fresh)
                    if (
                        not unchanged()
                        or fresh is not control.latest
                        or changed_pixels(differences(image, current)) >= 12
                    ):
                        return self.result(CHANGED)
                    frame = fresh
                if isinstance(value, list):
                    self.readings = [[n, v] for (n, _), v in zip(snapshots, value, strict=True)]
                elif value is not None:
                    self.readings.append([self.sent, value])
                    if (
                        ("at_least" in watch and value >= watch["at_least"])
                        or ("at_most" in watch and value <= watch["at_most"])
                        or (watch["kind"] == "state" and value != "normal")
                    ):
                        return {**self.result(), "stopped_at": value}
            if self.sent == self.count:
                return self.result()
            # Each later tap gets a private view valid only for this verified frame and this queue entry.
            expires = time.monotonic() + 1.8 if self.sent else view.expires
            current = replace(view, token="", epoch=epoch, expires=expires, frame=frame)
            reply = await control.submit(queue, token, current, "tap", {"x": x, "y": y})
            if not reply["ok"]:
                return self.result(reply["error"])
            self.sent += 1
            previous = image
