"""Local-only checks. No device discovery, pairing, credentials or clipboard access."""

import hashlib
import importlib.metadata
import json
import logging
import struct
import sys
from pathlib import Path

from support import APP_NAME, PORTABLE, ROOT, VERSION, dependencies

# One solid 128 x 96 YUV image (92,164,72) encoded with x265, without SEI.
# Each HEVC unit has the same big-endian length prefix as a phone packet.
SAMPLE = bytes.fromhex(
    "0000001840010c01ffff01600000030090000003000003001eba02400000002842010101600000030090000003000003"
    "001ea010206165ba4a4c2e6808000003000800000300f040000000064401c0718112000000172801ade0c7a7ff4bae82"
    "d9c3fb9123ef0f23eb8476e450"
)


def check_platform():
    if sys.platform != "win32" or sys.version_info[:2] != (3, 13) or struct.calcsize("P") != 8:
        raise RuntimeError("Windows x64 with Python 3.13 required")
    if PORTABLE:
        root = ROOT.parent
        if not sys.flags.isolated or any(not Path(path).resolve().is_relative_to(root) for path in sys.path):
            raise RuntimeError("Unexpected import path")
    return "3.13 x64"


def check_packages():
    packages = dependencies()
    for name, (version, _) in packages.items():
        if importlib.metadata.version(name) != version:
            raise RuntimeError("Dependency version mismatch")
    return len(packages)


def check_manifest(base):
    entries = (base / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()
    seen = set()
    checked = {base}
    for entry in entries:
        expected, name = entry.split("  ", 1)
        path = base / name
        if (
            ".." in Path(name).parts
            or ":" in name
            or path.is_symlink()
            or not path.is_relative_to(base)
            or path in seen
            or not path.is_file()
        ):
            raise ValueError("Invalid file entry")
        if path.parent not in checked:
            if not path.parent.resolve().is_relative_to(base):
                raise ValueError("Invalid file location")
            checked.add(path.parent)
        seen.add(path)
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                raise ValueError("File mismatch")
    if not seen or seen != {p for p in base.rglob("*") if p.is_file() and p != base / "SHA256SUMS.txt"}:
        raise ValueError("File list mismatch")
    return len(seen)


def check_video():
    from iphonedesk.device.picture import Render

    image, width, height, rotation = Render().draw([b"\0\0\0\0\2" + SAMPLE], (128, 96), 0)
    if (width, height, rotation, image.format.name) != (128, 96, 0, "bgra"):
        raise ValueError("Frame geometry mismatch")
    pixel = memoryview(image.planes[0])[:4]
    if any(abs(channel - ref) > 4 for channel, ref in zip(pixel, (160, 118, 0, 255), strict=True)):
        raise ValueError("Frame pixel mismatch")
    return "HEVC 128x96"


def check_ui():
    from unittest.mock import patch

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    from iphonedesk.device import profile
    from iphonedesk.engine import Engine
    from iphonedesk.ui import window as desk

    app = QApplication.instance() or QApplication([APP_NAME])
    app.setStyle("Fusion")
    with patch.object(desk, "QSettings") as config, patch.object(profile, "registered", return_value=False):
        config.return_value.contains.return_value = False
        config.return_value.value.return_value = False
        worker = Engine()
        window = desk.Window(worker)
        window.picker.prepare_search()
        window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        try:
            window.show()
            app.processEvents()
            if window.windowIcon().pixmap(32, 32).isNull() or worker.thread.is_alive() or worker.enabled:
                raise RuntimeError("Startup mismatch")
            if window.picker.connect_btn.isEnabled() or window.picker.wifi_btn.isEnabled():
                raise RuntimeError("No device selected")
            return "Qt"
        finally:
            window.hide()
            window.deleteLater()
            app.processEvents()


def check_services():
    """Exercise the deferred imports during installation without starting a worker or a scan."""
    for name in (
        "iphonedesk.connection",
        "iphonedesk.commands.control",
        "iphonedesk.device.clipboard",
        "iphonedesk.media.session",
        "iphonedesk.recovery",
        "iphonedesk.video",
        "pymobiledevice3.remote.userspace_tunnel",
        "pymobiledevice3.services.power_assertion",
    ):
        importlib.import_module(name)
    return "CoreDevice"


def run():
    logging.disable(logging.CRITICAL)
    checks = {"platform": check_platform}
    if PORTABLE:
        checks["files"] = lambda: check_manifest(ROOT.parent)
    checks.update(packages=check_packages, video=check_video, ui=check_ui, services=check_services)
    results = {"version": VERSION, "portable": PORTABLE}
    for key, fn in checks.items():
        try:
            results[key] = fn()
        except Exception as exc:  # noqa: BLE001 - never print local paths or user data
            results.update(ok=False, failed=key, error=type(exc).__name__)
            break
    else:
        results["ok"] = True
    return results


if __name__ == "__main__":
    report = run()
    print(json.dumps(report, ensure_ascii=True))
    raise SystemExit(0 if report["ok"] else 1)
