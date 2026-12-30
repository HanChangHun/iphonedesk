"""Record a USB-approved Wi-Fi registration as one recoverable step."""

import contextlib
import hashlib
import os
import re
from stat import S_ISREG

from PySide6.QtCore import QIODevice, QLockFile, QSaveFile

from iphonedesk.device import link, profile, wifi_trust, wireless
from iphonedesk.device.link import NotReady
from iphonedesk.device.profile import RECOVERY_FAILED
from iphonedesk.diagnostics import Code

SAVE_FAILED = "PC에 저장하지 못했습니다. iPhone에서 페어링을 확인하세요."
INTERRUPTED = profile.INTERRUPTED


def _undo_record(path, identity):
    with contextlib.suppress(FileNotFoundError):
        current = path.lstat()
        if S_ISREG(current.st_mode) and os.path.samestat(current, identity):
            path.unlink()


def _pending():
    return wireless.WIFI_TARGET.with_suffix(".pending")


def require_ready():
    """Never use a profile with an incomplete or unreadable registration."""
    try:
        _pending().lstat()
    except FileNotFoundError:
        return
    except OSError:
        pass
    raise NotReady(RECOVERY_FAILED, code=Code.PAIRING)


@contextlib.contextmanager
def _registration_lock():
    _pending().parent.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(_pending()) + ".lock")
    lock.setStaleLockTime(0)  # Never take over a live writer just because disk I/O is slow.
    if not lock.tryLock(0):
        raise NotReady(RECOVERY_FAILED, code=Code.PAIRING)
    try:
        yield
    finally:
        lock.unlock()


def _begin_registration(digest, allowed, sealed=None):
    """Journal new permissions and the fingerprint of a newly created protected record."""
    require_ready()
    path = wireless.WIFI_TARGET
    wifi = link.read_hashes(path, wifi=True) if path.exists() else set()
    add_wifi = digest not in wifi
    # A missing USB list must never turn a previously restricted profile into an open one.
    pin = "-" if allowed is None else str(int(digest not in allowed))
    data = f"{digest} {int(add_wifi)}{pin}".encode("ascii")
    if sealed is not None and not wifi_trust.record_path(path.parent, digest).exists():
        data += b" " + hashlib.sha256(sealed).hexdigest().encode("ascii")
    marker = QSaveFile(str(_pending()))
    if not marker.open(QIODevice.OpenModeFlag.WriteOnly):
        raise NotReady(SAVE_FAILED, code=Code.PAIRING)
    if marker.write(data) != len(data) or not marker.commit():
        raise NotReady(SAVE_FAILED, code=Code.PAIRING)


def _restore_permissions():
    # Only subtract this request's additions. Never delete library records, follow a stored
    # path, restore an entire old list, or turn a required USB list into unrestricted mode.
    marker = _pending()
    if not S_ISREG(marker.lstat().st_mode):
        raise NotReady(RECOVERY_FAILED, code=Code.PAIRING)
    with marker.open("rb") as data:
        match = re.fullmatch(rb"([0-9a-f]{64}) ([01])([01-])(?: ([0-9a-f]{64}))?", data.read(133))
    if not match:
        raise NotReady(RECOVERY_FAILED, code=Code.PAIRING)
    digest = match[1].decode("ascii")
    for path, added, wifi in ((link.TARGET, match[3], False), (wireless.WIFI_TARGET, match[2], True)):
        if added == b"-" or (wifi and added == b"0"):
            continue
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            if wifi:  # Exited before the first Wi-Fi entry was written.
                continue
            raise
        if not S_ISREG(mode):
            raise NotReady(RECOVERY_FAILED, code=Code.PAIRING)
        pins = link.read_hashes(path, wifi=wifi)
        if added == b"1" and digest in pins:
            link.write_hashes(path, pins - {digest}, wifi=wifi)
    if match[4]:
        # A crash can leave the new key behind even if the selector already
        # existed in a legacy profile. Never delete a replacement or follow a link.
        path = wifi_trust.record_path(wireless.WIFI_TARGET.parent, digest)
        with contextlib.suppress(FileNotFoundError):
            identity = path.lstat()
            if not S_ISREG(identity.st_mode):
                raise NotReady(RECOVERY_FAILED, code=Code.PAIRING)
            with path.open("rb") as record:
                sealed = record.read(wifi_trust.MAX_RECORD + 1)
            fingerprint = hashlib.sha256(sealed).hexdigest().encode("ascii")
            if len(sealed) <= wifi_trust.MAX_RECORD and fingerprint == match[4]:
                _undo_record(path, identity)
    marker.unlink()


def recover_interrupted():
    """Run between requests, before discovery. A failed cleanup can safely be retried."""
    try:
        _pending().lstat()
    except FileNotFoundError:
        return False
    except OSError:
        raise NotReady(RECOVERY_FAILED, code=Code.PAIRING) from None
    try:
        with _registration_lock():
            _restore_permissions()
    except (OSError, NotReady):
        raise NotReady(RECOVERY_FAILED, code=Code.PAIRING) from None
    return True


@contextlib.contextmanager
def _registration(digest, sealed):
    with _registration_lock():
        allowed = link.allowed_phones()
        _begin_registration(digest, allowed, sealed)
        try:
            yield allowed
        except BaseException:
            # Keep the marker if cleanup failed, so the next start can retry it.
            _restore_permissions()
            raise
        else:
            _pending().unlink()


def publish_usb(serial, sealed, check):
    """Stage the selector first. Replace a working key only after the final selection check."""
    digest = link.device_hash(serial)
    wifi = wireless.WIFI_TARGET
    try:
        with _registration(digest, sealed) as allowed:
            check()
            if allowed is not None and digest not in allowed:
                raise NotReady(SAVE_FAILED, code=Code.PAIRING)
            link.remember(wifi, digest, wifi=True)
            wifi_trust.save_usb(wifi.parent, serial, sealed, check=check)
    except OSError:
        raise NotReady(SAVE_FAILED, code=Code.PAIRING) from None
