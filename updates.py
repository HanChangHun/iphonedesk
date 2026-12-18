"""Signed per-user Windows updates. Always stage first, apply only after app shutdown."""

import base64
import hashlib
import json
import logging
import os
import re
import subprocess
import threading
import time
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass
from urllib.parse import urlsplit
from uuid import uuid4

import win32con
import win32file
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from PySide6.QtCore import QObject, QTimer, Signal

from support import INSTALL, ROOT, STATE, VERSION
from update_key import PUBLIC_KEY

PROJECT = "HanChangHun/iphonedesk"
LIST = f"https://api.github.com/repos/{PROJECT}/releases?per_page=30"
HOSTS = {
    "api.github.com",
    "github.com",
    "release-assets.githubusercontent.com",
    "github-releases.githubusercontent.com",
    "objects.githubusercontent.com",
}
CACHE = STATE / "updates"
STAGED_FILE = "iPhoneDesk-Update.exe"
MAX_SIZE = 64 * 1024 * 1024
DAILY = 24 * 3600
SEMVER = re.compile(
    r"(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})(?:-rc\.([1-9][0-9]{0,5}))?"
)


def order(value):
    m = SEMVER.fullmatch(value) if isinstance(value, str) else None
    if not m:
        raise ValueError("Unsupported release version")
    major, minor, patch, rc = m.groups()
    return int(major), int(minor), int(patch), rc is None, int(rc or "0")


def asset(version, name):
    order(version)
    return f"https://github.com/{PROJECT}/releases/download/v{version}/{name}"


def installer_name(version):
    order(version)
    return f"iPhoneDesk-{version}-Setup-x64.exe"


@dataclass(frozen=True)
class Download:
    version: str
    url: str
    size: int
    sha256: str


def verify(data, signature, expected):
    if not 0 < len(data) <= 4096 or len(signature) != 64:
        raise ValueError("Invalid update envelope")
    Ed25519PublicKey.from_public_bytes(base64.b64decode(PUBLIC_KEY, validate=True)).verify(signature, data)
    value = json.loads(data)
    if not isinstance(value, dict) or set(value) != {"version", "url", "size", "sha256"}:
        raise ValueError("Unexpected fields")
    item = Download(**value)
    if (
        item.version != expected
        or item.url != asset(expected, installer_name(expected))
        or type(item.size) is not int
        or not 0 < item.size <= MAX_SIZE
        or not isinstance(item.sha256, str)
        or not re.fullmatch("[a-f0-9]{64}", item.sha256)
    ):
        raise ValueError("Release mismatch")
    return item


def trusted_url(url):
    u = urlsplit(url)
    if u.scheme != "https" or u.netloc not in HOSTS or u.fragment:
        raise ValueError("Unexpected update host")


class GitHubRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        trusted_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, limit):
    trusted_url(url)
    request = urllib.request.Request(
        url, headers={"User-Agent": "iPhoneDesk-Updater", "Accept-Encoding": "identity"}
    )
    with urllib.request.build_opener(GitHubRedirect()).open(request, timeout=15) as response:
        trusted_url(response.geturl())
        if response.status != 200 or int(response.headers.get("Content-Length", "0")) > limit:
            raise ValueError("Unexpected update response")
        block = response.read(limit + 1)
        if not block or len(block) > limit:
            raise ValueError("Empty or oversized update")
        return block


def next_version(entries, current):
    if not isinstance(entries, list):
        raise TypeError("Invalid list")
    options = []
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("draft") is not False:
            continue
        tag = entry.get("tag_name")
        if not isinstance(tag, str) or not tag.startswith("v") or not SEMVER.fullmatch(tag[1:]):
            continue
        candidate = tag[1:]
        if "-rc." not in current and (entry.get("prerelease") or "-rc." in candidate):
            continue
        if order(candidate) > order(current):
            options.append(candidate)
    return max(options, key=order, default=None)


def check_binary(data, item):
    if (
        len(data) != item.size
        or not data.startswith(b"MZ")
        or hashlib.sha256(data).hexdigest() != item.sha256
    ):
        raise ValueError("Incorrect update file")


def regular(path):
    return path.resolve() == path and not (
        path.is_symlink() or path.is_junction() or os.path.isreserved(path)
    )


def pending(current, folder):
    if not folder.is_dir() or not regular(folder):
        return None
    marker = folder / "pending.json"
    if not marker.is_file() or not regular(marker) or marker.stat().st_size > 8192:
        return None
    entry = json.loads(marker.read_bytes())
    if (
        not isinstance(entry, dict)
        or set(entry) != {"manifest", "signature", "version"}
        or not all(isinstance(v, str) for v in entry.values())
    ):
        raise ValueError("Invalid pending update")
    version = entry["version"]
    if order(version) <= order(current) or ("-rc." not in current and "-rc." in version):
        return None
    item = verify(
        base64.b64decode(entry["manifest"], validate=True),
        base64.b64decode(entry["signature"], validate=True),
        version,
    )
    path = folder / STAGED_FILE
    if not path.is_file() or not regular(path) or path.stat().st_size != item.size:
        raise ValueError("Staged download unavailable")
    check_binary(path.read_bytes(), item)
    return version, path


def save(folder, name, content):
    new = folder / (uuid4().hex + ".part")
    with new.open("xb") as out:
        out.write(content)
        out.flush()
        os.fsync(out.fileno())
    os.replace(new, folder / name)


def stage(version, folder, get=fetch):
    data = get(asset(version, "update.json"), 4096)
    signature = get(asset(version, "update.sig"), 64)
    item = verify(data, signature, version)
    raw = get(item.url, item.size)
    check_binary(raw, item)
    folder.mkdir(parents=True, exist_ok=True)
    if not regular(folder):
        raise ValueError("Unexpected update storage")
    save(folder, STAGED_FILE, raw)
    marker = {
        "version": version,
        "manifest": base64.b64encode(data).decode("ascii"),
        "signature": base64.b64encode(signature).decode("ascii"),
    }
    save(folder, "pending.json", json.dumps(marker).encode("ascii"))


def check(current=VERSION, folder=CACHE, get=fetch):
    version = next_version(json.loads(get(LIST, 512 * 1024)), current)
    if version:
        try:
            existing = pending(current, folder)
        except (InvalidSignature, ValueError, TypeError, KeyError, OSError):
            existing = None
        if existing is not None and order(existing[0]) >= order(version):
            return existing[0]
        stage(version, folder, get)
        return pending(current, folder)[0]
    return ""


@contextmanager
def locked_update(path):
    """Hold the checked file against writes or replacement until CreateProcess returns."""
    if not regular(path) or not path.is_file():
        raise ValueError("Unexpected installer path")
    handle = win32file.CreateFile(
        str(path),
        win32con.GENERIC_READ,
        win32con.FILE_SHARE_READ,
        None,
        win32con.OPEN_EXISTING,
        win32con.FILE_ATTRIBUTE_NORMAL,
        None,
    )
    try:
        yield
    finally:
        handle.Close()


def launch(current, folder, home):
    path = folder / STAGED_FILE
    if not path.is_file():
        return False
    with locked_update(path):
        result = pending(current, folder)
        if result is None or result[1] != path:
            return False
        subprocess.Popen([str(path), "--update"], cwd=home, close_fds=True)
        return True


def installed():
    if INSTALL is None:
        return False
    try:
        return (INSTALL / "current.txt").read_text(encoding="ascii").strip() == ROOT.parent.name
    except (OSError, UnicodeError):
        return False


class Updates(QObject):
    """Only installed builds check GitHub. No polling in source checkouts or development tests."""

    finished = Signal(str, bool, bool, int)

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.enabled = window.settings.value("updates/automatic", True, type=bool) is True
        self.busy = False
        self.ready = ""
        self.requested = False
        self.generation = 0
        self.finished.connect(self.complete)
        self.timer = QTimer(self)
        self.timer.setInterval(60 * 60 * 1000)
        self.timer.timeout.connect(self.due)
        self.timer.start()
        QTimer.singleShot(12000, self.due)

    def due(self):
        if not self.enabled or self.busy or self.ready or self.window.closing:
            return
        try:
            previous = int(self.window.settings.value("updates/last", 0))
        except (ValueError, TypeError):
            previous = 0
        if not 0 <= time.time() - previous < DAILY:
            self.start()

    def toggle(self, value):
        self.enabled = bool(value)
        self.window.settings.setValue("updates/automatic", self.enabled)
        self.window.settings.sync()
        self.generation += 1
        self.requested = False
        self.ready = ""
        if self.enabled:
            self.due()

    def start(self, manual=False):
        if self.busy or self.window.closing:
            return
        self.busy = True
        generation = self.generation

        def work():
            try:
                result = check()
                success = True
            except Exception:  # noqa: BLE001 - updates must not affect the phone session
                result = ""
                success = False
            try:
                self.finished.emit(result, success, manual, generation)
            except RuntimeError:
                pass  # the user already closed the app

        threading.Thread(target=work, name="iPhone Desk update", daemon=True).start()

    def complete(self, version, success, manual, generation):
        self.busy = False
        if generation != self.generation or self.window.closing:
            return
        if success:
            self.window.settings.setValue("updates/last", int(time.time()))
            self.window.settings.sync()
            self.ready = version
            self.requested = manual and bool(version)
        if manual:
            self.window.toast(
                "업데이트를 확인할 수 없습니다."
                if not success
                else "앱을 닫으면 업데이트합니다."
                if version
                else "최신 버전입니다."
            )

    def add_menu(self, menu):
        ui = self.window.ui
        box = menu.addMenu(ui("업데이트"))
        box.addAction(f"iPhone Desk  {VERSION}").setEnabled(False)
        option = box.addAction(ui("자동 업데이트"))
        option.setCheckable(True)
        option.setChecked(self.enabled)
        option.toggled.connect(self.toggle)
        label = "종료 시 설치 예정" if self.ready else "확인 중…" if self.busy else "지금 확인"
        action = box.addAction(ui(label))
        action.setEnabled(not self.busy and not self.ready)
        action.triggered.connect(lambda: self.start(True))

    def apply_on_exit(self):
        if (not self.enabled and not self.requested) or not installed():
            return
        try:
            launch(VERSION, CACHE, INSTALL)
        except Exception:  # noqa: BLE001 - retain the current working installation
            logging.getLogger(__name__).debug("Update postponed")
