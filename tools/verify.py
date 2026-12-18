"""Run the offline review checks against a source checkout or its extracted Windows build."""

import argparse
import subprocess
import sys
import unittest
from importlib import import_module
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
        sys.path.insert(0, str(ROOT / "app"))
    import support

    if sys.flags.isolated and not support.PORTABLE:
        raise RuntimeError("Expected a portable runtime")
    if not sys.flags.isolated and support.ROOT != ROOT / "app":
        raise RuntimeError("Expected the application in this checkout")
    for name, relative_path in support.app_sources().items():
        module = import_module(name)
        if Path(module.__file__).resolve() != support.ROOT / relative_path:
            raise RuntimeError(f"Mixed application directories: {name}")

    from iphonedesk.device import wifi_address

    flags = ["-I"] if support.PORTABLE else []
    python = [sys.executable, *flags, "-B", "-X", "utf8"]
    subprocess.run([*python, str(support.ROOT / "selfcheck.py")], check=True, timeout=180)
    if support.PORTABLE:
        sys.path.append(str(ROOT))
    tests = unittest.defaultTestLoader.discover(str(ROOT / "tests"), top_level_dir=str(ROOT))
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
