"""Version, profile paths and the supported Windows dependencies. No device I/O."""

import os
import re
import sys
from pathlib import Path

VERSION = "3.1.5-rc.5"
APP_NAME = "iPhoneDesk"
LAUNCHER = APP_NAME + ".exe"
LEGACY_LAUNCHER = "iPhone Desk.exe"
ROOT = Path(__file__).resolve().parent

# Both Windows builds and the isolated verifier share this explicit allowlist.
APP_MODULES = (
    "desk",
    "deskctl",
    "probe",
    "selfcheck",
    "support",
    "iphonedesk.attachments",
    "iphonedesk.chat",
    "iphonedesk.chat_context",
    "iphonedesk.chat_history",
    "iphonedesk.chat_options",
    "iphonedesk.chat_process",
    "iphonedesk.claude",
    "iphonedesk.commands.chat",
    "iphonedesk.commands.cli",
    "iphonedesk.commands.control",
    "iphonedesk.commands.files",
    "iphonedesk.commands.local_pipe",
    "iphonedesk.commands.reader",
    "iphonedesk.commands.repeat",
    "iphonedesk.commands.schema",
    "iphonedesk.commands.web",
    "iphonedesk.connection",
    "iphonedesk.device.clipboard",
    "iphonedesk.device.link",
    "iphonedesk.device.mdns",
    "iphonedesk.device.pairing",
    "iphonedesk.device.picture",
    "iphonedesk.device.probe",
    "iphonedesk.device.profile",
    "iphonedesk.device.wifi_address",
    "iphonedesk.device.wifi_trust",
    "iphonedesk.device.wireless",
    "iphonedesk.diagnostics",
    "iphonedesk.documents",
    "iphonedesk.engine",
    "iphonedesk.inputs",
    "iphonedesk.media.audio",
    "iphonedesk.media.capture",
    "iphonedesk.media.diagnostics",
    "iphonedesk.media.movie",
    "iphonedesk.media.session",
    "iphonedesk.memory",
    "iphonedesk.memory_text",
    "iphonedesk.metrics",
    "iphonedesk.recovery",
    "iphonedesk.ui.accounts",
    "iphonedesk.ui.chat",
    "iphonedesk.ui.chat_files",
    "iphonedesk.ui.chat_memory",
    "iphonedesk.ui.chat_review",
    "iphonedesk.ui.chat_settings",
    "iphonedesk.ui.chat_text",
    "iphonedesk.ui.diagnostics",
    "iphonedesk.ui.keyboard",
    "iphonedesk.ui.language",
    "iphonedesk.ui.media",
    "iphonedesk.ui.passcode",
    "iphonedesk.ui.picker",
    "iphonedesk.ui.preferences",
    "iphonedesk.ui.releases",
    "iphonedesk.ui.screen",
    "iphonedesk.ui.startup",
    "iphonedesk.ui.style",
    "iphonedesk.ui.taskbar",
    "iphonedesk.ui.wait",
    "iphonedesk.ui.widgets",
    "iphonedesk.ui.window",
    "iphonedesk.unlock",
    "iphonedesk.update_key",
    "iphonedesk.updates",
    "iphonedesk.video",
)


def app_sources():
    """Map each allowed import, including package initializers, to its path under app/."""
    files = {}
    for name in APP_MODULES:
        parts = name.split(".")
        for depth in range(1, len(parts)):
            package = parts[:depth]
            files[".".join(package)] = "/".join(package) + "/__init__.py"
        files[name] = "/".join(parts) + ".py"
    return files


def portable_layout(root, runtime):
    return (
        root.name == "app" and runtime == root.parent / "runtime" and (runtime / "python313._pth").is_file()
    )


def local_data_dir():
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    if not base.is_absolute():
        raise RuntimeError("No local Windows profile")
    return base / "iPhoneDesk"


def state_dir(root, portable):
    # Source checkouts keep device registrations and preferences beside .venv.
    return local_data_dir() if portable else root.parent


PORTABLE = portable_layout(ROOT, Path(sys.executable).resolve().parent)
STATE = state_dir(ROOT, PORTABLE)
REQUIREMENTS = ROOT / "requirements.lock" if PORTABLE else ROOT.parent / "requirements.txt"
# The installed launcher is stable across side-by-side application updates.
INSTALL = (
    ROOT.parents[2]
    if PORTABLE and ROOT.parents[1].name == "versions" and (ROOT.parents[2] / LAUNCHER).is_file()
    else None
)
EDITION = "installed" if INSTALL else "portable" if PORTABLE else "source"


def package_name(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def dependencies(path=REQUIREMENTS):
    packages = {}
    for line in path.read_text(encoding="ascii").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        pin, *hashes = line.split()
        name, version = pin.split("==")
        name = package_name(name)
        if not hashes or not all(re.fullmatch(r"--hash=sha256:[a-f0-9]{64}", h) for h in hashes):
            raise ValueError(f"Missing or invalid download hash for {name}")
        if name in packages or not re.fullmatch(r"[a-z0-9-]+", name):
            raise ValueError("Invalid or duplicate package")
        packages[name] = version, {h.split(":")[1] for h in hashes}
    if not {"pymobiledevice3", "av", "pyside6-essentials", "shiboken6", "pywin32"} <= packages.keys():
        raise ValueError("Incomplete dependency list")
    return packages
