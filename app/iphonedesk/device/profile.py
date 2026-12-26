"""Picker state available before the connection worker imports the iOS services."""

from iphonedesk.diagnostics import Code
from support import STATE

TARGET = STATE / "device.sha256"
NO_WIFI = "# No Wi-Fi registrations"
PIN_REQUIRED = TARGET.is_file() or (STATE / "require-device-pin").is_file()
WIFI_TARGET = STATE / "wifi.sha256"
OFFLINE = "잠금을 풀고 PC와 같은 네트워크에 연결하세요. IP로 찾으려면 ⋯ → Wi-Fi 관리를 여세요."
NO_LAN = "무선 등록에 필요한 사설 IPv4 주소가 없습니다."
INTERRUPTED = "무선 등록이 중단됐습니다. iPhone의 페어링을 확인한 뒤 USB로 다시 등록하세요."
RECOVERY_FAILED = "무선 등록을 정리하지 못했습니다. 다른 창과 저장 폴더를 확인한 뒤 다시 여세요."
USB_HINTS = {
    Code.TRUST: "본인 PC라면 iPhone에서 ‘신뢰’를 누르고 F5로 다시 찾으세요.",
    Code.LOCKED: "iPhone 잠금을 풀고 다시 시도하세요.",
    Code.PAIRING: "USB 페어링 오류입니다. Apple 기기 앱에서 연결을 확인하세요.",
    Code.IDENTITY: "USB 기기가 바뀌었습니다. 다시 연결하고 새로고침하세요.",
    Code.DEVICE_TYPE: "USB에 연결한 기기가 iPhone인지 확인해 주세요.",
    Code.TIMEOUT: "USB 응답이 늦습니다. 잠금을 풀고 다시 찾으세요.",
    Code.USB_READ: "USB 정보를 읽지 못했습니다. Apple 기기 앱을 확인하세요.",
    Code.USB_SERVICE: "USB 기기를 찾을 수 없습니다. Apple 기기 앱을 확인하세요.",
}


class NotReady(Exception):
    def __init__(self, *args, code=Code.NOT_READY):
        super().__init__(*args)
        self.code = code


def read_hashes(path, *, wifi=False):
    """Also accepts the original one-phone files. Never interpret bad data as no pin."""
    try:
        raw = path.read_text(encoding="ascii")
    except (OSError, UnicodeError):
        raise NotReady("등록한 기기 정보를 읽을 수 없습니다.") from None
    if wifi and raw.strip() == NO_WIFI:
        return set()
    data = raw.split()
    if not data or any(len(h) != 64 or set(h) - set("0123456789abcdef") for h in data):
        raise NotReady("등록한 기기 정보를 읽을 수 없습니다.")
    return set(data)


def registered(path=None):
    """A selector makes discovery possible. Only a verified pairing authorizes a connection."""
    if path is None:
        path = WIFI_TARGET
    try:
        return path.is_file() and bool(read_hashes(path, wifi=True))
    except NotReady:
        return False


def display_name(value):
    """Device names are labels only. Keep one line and strip direction overrides."""
    if not isinstance(value, str):
        return ""
    clean = "".join(ch for ch in value if ch.isprintable() or ch.isspace())
    return " ".join(clean.split())[:100]
