"""First-run setup in a fresh version directory, using only verified Windows wheels."""

import concurrent.futures
import hashlib
import importlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.parse
import urllib.request
from contextlib import suppress
from pathlib import Path

from support import LAUNCHER, LEGACY_LAUNCHER, ROOT, VERSION, dependencies, package_name

if __package__:
    from .runtime_files import packages
else:
    # Setup runs bootstrap.py and runtime_files.py side by side in app/.
    from runtime_files import packages

SLOT = ROOT.parent
HOME = SLOT.parent.parent
RUNTIME = SLOT / "runtime"
SLOT_NAME = re.compile(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}(?:-rc\.[0-9]{1,6})?-[a-f0-9]{12}")
MAX_WHEEL = 128 * 1024 * 1024
# Pin the extracted dependency inventory independently of the writable old installation.
# A new lock can still install normally until its reuse digest is reviewed.
REUSE_HASH = "ef1663dbc1c063ca5970472c5c436c3d2c9f460ccf15e5a1042f13ab889458cb"


def progress(value):
    print(value, flush=True)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def locked(files, allowed):
    seen = set()
    for file in files:
        name = file["name"]
        parts = name.split("-")
        key = package_name(parts[0])
        url = urllib.parse.urlsplit(file["url"])
        if (
            key in seen
            or key not in allowed
            or len(parts) < 5
            or parts[1] != allowed[key][0]
            or not re.fullmatch(r"[A-Za-z0-9._+-]+\.whl", name)
            or os.path.isreserved(name)
            or file["sha256"] not in allowed[key][1]
            or url.netloc != "files.pythonhosted.org"
            or url.scheme != "https"
            or url.query
            or url.fragment
            or not url.path.startswith("/packages/")
            or urllib.parse.unquote(url.path.rsplit("/", 1)[-1]) != name
            or type(file["size"]) is not int
            or not 0 < file["size"] <= MAX_WHEEL
        ):
            raise ValueError("Unexpected package source")
        seen.add(key)
    if seen != allowed.keys():
        raise ValueError("Incomplete package set")
    return files


class Direct(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("Package redirect refused")


def fetch(file, cache):
    output = cache / file["name"]
    for attempt in range(3):
        try:
            with urllib.request.build_opener(Direct()).open(file["url"], timeout=45) as source:
                if source.status != 200:
                    raise ValueError("Unexpected response")
                data = source.read(file["size"] + 1)
            if len(data) != file["size"] or hashlib.sha256(data).hexdigest() != file["sha256"]:
                raise ValueError("Package checksum mismatch")
            with output.open("xb") as dst:
                dst.write(data)
            return output
        except OSError:
            if attempt == 2 or output.exists():
                raise
    raise OSError("Download failed")


def previous(home, pointer="current.txt"):
    state = home / pointer
    if not state.is_file():
        return None
    if state.stat().st_size > 96 or state.resolve() != state:
        raise ValueError("Unexpected installation pointer")
    name = state.read_text("ascii").strip()
    if not SLOT_NAME.fullmatch(name):
        raise ValueError("Invalid installation pointer")
    slot = home / "versions" / name
    if slot.resolve() != slot or not slot.is_dir():
        raise ValueError("Invalid installation folder")
    return slot


def package_inventory(old):
    manifest = old / "SHA256SUMS.txt"
    if manifest.resolve() != manifest or manifest.stat().st_size > 4 * 1024 * 1024:
        raise ValueError("Unexpected inventory")
    entries = []
    for entry in manifest.read_text("utf8").splitlines():
        value, rel = entry.split("  ", 1)
        if not (
            rel.startswith("runtime/Lib/site-packages/")
            or rel in {"runtime/pythoncom313.dll", "runtime/pywintypes313.dll", "DEPENDENCIES.txt"}
        ):
            continue
        if ".." in Path(rel).parts or ":" in rel or "\\" in rel or not re.fullmatch("[a-f0-9]{64}", value):
            raise ValueError("Unexpected dependency path")
        entries.append(entry)
    return hashlib.sha256("\n".join(sorted(entries)).encode("utf8")).hexdigest(), entries


def reuse(old, slot):
    """Return the verified hashes of dependencies placed in the new slot."""
    # These are immutable application files. Never hard-link user data, current
    # pointers, Python configuration or files outside this publisher's directory.
    if not old or old == slot:
        return {}
    try:
        for name in ("requirements.lock", "runtime_files.py"):
            if (old / "app" / name).read_bytes() != (slot / "app" / name).read_bytes():
                return {}
        signature, entries = package_inventory(old)
        if not entries or signature != REUSE_HASH:
            return {}
        verified = {}
        for entry in entries:
            value, rel = entry.split("  ", 1)
            src = old / rel
            if src.resolve() != src or not src.is_file() or digest(src) != value:
                return {}
            verified[rel] = value
    except (OSError, ValueError):
        return {}
    for rel in verified:
        src, dst = old / rel, slot / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(src, dst)
        except OSError:
            if dst.exists():
                raise
            shutil.copyfile(src, dst)
    return verified


def provision(folder=None):
    entries = locked(json.loads((ROOT / "wheels.json").read_bytes()), dependencies())
    progress(12)
    with tempfile.TemporaryDirectory(prefix="iPhoneDesk-") as temp:
        if folder is None:
            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
                queue = [pool.submit(fetch, f, Path(temp)) for f in entries]
                for i, item in enumerate(concurrent.futures.as_completed(queue), start=1):
                    item.result()
                    progress(12 + int(56 * i / len(entries)))
            folder = Path(temp)
        paths = []
        for entry in entries:
            path = folder / entry["name"]
            if path.stat().st_size != entry["size"] or digest(path) != entry["sha256"]:
                raise ValueError("Wheel verification failed")
            paths.append(path)
        progress(69)
        site = RUNTIME / "Lib" / "site-packages"
        terms = packages(paths, site)
    for name in ("pythoncom313.dll", "pywintypes313.dll"):
        shutil.copyfile(site / "pywin32_system32" / name, RUNTIME / name)
    (SLOT / "DEPENDENCIES.txt").write_text("\n".join(terms) + "\n", encoding="utf8")


def inventory(folder, verified=None):
    # Keep the expected hashes from reuse. The final self-check reads every
    # destination file independently, including copies made instead of links.
    remaining = dict(verified or {})
    sums = folder / "SHA256SUMS.txt"
    lines = []
    for path in sorted(folder.rglob("*")):
        if path.is_file() and path != sums:
            rel = path.relative_to(folder).as_posix()
            value = remaining.pop(rel, None) or digest(path)
            lines.append(f"{value}  {rel}\n")
    if remaining:
        raise ValueError("Missing reused dependency")
    return "".join(lines)


def replace(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(content)
        out.flush()
        os.fsync(out.fileno())
    try:
        os.replace(out.name, path)
    except OSError:
        with suppress(OSError):
            os.unlink(out.name)
        raise


def retire(home, slot):
    """Only retire an unchanged app-generated build, keeping the active and fallback copies."""
    if (
        not slot
        or slot.parent != home / "versions"
        or not SLOT_NAME.fullmatch(slot.name)
        or slot.resolve() != slot
        or slot in (previous(home), previous(home, "previous.txt"))
    ):
        return False
    # Never recursively delete unrecognized extras, links or user documents.
    from selfcheck import check_manifest

    if not (slot / "app" / "bootstrap.py").is_file() or not any(
        (slot / name).is_file() for name in (LAUNCHER, LEGACY_LAUNCHER)
    ):
        return False
    contents = list(slot.rglob("*"))
    if any(p.is_symlink() or p.is_junction() for p in contents):
        return False
    for program in (slot / "runtime").glob("python*.exe"):
        # A running program cannot be opened for writing. Keep its whole folder until a later update.
        program.open("r+b").close()
    check_manifest(slot)
    for path in sorted(contents, key=lambda p: len(p.parts), reverse=True):
        if path.is_file():
            path.unlink()
        elif path.is_dir():
            path.rmdir()
    slot.rmdir()
    return True


def activate(home, slot, prepare=None):
    old = previous(home)
    stale = None
    with suppress(OSError, ValueError):
        stale = previous(home, "previous.txt")
    if slot.parent != home / "versions" or not SLOT_NAME.fullmatch(slot.name) or slot.resolve() != slot:
        raise ValueError("Unexpected install slot")
    for name in (LAUNCHER, "deskctl.exe"):
        src = slot / name
        dst = home / name
        if not src.is_file() or src.resolve() != src or dst.resolve() != dst:
            raise ValueError("Unexpected launcher")
        if not dst.exists() or digest(src) != digest(dst):
            # An MCP client can keep the console running over several updates.
            # Both launchers only read the version pointer on their next
            # invocation, so an older one can stay until it is free.
            try:
                replace(dst, src.read_bytes())
            except PermissionError:
                if not old or not dst.is_file():
                    raise
    if prepare:
        prepare()
    if old is not None and old != slot:
        replace(home / "previous.txt", old.name.encode("ascii"))
    replace(home / "current.txt", slot.name.encode("ascii"))
    if stale and stale != old and stale != slot:
        with suppress(OSError, ValueError):
            retire(home, stale)


def main():
    if SLOT.parent.name != "versions" or not SLOT_NAME.fullmatch(SLOT.name) or SLOT.resolve() != SLOT:
        raise ValueError("Expected a new installation folder")
    old = previous(HOME)
    progress(10)
    verified = reuse(old, SLOT)
    if not verified:
        provision()
    progress(80)
    (SLOT / "SHA256SUMS.txt").write_text(inventory(SLOT, verified), encoding="utf8", newline="\n")
    progress(90)
    subprocess.run(
        [str(RUNTIME / "python.exe"), "-I", "-B", "-X", "utf8", str(ROOT / "selfcheck.py")],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=180,
        check=True,
    )
    progress(98)
    importlib.invalidate_caches()
    from win32com.shell import shell, shellcon

    from iphonedesk.ui import taskbar
    from iphonedesk.updates import order

    if old is not None and order(old.name.rsplit("-", 1)[0]) > order(VERSION):
        raise ValueError("A newer version is installed")
    programs = Path(shell.SHGetFolderPath(0, shellcon.CSIDL_PROGRAMS, None, 0))
    if not programs.is_dir():
        raise OSError("Start menu unavailable")
    activate(HOME, SLOT, lambda: taskbar.start_menu_shortcut(programs, HOME))
    taskbar.retire_legacy_shortcut(programs, HOME)
    for unused in (HOME / "versions").iterdir():
        # Also retry versions that were still in use during an earlier update.
        with suppress(OSError, ValueError):
            retire(HOME, unused)
    progress(100)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:  # noqa: BLE001 - omit local paths and network responses
        print("error", type(error).__name__, flush=True)
        raise SystemExit(1) from None
