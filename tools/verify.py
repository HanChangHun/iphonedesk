"""Run the offline review checks against a source checkout or its extracted Windows build."""

import argparse
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--soak", action="store_true", help="Also decode one minute of synthetic video")
    args = cli.parse_args()
    # With the isolated portable runtime, all application imports must resolve
    # in the bundle. Append the checkout only after loading the app modules.
    if not sys.flags.isolated:
        sys.path.insert(0, str(ROOT))
    import desk
    import deskctl
    import engine
    import language
    import link
    import local_pipe
    import phone_clipboard
    import phone_commands
    import picture
    import probe
    import selfcheck
    import support
    import taskbar
    import updates
    import wifi_address
    import wireless

    modules = (
        desk,
        deskctl,
        engine,
        language,
        link,
        local_pipe,
        phone_clipboard,
        phone_commands,
        picture,
        probe,
        selfcheck,
        support,
        taskbar,
        updates,
        wifi_address,
        wireless,
    )
    if any(Path(m.__file__).resolve().parent != support.ROOT for m in modules):
        raise RuntimeError("Mixed application directories")
    if sys.flags.isolated and not support.PORTABLE:
        raise RuntimeError("Expected a portable runtime")
    flags = ["-I"] if support.PORTABLE else []
    python = [sys.executable, *flags, "-B", "-X", "utf8"]
    subprocess.run([*python, str(support.ROOT / "selfcheck.py")], check=True, timeout=180)
    if support.PORTABLE:
        sys.path.append(str(ROOT))
    tests = unittest.defaultTestLoader.loadTestsFromNames(
        [
            "test_desk",
            "test_stability",
            "test_clipboard",
            "test_wifi_address",
            "test_picture",
            "test_commands",
            "test_taskbar",
            "test_updates",
            "test_setup",
        ]
    )
    # A portable test run shares an installation with the user's desktop app.
    # Never read or modify the real per-phone address preferences.
    with (
        TemporaryDirectory() as temp,
        patch.object(wifi_address, "PROFILE", Path(temp) / "wifi-addresses.ini"),
    ):
        results = unittest.TextTestRunner().run(tests)
    if not results.wasSuccessful() or not results.testsRun:
        return 1
    if args.soak:
        subprocess.run([*python, str(ROOT / "tools" / "soak.py")], check=True, timeout=180)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
