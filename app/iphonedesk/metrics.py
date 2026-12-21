"""A local seven-day counter and a one-bit daily activity report for consenting profiles."""

import json
import re
import threading
from contextlib import closing
from datetime import UTC, datetime
from http.client import HTTPConnection, HTTPSConnection

from support import VERSION

# Change only in the reviewed source of a build with an approved receiver.
# Never read a destination from the profile, a command line or an update response.
COLLECTOR_HOST = "iphonedesk-activity.ehwjs1915.workers.dev"
PATH = "/v1/activity"
ACTIVE_MS = 5 * 60 * 1000
REGULAR_DAYS = 3
WINDOW_DAYS = 7
MAX_GAP_MS = 2500


def utc_day():
    return datetime.now(UTC).date().toordinal()


class ActiveDays:
    """Only today's capped viewing time and one qualifying bit per UTC day survive restarts."""

    def __init__(self, today, saved=""):
        self.day = today
        self.elapsed = self.days = 0
        self.previous = None
        if isinstance(saved, str) and re.fullmatch(r"[0-9]{1,7}:[0-9]{1,6}:[0-9]{1,3}", saved):
            day, elapsed, days = map(int, saved.split(":"))
            if (
                0 < day <= datetime.max.toordinal()
                and 0 <= elapsed <= ACTIVE_MS
                and days < 1 << WINDOW_DAYS
                and bool(days & 1) == (elapsed == ACTIVE_MS)
            ):
                self.day, self.elapsed, self.days = day, elapsed, days
                self.advance(today)

    def saved(self):
        return f"{self.day}:{self.elapsed}:{self.days}"

    def advance(self, today):
        if today > self.day:
            gap = min(today - self.day, WINDOW_DAYS)
            self.days = (self.days << gap) & ((1 << WINDOW_DAYS) - 1)
            self.day, self.elapsed, self.previous = today, 0, None

    def sample(self, today, now_ms, view):
        """Return the regular-use flag once on qualification. None means no report."""
        self.advance(today)
        last = self.previous
        # If the clock moves back, do not revisit a day we have already counted.
        if view is None or today != self.day or self.days & 1:
            self.previous = None
            return None
        self.previous = now_ms, view
        if last is None or last[1] != view:
            return None
        interval = now_ms - last[0]
        if not 0 < interval <= MAX_GAP_MS:
            return None
        self.elapsed = min(ACTIVE_MS, self.elapsed + interval)
        if self.elapsed < ACTIVE_MS:
            return None
        self.days |= 1
        self.previous = None
        return self.days.bit_count() >= REGULAR_DAYS


def payload(regular):
    if type(regular) is not bool:
        return None
    if not re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,4}", VERSION, re.ASCII):
        return None
    data = {"version": VERSION, "regular": regular}
    return json.dumps(data, separators=(",", ":")).encode("ascii")


class Sharing:
    """Best effort only. No queue, retry or persistent client identifier."""

    def __init__(self, *, local_port=None):
        if local_port is not None and (type(local_port) is not int or not 0 < local_port < 65536):
            raise ValueError("Invalid local test port")
        self.local_port = local_port
        self.host = COLLECTOR_HOST
        self.scope = f"https://{self.host}{PATH}" if self.host else ""
        if self.local_port:
            self.scope = f"http://127.0.0.1:{self.local_port}{PATH}"
        self._lock = threading.Lock()
        self._permission = None
        self._worker = None

    @property
    def permission(self):
        with self._lock:
            return self._permission

    def enable(self, enabled):
        with self._lock:
            if enabled is True and self.scope:
                if self._permission is None:
                    self._permission = object()
            else:
                self._permission = None

    def submit(self, permission, regular):
        data = payload(regular)
        if not data or permission is None:
            return
        with self._lock:
            if permission is not self._permission or self._worker is not None:
                return
            try:
                self._worker = threading.Thread(
                    target=self._send, args=(permission, data), name="Daily activity", daemon=True
                )
                self._worker.start()
            except RuntimeError:
                self._worker = None

    def _connection(self):
        # Only the source trial creates this receiver, on an OS-assigned loopback port.
        if self.local_port:
            return HTTPConnection("127.0.0.1", self.local_port, timeout=4)
        return HTTPSConnection(self.host, timeout=4)

    def _send(self, permission, data):
        try:
            # No redirects, default credentials, cookies or retries.
            if self.permission is not permission:
                return
            with closing(self._connection()) as connection:
                connection.connect()
                if self.permission is permission:
                    connection.request("POST", PATH, data, {"Content-Type": "application/json"})
                    connection.getresponse().close()
        except Exception:  # noqa: BLE001 - drop the optional report without logging its contents
            return
        finally:
            with self._lock:
                self._worker = None
