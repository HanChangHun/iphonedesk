"""Run the offline review checks against a source checkout or its extracted Windows build."""

import argparse
import os
import subprocess
import sys
import unittest
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def application():
    # The isolated runtime must load application code exclusively from the bundle.
    if not sys.flags.isolated:
        sys.path.insert(0, str(ROOT / "app"))
    import support

    if sys.flags.isolated and not support.PORTABLE:
        raise RuntimeError("Expected a portable runtime")
    if not sys.flags.isolated and support.ROOT != ROOT / "app":
        raise RuntimeError("Expected the application in this checkout")
    return support


def check_imports(support):
    for name, relative_path in support.app_sources().items():
        module = import_module(name)
        if Path(module.__file__).resolve() != support.ROOT / relative_path:
            raise RuntimeError(f"Mixed application directories: {name}")
        if getattr(module, "STATE", support.STATE) != support.STATE:
            raise RuntimeError(f"Application module loaded before profile isolation: {name}")


def run_checks(support, *, soak):
    check_imports(support)
    flags = ["-I"] if support.PORTABLE else []
    python = [sys.executable, *flags, "-B", "-X", "utf8"]
    subprocess.run([*python, str(support.ROOT / "selfcheck.py")], check=True, timeout=180)
    if support.PORTABLE:
        # Only the test suites and build tools may come from the checkout.
        sys.path.append(str(ROOT))
    tests = unittest.defaultTestLoader.discover(str(ROOT / "tests"), top_level_dir=str(ROOT))
    results = unittest.TextTestRunner().run(tests)
    if not results.wasSuccessful() or not results.testsRun:
        return 1
    if soak:
        subprocess.run([*python, str(ROOT / "tools" / "soak.py")], check=True, timeout=180)
    return 0


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--soak", action="store_true", help="Also decode one minute of synthetic video")
    args = cli.parse_args()
    support = application()
    # Registration files and the update cache bind to STATE at import time.
    # Portable subprocesses compute their own profile from LOCALAPPDATA.
    with (
        TemporaryDirectory(prefix="iphonedesk-tests-") as temp,
        patch.dict(os.environ, LOCALAPPDATA=temp),
        patch.object(support, "STATE", Path(temp)),
    ):
        return run_checks(support, soak=args.soak)


if __name__ == "__main__":
    raise SystemExit(main())
