"""Optional connection counts. No report, phone object or credential enters the sender."""

import json
import re
import threading
from collections import deque
from contextlib import closing
from http.client import HTTPConnection, HTTPSConnection

from support import VERSION

# Change only in the reviewed source of a build with an approved receiver.
# Never read a destination from the profile, a command line or an update response.
COLLECTOR_HOST = ""
PATH = "/v1/connections"
QUEUE_LIMIT = 8


def payload(transport, result):
    if type(transport) is not str or transport not in ("usb", "wifi"):
        return None
    if type(result) is not str or result not in ("ok", "fail"):
        return None
    if not re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,4}", VERSION, re.ASCII):
        return None
    data = {"version": VERSION, "transport": transport, "result": result}
    return json.dumps(data, separators=(",", ":")).encode("ascii")


class Sharing:
    """Best effort, once per result. The queue and permission tokens are process-local."""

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
        self._pending = deque()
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
                self._pending.clear()

    def submit(self, permission, transport, result):
        data = payload(transport, result)
        if not data or permission is None:
            return
        with self._lock:
            if permission is not self._permission or len(self._pending) >= QUEUE_LIMIT:
                return
            self._pending.append((permission, data))
            if self._worker is None:
                try:
                    self._worker = threading.Thread(
                        target=self._drain, name="Connection results", daemon=True
                    )
                    self._worker.start()
                except RuntimeError:
                    self._worker = None
                    self._pending.clear()

    def _connection(self):
        # Only the source trial creates this receiver, on an OS-assigned loopback port.
        if self.local_port:
            return HTTPConnection("127.0.0.1", self.local_port, timeout=4)
        return HTTPSConnection(self.host, timeout=4)

    def _drain(self):
        while True:
            with self._lock:
                if not self._pending:
                    self._worker = None
                    return
                permission, data = self._pending.popleft()
            try:
                # No redirects, default credentials, cookies or retries.
                if self.permission is not permission:
                    continue
                with closing(self._connection()) as connection:
                    connection.connect()
                    # Consent may have been revoked during DNS resolution or TLS setup.
                    if self.permission is permission:
                        connection.request("POST", PATH, data, {"Content-Type": "application/json"})
                        connection.getresponse().close()
            except Exception:  # noqa: BLE001, S112 - do not log or retry optional metrics
                continue
