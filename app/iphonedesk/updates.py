"""Check for releases in the background. Only an explicit click can install and restart."""

import base64
import hashlib
import json
import math
import os
import re
import subprocess
import threading
import time
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from uuid import uuid4

import pywintypes
import win32con
import win32file
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QWidget

from iphonedesk.update_key import PUBLIC_KEY
from support import APP_NAME, INSTALL, ROOT, STATE, VERSION

PROJECT = "HanChangHun/iphonedesk"
PAGE_SIZE = 30
LIST = f"https://api.github.com/repos/{PROJECT}/releases?per_page={PAGE_SIZE}"
# Keep the previous total byte budget for the same 30 releases, now in one response.
LIST_LIMIT = 3 * 1024 * 1024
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
MAX_PORTABLE_SIZE = 512 * 1024 * 1024
PORTABLE_FILE = "portable-update.json"
PORTABLE_LIMIT = 4096
PORTABLE_DOMAIN = b"iPhoneDesk portable release v1\x00"
CHECK_INTERVAL = 6 * 3600
RETRY_INTERVAL = 15 * 60
DAILY = 24 * 3600
PROOF_FILE = "update-proof.json"
PROOF_LIFETIME = 180 * DAILY
CLOCK_SKEW = 300
PROOF_DOMAIN = b"iPhone Desk release proof v1\x00"
KEY_DOMAIN = b"iPhone Desk signing delegation v1\x00"
LAST_LEGACY = "1.0.0"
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


def portable_name(version):
    order(version)
    return f"iPhoneDesk-{version}-Portable-x64.zip"


@dataclass(frozen=True)
class Download:
    version: str
    url: str
    size: int
    sha256: str


class ExpiredProof(ValueError):
    """A correctly signed update has reached the end of its lifetime."""


class FutureProof(ValueError):
    """The local clock is earlier than the signed validity window."""


class ReleaseChanged(ValueError):
    """The selected release is no longer the current offer."""


@dataclass(frozen=True)
class RateLimit:
    until: int
    known: bool = True

    def message(self):
        if not self.known:
            return "GitHub 요청 한도에 도달했습니다. 잠시 후 다시 시도하세요."
        local = time.strftime("%H:%M:%S", time.localtime(self.until))
        return f"GitHub 요청 한도에 도달했습니다. {local} 이후 다시 시도하세요."


def http_failure(error):
    """Use the response we already have. Never poll GitHub for quota or display its error body."""
    headers = {key.lower(): value.strip() for key, value in (error.headers or {}).items()}
    exhausted = headers.get("x-ratelimit-remaining") == "0"
    retry = headers.get("retry-after", "")
    if error.code == 403 and not (exhausted or retry):
        # GitHub may signal a secondary limit in the body alone.
        try:
            body = error.read(1024).lower()
            limited = b"secondary rate limit" in body or b"api rate limit exceeded" in body
        except (OSError, HTTPException, ValueError):
            limited = False
        if not limited:
            return "GitHub에서 접근을 거부했습니다. 네트워크 설정을 확인하세요."
    if error.code in (403, 429):
        now = time.time()
        deadlines = []
        if re.fullmatch(r"[0-9]{1,5}", retry) and 0 < int(retry) <= DAILY:
            deadlines.append(math.ceil(now + int(retry)))
        reset = headers.get("x-ratelimit-reset", "")
        if exhausted and re.fullmatch(r"[0-9]{1,11}", reset) and now < int(reset) <= now + DAILY:
            deadlines.append(int(reset))
        if deadlines:
            return RateLimit(max(deadlines))
        return RateLimit(math.ceil(now + 60), known=False)
    if error.code == 404:
        return "업데이트 파일을 찾을 수 없습니다. 새 버전을 다시 확인하세요."
    return "GitHub에 연결하지 못했습니다. 잠시 후 다시 시도하세요."


def verify(data, signature, expected):
    if not 0 < len(data) <= 4096 or len(signature) != 64:
        raise ValueError("Invalid update envelope")
    Ed25519PublicKey.from_public_bytes(base64.b64decode(PUBLIC_KEY, validate=True)).verify(signature, data)
    return _download(json.loads(data), expected, installer_name(expected), MAX_SIZE)


def _download(value, expected, name, limit):
    if not isinstance(value, dict) or set(value) != {"version", "url", "size", "sha256"}:
        raise ValueError("Unexpected fields")
    item = Download(**value)
    if (
        item.version != expected
        or item.url != asset(expected, name)
        or type(item.size) is not int
        or not 0 < item.size <= limit
        or not isinstance(item.sha256, str)
        or not re.fullmatch("[a-f0-9]{64}", item.sha256)
    ):
        raise ValueError("Release mismatch")
    return item


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def encode(data):
    return base64.b64encode(data).decode("ascii")


def decode(value, length=None):
    if not isinstance(value, str):
        raise ValueError("Expected a base64 string")  # noqa: TRY004 - malformed manifest field
    data = base64.b64decode(value, validate=True)
    if encode(data) != value or (length is not None and len(data) != length):
        raise ValueError("Invalid signed field")
    return data


def delegation(generation, key):
    return KEY_DOMAIN + canonical({"generation": generation, "key": key, "project": PROJECT})


def release_key(generation, key, certificate):
    """A new release key must be authorized by the original, pinned update key."""
    if type(generation) is not int or not 0 <= generation <= 2**31 - 1:
        raise ValueError("Invalid signing generation")
    public = Ed25519PublicKey.from_public_bytes(decode(key, 32))
    if generation == 0:
        if key != PUBLIC_KEY or certificate != "":
            raise ValueError("Unexpected root key")
    else:
        if key == PUBLIC_KEY:
            raise ValueError("A delegated key must be distinct")
        root = Ed25519PublicKey.from_public_bytes(decode(PUBLIC_KEY, 32))
        root.verify(decode(certificate, 64), delegation(generation, key))
    return public


def verify_proof(raw, data, *, historical=False):
    """Authenticate the supplied bytes plus a bounded lifetime and release-key generation."""
    if not 0 < len(raw) <= 2048:
        raise ValueError("Invalid release proof size")
    proof = json.loads(raw)
    if (
        not isinstance(proof, dict)
        or set(proof) != {"generation", "key", "certificate", "manifest", "issued", "expires", "signature"}
        or raw != canonical(proof)
        or proof["manifest"] != hashlib.sha256(data).hexdigest()
    ):
        raise ValueError("Invalid release proof")
    key = release_key(proof["generation"], proof["key"], proof["certificate"])
    signature = decode(proof.pop("signature"), 64)
    key.verify(signature, PROOF_DOMAIN + canonical(proof))
    start, end = proof["issued"], proof["expires"]
    if type(start) is not int or type(end) is not int or not 0 < start < end <= start + PROOF_LIFETIME:
        raise ValueError("Invalid release lifetime")
    # A previous signed record can establish a floor after its expiry. It can never authorize a launch.
    if not historical:
        now = time.time()
        if now >= end:
            raise ExpiredProof("Release proof expired")
        if now < start - CLOCK_SKEW:
            raise FutureProof("Release proof not yet valid")
    return proof


def verify_portable(raw, expected):
    """Check both the pinned signature and the time-limited release proof for this ZIP."""
    if not 0 < len(raw) <= PORTABLE_LIMIT:
        raise ValueError("Invalid portable release size")
    envelope = json.loads(raw)
    if (
        not isinstance(envelope, dict)
        or set(envelope) != {"archive", "signature", "proof"}
        or raw != canonical(envelope)
    ):
        raise ValueError("Invalid portable release")
    data = PORTABLE_DOMAIN + canonical(envelope["archive"])
    release_key(0, PUBLIC_KEY, "").verify(decode(envelope["signature"], 64), data)
    item = _download(envelope["archive"], expected, portable_name(expected), MAX_PORTABLE_SIZE)
    return item, verify_proof(canonical(envelope["proof"]), data)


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


def releases(get):
    """One request, including previews and releases without portable assets."""
    entries = json.loads(get(LIST, LIST_LIMIT))
    if not isinstance(entries, list) or len(entries) > PAGE_SIZE:
        raise ValueError("Invalid release page")
    return entries


def next_version(entries, current, previews=None):
    """The newest release to offer. Without a choice, only a preview version gets the next preview."""
    if not isinstance(entries, list):
        raise TypeError("Invalid list")
    previews = "-rc." in current if previews is None else previews
    options = []
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("draft") is not False:
            continue
        tag = entry.get("tag_name")
        if not isinstance(tag, str) or not tag.startswith("v") or not SEMVER.fullmatch(tag[1:]):
            continue
        candidate = tag[1:]
        if not previews and (entry.get("prerelease") or "-rc." in candidate):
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


def remove_consumed_marker(marker, raw):
    """Only remove the exact old record. A concurrent download may have replaced it."""
    try:
        handle = win32file.CreateFile(
            str(marker),
            win32con.GENERIC_READ | win32con.DELETE,
            0,
            None,
            win32con.OPEN_EXISTING,
            win32file.FILE_FLAG_OPEN_REPARSE_POINT,
            None,
        )
        try:
            if win32file.ReadFile(handle, len(raw) + 1)[1] == raw:
                win32file.SetFileInformationByHandle(handle, win32file.FileDispositionInfo, True)
        finally:
            handle.Close()
    except pywintypes.error:
        # A busy or read-only cache must not impede the installed application.
        pass


def read_record(marker, *, installed_version=None):
    if not regular(marker) or not marker.is_file() or marker.stat().st_size > 12288:
        raise ValueError("Invalid update record")
    raw = marker.read_bytes()
    entry = json.loads(raw)
    if (
        not isinstance(entry, dict)
        or not all(isinstance(v, str) for v in entry.values())
        or "version" not in entry
    ):
        raise ValueError("Invalid pending update")
    required = {"manifest", "signature", "version"}
    if order(entry["version"]) > order(LAST_LEGACY):
        # A 1.0.0 client cannot write a proof when staging its first upgrade.
        # Retire its signed marker only after the new version is running. Never
        # use a proofless entry to authorize a newer version or establish history.
        if (
            installed_version is not None
            and marker.name == "pending.json"
            and set(entry) == required
            and order(entry["version"]) <= order(installed_version)
        ):
            verify(decode(entry["manifest"]), decode(entry["signature"], 64), entry["version"])
            remove_consumed_marker(marker, raw)
            return None
        required.add("proof")
    if set(entry) != required:
        raise ValueError("Missing or unexpected update fields")
    return entry


def validated(entry, *, historical=False):
    data = decode(entry["manifest"])
    item = verify(data, decode(entry["signature"], 64), entry["version"])
    proof = None
    if order(item.version) > order(LAST_LEGACY):
        proof = verify_proof(decode(entry["proof"]), data, historical=historical)
    return item, proof


def highest(folder):
    record = folder / "highest.json"
    if not record.exists():
        return None
    if not regular(folder):
        raise ValueError("Unexpected update storage")
    return validated(read_record(record), historical=True)


def check_progress(item, proof, folder):
    seen = highest(folder)
    if seen is None:
        return
    previous, prior = seen
    if order(item.version) < order(previous.version) or (
        item.version == previous.version and item != previous
    ):
        raise ValueError("Release version went backwards or changed")
    if prior and (
        not proof
        or proof["generation"] < prior["generation"]
        or (proof["generation"] == prior["generation"] and proof["key"] != prior["key"])
    ):
        raise ValueError("Release signing key went backwards or changed without rotation")


def pending(current, folder, previews=None):
    if not folder.is_dir() or not regular(folder):
        return None
    marker = folder / "pending.json"
    if not marker.exists():
        return None
    entry = read_record(marker, installed_version=current)
    if entry is None:
        return None
    version = entry["version"]
    previews = "-rc." in current if previews is None else previews
    if order(version) <= order(current) or (not previews and "-rc." in version):
        return None
    item, proof = validated(entry)
    check_progress(item, proof, folder)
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
    marker = {"version": version, "manifest": encode(data), "signature": encode(signature)}
    proof = None
    if order(version) > order(LAST_LEGACY):
        raw_proof = get(asset(version, PROOF_FILE), 2048)
        proof = verify_proof(raw_proof, data)
        marker["proof"] = encode(raw_proof)
    check_progress(item, proof, folder)
    raw = get(item.url, item.size)
    check_binary(raw, item)
    folder.mkdir(parents=True, exist_ok=True)
    if not regular(folder):
        raise ValueError("Unexpected update storage")
    record = canonical(marker)
    if proof:
        verify_proof(raw_proof, data)
        check_progress(item, proof, folder)
        save(folder, "highest.json", record)
    save(folder, STAGED_FILE, raw)
    save(folder, "pending.json", record)


def available(current=VERSION, get=fetch, previews=None):
    """Look up a release without downloading an installer or touching the installed cache."""
    return next_version(releases(get), current, previews) or ""


def portable_offer(current=VERSION, get=fetch, previews=None):
    """Look up a signed ZIP on request. Never fetch the archive or use the installer cache."""
    versions = {}
    for release in releases(get):
        version = next_version([release], current, previews)
        if not version:
            continue
        assets = release.get("assets")
        if not isinstance(assets, list) or not all(
            isinstance(a, dict) and isinstance(a.get("name"), str) for a in assets
        ):
            raise ValueError("Invalid release assets")
        names = {portable_name(version), PORTABLE_FILE}
        if any(a.get("name") in names for a in assets):
            if version in versions:
                raise ValueError("Duplicate portable release")
            versions[version] = assets
    if not versions:
        return ""

    version = max(versions, key=order)

    def uploaded(name):
        matches = [a for a in versions[version] if a.get("name") == name]
        if (
            len(matches) != 1
            or matches[0].get("state") != "uploaded"
            or matches[0].get("browser_download_url") != asset(version, name)
        ):
            raise ValueError("Missing or ambiguous portable release asset")
        return matches[0]

    archive = uploaded(portable_name(version))
    uploaded(PORTABLE_FILE)
    raw = get(asset(version, PORTABLE_FILE), PORTABLE_LIMIT)
    item, _ = verify_portable(raw, version)
    if (
        type(archive.get("size")) is not int
        or archive["size"] != item.size
        or archive.get("digest") != "sha256:" + item.sha256
    ):
        raise ValueError("Published ZIP does not match its signed record")
    return item.version


def offer(current=VERSION, folder=CACHE, get=fetch, previews=None):
    version = available(current, get, previews)
    seen = highest(folder)
    # The user may stop getting previews after downloading one.
    left = previews is False and seen and "-rc." in seen[0].version
    if seen and not left and order(seen[0].version) > order(version or current):
        raise ValueError("Release listing is older than the last verified update")
    return version


def check(current=VERSION, folder=CACHE, get=fetch, *, expected=None, previews=None):
    """Stage only the version the user selected, even if the listing has since changed."""
    version = offer(current, folder, get, previews)
    if expected is not None and version != expected:
        raise ReleaseChanged("Release listing changed")
    if version:
        try:
            existing = pending(current, folder, previews)
        except (InvalidSignature, ValueError, TypeError, KeyError, OSError):
            existing = None
        if existing is not None and existing[0] == version:
            return existing[0]
        stage(version, folder, get)
        return pending(current, folder, previews)[0]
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


def launch(current, folder, home, expected, previews=None):
    path = folder / STAGED_FILE
    if not path.is_file():
        return False
    with locked_update(path):
        result = pending(current, folder, previews)
        if result != (expected, path):
            return False
        # Setup waits for the window mutex. Keep the app open if CreateProcess fails.
        subprocess.Popen([str(path), "--update-restart"], cwd=home, close_fds=True)
        return True


def installed():
    if INSTALL is None:
        return False
    try:
        return (INSTALL / "current.txt").read_text(encoding="ascii").strip() == ROOT.parent.name
    except (OSError, UnicodeError):
        return False


class UpdateBanner(QWidget):
    """A single row in the picker. Never cover a shared screen or its controls."""

    def __init__(self, controller):
        super().__init__(controller.window)
        self.setObjectName("updateBanner")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 6, 8, 6)
        row.setSpacing(6)
        self.version = QLabel()
        self.version.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.version.setWordWrap(True)
        self.install = QPushButton()
        self.install.setObjectName("installUpdate")
        self.install.clicked.connect(controller.install)
        self.dismiss = QPushButton("×")
        self.dismiss.setObjectName("dismissUpdate")
        self.dismiss.setFixedSize(28, 28)
        self.dismiss.clicked.connect(controller.dismiss)
        for button in (self.install, self.dismiss):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        row.addWidget(self.version, 1)
        row.addWidget(self.install)
        row.addWidget(self.dismiss)
        controller.window.stack.insertWidget(1, self)

    def refresh(self, ui, version, busy, installing):
        caption = ui("새 버전") + "  v" + version
        self.version.setText(caption)
        self.version.setToolTip(caption)
        self.install.setText(ui("다운로드 중…" if installing else "설치 및 다시 시작").replace("&", "&&"))
        self.install.setEnabled(not busy)
        self.dismiss.setToolTip(ui("나중에"))
        self.dismiss.setAccessibleName(ui("나중에"))
        self.dismiss.setEnabled(not installing)


class Updates(QObject):
    """Offer a release first. Portable builds check signed ZIP metadata only on request."""

    finished = Signal(object, bool, bool, int)

    def __init__(self, window, *, portable=False):
        super().__init__(window)
        self.window = window
        self.portable = portable
        self.offered = ""
        self.enabled = not portable and window.settings.value("updates/automatic", True, type=bool) is True
        preview = "-rc." in VERSION
        self.previews = window.settings.value("updates/previews", preview, type=bool) is True
        if preview and not window.settings.contains("updates/previews"):
            window.settings.setValue("updates/previews", True)  # Keep getting them after the final version.
        self.busy = False
        self.installing = False
        self.banner = None
        self.dismissed = False
        self.generation = 0
        self.retry_key = "updates/portableRetryAt" if portable else "updates/retryAt"
        try:
            retry_at = int(window.settings.value(self.retry_key, 0))
        except (TypeError, ValueError, OverflowError):
            retry_at = 0
        now = time.time()
        self.rate_limit = RateLimit(retry_at) if now < retry_at <= now + DAILY else None
        self.finished.connect(self.complete)
        if self.portable:
            return
        self.timer = QTimer(self)
        # A local time check also catches up after sleep. Only successful queries advance the clock.
        self.timer.setInterval(RETRY_INTERVAL * 1000)
        self.timer.timeout.connect(self.due)
        if self.enabled:
            self.timer.start()
            QTimer.singleShot(12000, self.due)

    def due(self):
        if not self.enabled or self.busy or self.window.closing:
            return
        try:
            previous = int(self.window.settings.value("updates/last", 0))
        except (ValueError, TypeError):
            previous = 0
        if not 0 <= time.time() - previous < CHECK_INTERVAL:
            self.start()

    def toggle(self, value):
        if self.portable or self.installing:
            return
        self.enabled = bool(value)
        self.window.settings.setValue("updates/automatic", self.enabled)
        self.window.settings.sync()
        self.generation += 1
        self.offered = ""
        self.refresh()
        if self.enabled:
            self.timer.start()
            self.due()
        else:
            self.timer.stop()

    def toggle_previews(self, value):
        if self.installing:
            return
        self.previews = bool(value)
        settings = self.window.settings
        settings.setValue("updates/previews", self.previews)
        if not self.portable:
            settings.setValue("updates/last", 0)  # Look again with the new choice.
        settings.sync()
        self.generation += 1
        self.offered = ""
        self.refresh()
        self.due()

    def refresh(self):
        if self.portable:
            return
        if not self.offered or self.dismissed or self.window.state != "pause":
            if self.banner is not None:
                self.banner.hide()
            return
        if self.banner is None:
            self.banner = UpdateBanner(self)
        self.banner.refresh(self.window.ui, self.offered, self.busy, self.installing)
        self.banner.show()

    def dismiss(self):
        if not self.installing:
            self.dismissed = True
            self.refresh()

    def can_restart(self):
        win = self.window
        engine = win.engine
        return (
            win.state == "pause"
            and not engine.minimized
            and not engine.enabled
            and not engine.running
            and engine.media is None
            and not engine.saves.pending()
            and not win.picker.confirming
            and QApplication.activeModalWidget() is None
        )

    def install(self):
        if self.portable or self.busy or self.window.closing or not self.offered:
            return
        if not self.can_restart():
            self.window.toast("연결과 저장을 마친 뒤 다시 시도하세요.")
            return
        if not installed():
            self.window.toast("앱을 다시 열고 업데이트를 확인하세요.")
            return
        self.dismissed = False
        self.installing = True
        self.session = self.window.engine.generation
        self.start(manual=True)

    def start(self, manual=False):
        if self.busy or self.window.closing or (self.portable and not manual):
            return
        if self.rate_limit and time.time() < self.rate_limit.until:
            self.installing = False
            if manual:
                self.window.toast(self.rate_limit.message())
            return
        self.rate_limit = None
        self.busy = True
        self.refresh()
        generation = self.generation
        lookup, previews = portable_offer if self.portable else offer, self.previews
        if self.portable:
            self.offered = ""
        selected = self.offered if self.installing else ""
        if manual and not selected:
            self.window.toast("확인 중…")

        def work():
            success = False
            try:
                result = (
                    check(expected=selected, previews=previews) if selected else lookup(previews=previews)
                )
                success = True
            except HTTPError as error:
                with error:
                    result = http_failure(error)
            except (URLError, TimeoutError, ConnectionError, HTTPException):
                result = "GitHub에 연결하지 못했습니다. 인터넷 연결을 확인하세요."
            except ExpiredProof:
                result = "서명이 만료됐습니다. 공식 GitHub에서 새 버전을 확인하세요."
            except FutureProof:
                result = "서명이 아직 유효하지 않습니다. PC의 날짜와 시간을 확인하세요."
            except ReleaseChanged as error:
                result = error
            except InvalidSignature:
                result = "업데이트 서명을 확인하지 못했습니다. 공식 GitHub에서 파일을 확인하세요."
            except (ValueError, TypeError, KeyError):
                result = "업데이트 파일 검증에 실패했습니다. 공식 GitHub에서 파일을 확인하세요."
            except OSError:
                result = "업데이트 파일을 읽거나 저장하지 못했습니다. 저장 공간과 권한을 확인하세요."
            except Exception:  # noqa: BLE001 - updates must not affect the phone session
                result = "업데이트를 확인하지 못했습니다. 잠시 후 다시 시도하세요."
            try:
                self.finished.emit(result, success, manual, generation)
            except RuntimeError:
                pass  # the user already closed the app

        threading.Thread(target=work, name="iPhoneDesk update", daemon=True).start()

    def complete(self, result, success, manual, generation):
        installing = self.installing
        self.installing = False
        self.busy = False
        if generation != self.generation or self.window.closing:
            return
        if isinstance(result, RateLimit):
            self.rate_limit = result
            if result.known:
                self.window.settings.setValue(self.retry_key, result.until)
                self.window.settings.sync()
            result = result.message()
        if self.portable:
            self.offered = result if success else ""
            if not success:
                self.window.toast(result or "업데이트를 확인하지 못했습니다. 잠시 후 다시 시도하세요.")
            elif result:
                self.window.toast("새 버전이 있습니다. ‘GitHub에서 보기’를 누르세요.")
            else:
                self.window.toast("새 버전이 없습니다.")
            return
        if installing:
            if isinstance(result, ReleaseChanged):
                self.offered = ""
                result = "배포 버전이 변경됐습니다. 새 버전을 다시 확인하세요."
            self.refresh()
            if success:
                self.restart(result)
            else:
                self.window.toast(result)
            return
        if success:
            self.window.settings.setValue("updates/last", int(time.time()))
            self.window.settings.sync()
            if manual or self.offered != result:
                self.dismissed = False
            self.offered = result
        self.refresh()
        if manual:
            if not success:
                self.window.toast(result)
            elif not result:
                self.window.toast("새 버전이 없습니다.")
            elif self.window.state != "pause":
                self.window.toast("새 버전이 있습니다. 연결을 마친 뒤 설치하세요.")
            elif self.window.toast_source == "확인 중…":
                self.window.message.hide()

    def restart(self, version):
        # Connecting (even briefly) during the download cancels the restart.
        if self.session != self.window.engine.generation or not self.can_restart():
            self.window.toast("연결과 저장을 마친 뒤 다시 시도하세요.")
            return
        try:
            started = (
                version == self.offered
                and installed()
                and launch(VERSION, CACHE, INSTALL, version, self.previews)
            )
        except Exception:  # noqa: BLE001 - a failed handoff must leave the app usable
            started = False
        if started:
            self.window.quit_app()
        else:
            self.window.toast("설치 프로그램을 시작하지 못했습니다. 업데이트를 다시 확인하세요.")

    def open_release(self, expected=None):
        if self.window.closing or self.busy or not self.portable or not SEMVER.fullmatch(self.offered):
            return
        if expected is not None and expected != self.offered:
            return
        # Never fall back to an unverified latest release or open an API-supplied URL.
        page = f"https://github.com/{PROJECT}/releases/tag/v{self.offered}"
        if not QDesktopServices.openUrl(QUrl(page)):
            self.window.toast("배포 페이지를 열 수 없습니다. 인터넷 연결을 확인하세요.")

    def add_menu(self, menu):
        ui = self.window.ui
        box = menu.addMenu(ui("업데이트"))
        edition = "  " + ui("포터블") if self.portable else ""
        box.addAction(f"{APP_NAME}  {VERSION}{edition}").setEnabled(False)
        if not self.portable:
            option = box.addAction(ui("업데이트 자동 확인"))
            option.setCheckable(True)
            option.setChecked(self.enabled)
            option.setEnabled(not self.installing)
            option.toggled.connect(self.toggle)
        option = box.addAction(ui("시험판도 받기"))
        option.setCheckable(True)
        option.setChecked(self.previews)
        option.setEnabled(not self.installing)
        option.toggled.connect(self.toggle_previews)
        if not self.portable and self.offered:
            label = "다운로드 중…" if self.installing else "설치 및 다시 시작"
            action = box.addAction(ui(label).replace("&", "&&") + "  v" + self.offered)
            action.setEnabled(not self.busy)
            action.triggered.connect(self.install)
        label = "확인 중…" if self.busy and not self.installing else "지금 확인"
        action = box.addAction(ui(label))
        action.setEnabled(not self.busy)
        action.triggered.connect(lambda: self.start(True))
        if self.portable:
            # A settings row may remain visible until the next Qt event after a recheck.
            version = self.offered
            tag = f"  v{version}" if version else ""
            view = box.addAction(ui("GitHub에서 보기") + tag, lambda: self.open_release(version))
            view.setEnabled(bool(version) and not self.busy)
