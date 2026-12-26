"""Assemble a portable Windows x64 ZIP using the existing CPython and verified wheel files.

Run on Windows with Python 3.13. Nothing is installed on the host. The output
directory must be new. This tool never copies a checkout, site-packages or user profiles.
"""

import argparse
import hashlib
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

if not __package__:
    checkout = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(checkout / "app"), str(checkout)]

from support import APP_NAME, LAUNCHER, VERSION, app_sources, dependencies, package_name
from tools.runtime_files import SKIP_DIRS, packages

# During a portable verification run support.ROOT points to the installed app.
# Always read build inputs from this checkout.
ROOT = Path(__file__).resolve().parents[1]
BUILD_DIR = ROOT / ".build"
APP_FILES = (*app_sources().values(), "iPhoneDesk.ico", "requirements.lock")
# Used by upstream crash-report tools only. Do not redistribute this server in the offline ZIP.
PORTABLE_EXCLUSIONS = {"symbolicator-server"}
RUNTIME_FILES = {
    "python.exe",
    "pythonw.exe",
    "python3.dll",
    "python313.dll",
    "vcruntime140.dll",
    "vcruntime140_1.dll",
    "LICENSE.txt",
}


def build_path(path, *, fresh=False):
    """Keep build artifacts in .build subfolders or outside the checkout."""
    resolved = path.resolve()
    if resolved.is_relative_to(ROOT) and BUILD_DIR not in resolved.parents:
        raise ValueError("Use a subfolder of .build or a path outside the checkout")
    if fresh and resolved.exists():
        raise ValueError(f"Output already exists. Choose a new folder with --out: {resolved}")
    return resolved


def app_source(name):
    # Existing launchers and the upgrade reuse check expect the full pins next to the app.
    return ROOT / "requirements.txt" if name == "requirements.lock" else ROOT / "app" / name


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def verified_wheels(folder):
    allowed = dependencies(app_source("requirements.lock"))
    seen = set()
    for wheel in sorted(folder.glob("*.whl")):
        name, version = wheel.name.split("-")[:2]
        name = package_name(name)
        if name in seen or name not in allowed:
            raise ValueError(f"Unexpected or duplicate wheel for {name}")
        pin, hashes = allowed[name]
        if version != pin or digest(wheel) not in hashes:
            raise ValueError(f"Wrong version or hash for {name}")
        seen.add(name)
        if name not in PORTABLE_EXCLUSIONS:
            yield wheel
    if seen != allowed.keys():
        raise ValueError("Incomplete wheel set")


def portable_pins():
    lines = app_source("requirements.lock").read_bytes().splitlines(keepends=True)
    return b"".join(
        line
        for line in lines
        if package_name(line.partition(b"==")[0].decode("ascii")) not in PORTABLE_EXCLUSIONS
    )


def interpreter(runtime):
    base = Path(sys.base_prefix)
    (runtime / "DLLs").mkdir(parents=True)
    for name in sorted(RUNTIME_FILES):
        shutil.copyfile(base / name, runtime / name)
    for p in (base / "DLLs").iterdir():
        if p.suffix.lower() in {".dll", ".pyd"} and not p.name.startswith(("_tkinter", "tcl", "tk")):
            shutil.copyfile(p, runtime / "DLLs" / p.name)
    # Standard library only. Never walk an installed site-packages tree.
    lib = base / "Lib"
    skip = SKIP_DIRS | {
        "site-packages",
        "idlelib",
        "tkinter",
        "turtledemo",
        "ensurepip",
        "venv",
        "__phello__",
    }
    with ZipFile(runtime / "python313.zip", "x", compression=ZIP_STORED) as archive:
        for folder, dirs, files in os.walk(lib):
            dirs[:] = sorted(d for d in dirs if d.lower() not in skip and not (Path(folder) / d).is_symlink())
            for name in sorted(files):
                if not name.endswith(".py") or name in {"sitecustomize.py", "usercustomize.py"}:
                    continue
                p = Path(folder) / name
                if not p.is_symlink():
                    archive.write(p, p.relative_to(lib).as_posix())
    paths = [
        "python313.zip",
        "DLLs",
        ".",
        "Lib\\site-packages",
        "Lib\\site-packages\\win32",
        "Lib\\site-packages\\win32\\lib",
        "Lib\\site-packages\\pythonwin",
        "Lib\\site-packages\\pywin32_system32",
        "..\\app",
    ]
    (runtime / "python313._pth").write_text("\n".join(paths) + "\n", encoding="ascii")


def launcher(output, folder):
    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    code = (ROOT / "tools/windows/Launcher.cs").read_text(encoding="utf-8")
    code = code.replace("VERSION_STRING", VERSION).replace("VERSION_NUMBER", VERSION.split("-")[0] + ".0")
    source = output / "Launcher.cs"
    source.write_text(code, encoding="utf-8-sig")
    subprocess.run(
        [
            str(csc),
            "/nologo",
            "/target:winexe",
            "/platform:x64",
            "/optimize+",
            "/debug-",
            "/win32icon:" + str(app_source("iPhoneDesk.ico")),
            "/out:" + str(folder / LAUNCHER),
            str(source),
            str(ROOT / "tools/windows/Paths.cs"),
        ],
        check=True,
        timeout=60,
    )
    subprocess.run(
        [
            str(csc),
            "/nologo",
            "/target:exe",
            "/platform:x64",
            "/optimize+",
            "/debug-",
            "/win32icon:" + str(app_source("iPhoneDesk.ico")),
            "/out:" + str(folder / "deskctl.exe"),
            str(ROOT / "tools/windows/Console.cs"),
            str(ROOT / "tools/windows/Paths.cs"),
        ],
        check=True,
        timeout=60,
    )
    command = r"""@echo off
setlocal
cd /d "%~dp0" || exit /b 1
echo iPhoneDesk - Offline check
echo Verifying files, Windows runtime, HEVC decoder and Qt. No iPhone needed.
"runtime\python.exe" -I -B -X utf8 "app\selfcheck.py"
set "status=%ERRORLEVEL%"
if "%status%"=="0" (echo PASS) else (echo FAILED - Extract the complete original ZIP into a fresh folder.)
pause
exit /b %status%
"""
    (folder / "Check.cmd").write_text(command, encoding="ascii", newline="\r\n")


def build(output, wheel_dir):
    if sys.platform != "win32" or sys.version_info[:2] != (3, 13) or struct.calcsize("P") != 8:
        raise RuntimeError("Build with 64-bit CPython 3.13 on Windows")
    output = build_path(output, fresh=True)
    wheels = list(verified_wheels(build_path(wheel_dir)))
    output.mkdir(parents=True, exist_ok=False)
    folder = output / APP_NAME
    app = folder / "app"
    runtime = folder / "runtime"
    app.mkdir(parents=True)
    for name in APP_FILES:
        target = app / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if name == "requirements.lock":
            target.write_bytes(portable_pins())
        else:
            shutil.copyfile(app_source(name), target)
    shutil.copyfile(ROOT / "LICENSE", folder / "LICENSE")
    launcher(output, folder)
    interpreter(runtime)
    site = runtime / "Lib/site-packages"
    licenses = packages(wheels, site)
    # Isolated CPython ignores pywin32's .pth startup hook. Windows resolves
    # these dependencies of win32security from the executable directory.
    for dll in ("pythoncom313.dll", "pywintypes313.dll"):
        shutil.copyfile(site / "pywin32_system32" / dll, runtime / dll)
    notice = (
        f"{APP_NAME} {VERSION} | GPL-3.0-or-later | Portable edition for Windows x64\n"
        "Check for updates in the app menu. The installed edition offers automatic checks and in-app installation.\n"
        f"CPython {sys.version.split()[0]} | runtime/LICENSE.txt\n"
        "Third-party package metadata and license files are under runtime/Lib/site-packages.\n"
        "The list below identifies upstream distributions. Some unused tools and examples are omitted.\n\n"
    )
    (folder / "THIRD-PARTY.txt").write_text(notice + "\n".join(licenses) + "\n", encoding="utf-8")
    for doc in ("REVIEW.ko.md", "REVIEW.md", "COMMANDS.md", "COMMANDS.ko.md"):
        shutil.copyfile(ROOT / "docs" / doc, folder / doc)
    files = sorted(f for f in folder.rglob("*") if f.is_file())
    sums = folder / "SHA256SUMS.txt"
    sums.write_text(
        "".join(f"{digest(f)}  {f.relative_to(folder).as_posix()}\n" for f in files), encoding="utf-8"
    )
    subprocess.run(
        [str(runtime / "python.exe"), "-I", "-B", "-X", "utf8", str(ROOT / "tools" / "verify.py")],
        cwd=output,
        check=True,
        timeout=150,
    )
    subprocess.run([str(folder / LAUNCHER), "--self-test"], cwd=output, check=True, timeout=150)
    files.append(sums)
    archive, checksum = write_archive(output, files)
    print(archive.name, archive.stat().st_size, "bytes", len(files), "files", checksum)


def write_archive(output, files):
    archive = output / f"iPhoneDesk-{VERSION}-Portable-x64.zip"
    with ZipFile(archive, "x", compression=ZIP_DEFLATED, compresslevel=6) as bundle:
        for f in files:
            bundle.write(f, f.relative_to(output).as_posix())
    with ZipFile(archive) as bundle:
        if bundle.testzip() or len(bundle.namelist()) != len(files):
            raise ValueError("Archive verification failed")
    checksum = digest(archive)
    (output / (archive.name + ".sha256")).write_text(f"{checksum}  {archive.name}\n", encoding="ascii")
    return archive, checksum


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    cli.add_argument("--wheels", type=Path, default=BUILD_DIR / "wheels", help="Folder of locked wheels")
    cli.add_argument("--out", type=Path, default=BUILD_DIR / VERSION / "portable", help="New output folder")
    args = cli.parse_args()
    build(args.out, args.wheels)


if __name__ == "__main__":
    main()
