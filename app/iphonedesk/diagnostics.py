"""Small, in-memory connection report. Never read recordings, settings or device records."""

from collections import Counter
from dataclasses import dataclass
from enum import StrEnum

from support import EDITION, VERSION


class Code(StrEnum):
    UNKNOWN = "not_checked"
    OK = "ok"
    EMPTY = "not_found"
    NOT_REGISTERED = "not_registered"
    NOT_ADDED = "not_added"
    USB_SERVICE = "usb_service"
    USB_READ = "usb_read"
    TRUST = "trust_required"
    LOCKED = "unlock_required"
    IDENTITY = "device_mismatch"
    DEVICE_TYPE = "not_iphone"
    TIMEOUT = "timeout"
    PAIRING = "pairing_unavailable"
    NETWORK = "network_unavailable"
    OFFLINE = "offline"
    VERSION = "ios_version_unknown"
    UNSUPPORTED = "ios_unsupported"
    DEVELOPER_MODE = "developer_mode_off"
    MEDIA_BUSY = "media_busy"
    NOT_READY = "not_ready"
    LINK_LOST = "link_lost"
    NO_FRAME = "no_frame"
    CANCELLED = "cancelled"
    ERROR = "error"


class Stage(StrEnum):
    FIND = "find"
    CHECK = "check"
    TUNNEL = "tunnel"
    IMAGE = "developer_image"
    OPEN = "open_stream"
    FRAME = "first_frame"
    REGISTER = "register"
    ADD = "add"


@dataclass(frozen=True)
class Scan:
    usb: Code = Code.UNKNOWN
    wifi: Code = Code.UNKNOWN


@dataclass
class Attempt:
    generation: int
    action: str
    stage: Stage
    permission: object | None


START = {"usb": Stage.FIND, "wifi": Stage.CHECK, "register": Stage.REGISTER, "allow": Stage.ADD}


class ConnectionLog:
    """The engine holds its selection lock for each call. Keep only fixed codes and counts."""

    def __init__(self):
        self.scan = Scan()
        self.active = None
        self.last = self.failure = ""
        self.counts = Counter()

    def select(self, gen, action, permission):
        if self.active:
            self.finish(self.active.generation, Code.CANCELLED)
        if type(action) is str and action in START:
            self.active = Attempt(gen, action, START[action], permission)

    def stage(self, gen, stage):
        if self.active and self.active.generation == gen and isinstance(stage, Stage):
            self.active.stage = stage

    def finish(self, gen, code):
        """Return only the fields eligible for sharing, once per explicit connection."""
        attempt = self.active
        if not attempt or attempt.generation != gen:
            return None
        self.active = None
        code = code if isinstance(code, Code) else Code.ERROR
        action = attempt.action
        self.last = f"{action} / {attempt.stage} / {code}"
        if code not in (Code.CANCELLED, Code.OK):
            self.failure = self.last
        if action not in ("usb", "wifi"):
            return None
        result = {Code.OK: "ok", Code.CANCELLED: "cancel"}.get(code, "fail")
        self.counts[action, result] += 1
        if attempt.permission is None or code == Code.CANCELLED:
            return None
        return attempt.permission, action, result

    def report(self):
        lines = [
            f"iPhone Desk {VERSION} ({EDITION})",
            f"USB scan: {self.scan.usb if isinstance(self.scan.usb, Code) else Code.UNKNOWN}",
            f"Wi-Fi scan: {self.scan.wifi if isinstance(self.scan.wifi, Code) else Code.UNKNOWN}",
        ]
        for action, label in (("usb", "USB"), ("wifi", "Wi-Fi")):
            values = "  ".join(f"{k} {self.counts[action, k]}" for k in ("ok", "fail", "cancel"))
            lines.append(f"{label}: {values}")
        if self.active:
            lines.append(f"Now: {self.active.action} / {self.active.stage}")
        if self.last:
            lines.append(f"Last: {self.last}")
        if self.failure and self.failure != self.last:
            lines.append(f"Last error: {self.failure}")
        return "\n".join(lines)
