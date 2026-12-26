"""Build the public Windows bootstrapper. The private signing key is never a build input."""

import argparse
import concurrent.futures
import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from packaging.tags import compatible_tags, cpython_tags
from packaging.utils import parse_wheel_filename

if not __package__:
    checkout = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(checkout / "app"), str(checkout)]

from support import APP_NAME, LAUNCHER, VERSION, dependencies
from tools.build_portable import APP_FILES, BUILD_DIR, ROOT, app_source, build_path, launcher

PYTHON = "3.13.17"
PY_FILE = f"python-{PYTHON}-embed-amd64.zip"
PY_URL = f"https://www.python.org/ftp/python/{PYTHON}/{PY_FILE}"
PY_SHA256 = "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38"
PTH = (
    "python313.zip",
    ".",
    "Lib/site-packages",
    "Lib/site-packages/win32",
    "Lib/site-packages/win32/lib",
    "Lib/site-packages/pythonwin",
    "Lib/site-packages/pywin32_system32",
    "../app",
)
ROOT_FILES = (LAUNCHER, "deskctl.exe", "Check.cmd")


# Match the embedded interpreter, independent of the machine running the build.
WINDOWS_TAGS = (
    *cpython_tags((3, 13), abis=["cp313"], platforms=["win_amd64"]),
    *compatible_tags((3, 13), interpreter="cp313", platforms=["win_amd64"]),
)


def select_wheel(candidates, hashes):
    """Use the best compatible locked wheel, regardless of the order returned by PyPI."""
    matches = {}
    for entry in candidates:
        filename = entry["filename"]
        if not filename.endswith(".whl") or entry["digests"]["sha256"] not in hashes:
            continue
        for tag in parse_wheel_filename(filename)[3]:
            matches.setdefault(tag, []).append(entry)
    for tag in WINDOWS_TAGS:
        if tag in matches:
            if len(matches[tag]) > 1:
                raise ValueError(f"Ambiguous locked wheels for {tag}")
            return matches[tag][0]
    raise ValueError("No compatible locked wheel for Windows x64")


def wheel(item):
    name, (version, hashes) = item
    url = f"https://pypi.org/pypi/{name}/{version}/json"
    with urllib.request.urlopen(url, timeout=40) as response:
        candidates = json.load(response)["urls"]
    entry = select_wheel(candidates, hashes)
    return {
        "name": entry["filename"],
        "url": entry["url"],
        "size": entry["size"],
        "sha256": entry["digests"]["sha256"],
    }


def metadata(cache):
    cache.mkdir(parents=True, exist_ok=True)
    python = cache / PY_FILE
    if not python.exists():
        with urllib.request.urlopen(PY_URL, timeout=90) as response:
            data = response.read(15 * 1024 * 1024)
        if hashlib.sha256(data).hexdigest() != PY_SHA256:
            raise ValueError("Embedded runtime checksum mismatch")
        with python.open("xb") as dst:
            dst.write(data)
    if hashlib.sha256(python.read_bytes()).hexdigest() != PY_SHA256:
        raise ValueError("Unexpected interpreter")
    cachepath = cache / "wheel-manifest.json"
    if not cachepath.exists():
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            records = list(pool.map(wheel, sorted(dependencies().items())))
        cachepath.write_text(json.dumps(records, indent=1) + "\n", encoding="utf8")
    from tools.bootstrap import locked

    entries = locked(json.loads(cachepath.read_bytes()), dependencies())
    return python, json.dumps(sorted(entries, key=lambda e: e["name"]), separators=(",", ":")).encode("ascii")


def payload(out, cache):
    python, entries = metadata(cache)
    target = out / "bundle.zip"
    with tempfile.TemporaryDirectory(prefix="iPhoneDesk-build-") as temp:
        stage = Path(temp)
        launcher(stage, stage)
        with ZipFile(target, "x", ZIP_DEFLATED, compresslevel=6) as bundle, ZipFile(python) as base:
            for name in sorted(base.namelist()):
                if name in {"python313._pth", "python.cat"}:
                    continue
                if Path(name).name != name:
                    raise ValueError("Unexpected runtime layout")
                bundle.writestr("runtime/" + name, base.read(name))
            bundle.writestr("runtime/python313._pth", "\n".join(PTH) + "\n")
            for name in APP_FILES:
                bundle.write(app_source(name), "app/" + name)
            bundle.write(ROOT / "tools/bootstrap.py", "app/bootstrap.py")
            bundle.write(ROOT / "tools/runtime_files.py", "app/runtime_files.py")
            bundle.writestr("app/wheels.json", entries)
            for name in ROOT_FILES:
                bundle.write(stage / name, name)
            bundle.write(ROOT / "LICENSE", "LICENSE")
            for name in ("COMMANDS.md", "COMMANDS.ko.md", "REVIEW.md", "REVIEW.ko.md"):
                bundle.write(ROOT / "docs" / name, name)
            bundle.writestr(
                "NOTICES.txt",
                APP_NAME + " " + VERSION + " | GPL-3.0-or-later | Copyright 2026 Changhun Han\n"
                "Source: https://github.com/HanChangHun/iphonedesk/tree/v" + VERSION + "\n"
                "Includes CPython " + PYTHON + " for Windows from " + PY_URL + ".\n"
                "Python files are unchanged except the app import path and omitted catalog. See runtime/LICENSE.txt.\n"
                "Setup retrieves locked dependencies directly from PyPI. See DEPENDENCIES.txt and "
                "runtime/Lib/site-packages for the respective projects' licenses.\n",
            )
    return target


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    cli.add_argument("--out", type=Path, default=BUILD_DIR / VERSION / "installer", help="New output folder")
    cli.add_argument("--cache", type=Path, default=BUILD_DIR / "cache", help="Runtime and wheel manifest")
    args = cli.parse_args()
    if sys.platform != "win32" or sys.version_info[:2] != (3, 13) or struct.calcsize("P") != 8:
        raise RuntimeError("Use Windows x64 Python 3.13")
    out = build_path(args.out, fresh=True)
    cache = build_path(args.cache)
    out.mkdir(parents=True)
    package = payload(out, cache)
    with ZipFile(package) as z:
        if z.testzip() or len(set(z.namelist())) != len(z.namelist()):
            raise ValueError("Invalid package")
    digest = hashlib.sha256(package.read_bytes()).hexdigest()
    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    code = (ROOT / "tools/windows/Setup.cs").read_text("utf-8")
    source = out / "Setup.cs"
    source.write_text(
        code.replace("VERSION_STRING", VERSION)
        .replace("VERSION_NUMBER", VERSION.split("-")[0] + ".0")
        .replace("ARCHIVE_SHA256", digest),
        encoding="utf-8-sig",
    )
    setup = out / f"iPhoneDesk-{VERSION}-Setup-x64.exe"
    subprocess.run(
        [
            str(csc),
            "/nologo",
            "/target:winexe",
            "/platform:x64",
            "/optimize+",
            "/debug-",
            "/r:System.IO.Compression.dll",
            "/win32icon:" + str(app_source("iPhoneDesk.ico")),
            "/resource:" + str(package) + ",bundle.zip",
            "/resource:" + str(app_source("iPhoneDesk.ico")) + ",iPhoneDesk.ico",
            "/out:" + str(setup),
            str(source),
        ],
        timeout=90,
        check=True,
    )
    subprocess.run([str(setup), "--self-test"], cwd=out, check=True, timeout=30)
    print("Installer embedded payload verified", setup.name, setup.stat().st_size)


if __name__ == "__main__":
    main()
