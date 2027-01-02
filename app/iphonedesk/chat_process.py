"""Private JSON lines over stdio to an installed Windows CLI."""

import asyncio
import json
import os
import platform
import queue
import subprocess
import threading
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory

import psutil
import pywintypes
import win32api
import win32con
import win32job
from PySide6.QtCore import QObject, Qt, Signal, Slot

from iphonedesk.chat_options import PROVIDERS

MAX_LINE = 8 * 1024 * 1024  # Includes a base64 phone screenshot in a tool response.


def _npm_binaries(folder):
    """Run the native package behind the npm launcher, never cmd.exe or a shell script."""
    scope = folder / "node_modules" / "@openai"
    package = scope / "codex"
    targets = [("x64", "x86_64"), ("arm64", "aarch64")]
    if platform.machine().lower() == "arm64":
        targets.reverse()
    for arch, target in targets:
        name = f"codex-win32-{arch}"
        for root in (package / "node_modules" / "@openai" / name, scope / name, package):
            vendor = root / "vendor" / f"{target}-pc-windows-msvc"
            yield vendor / "bin" / "codex.exe"
            yield vendor / "codex" / "codex.exe"


def executable(name):
    # Windows executable lookup can search the working directory before PATH.
    folders = [Path(item.strip('"')) for item in os.get_exec_path()]
    folders.append(Path.home() / ".local" / "bin")
    if npm := os.environ.get("APPDATA"):
        folders.append(Path(npm) / "npm")
    cwd = Path.cwd().resolve()
    for folder in folders:
        if not folder.is_absolute() or folder.drive.startswith("\\\\") or folder.resolve() == cwd:
            continue
        binary = folder / (name + ".exe")
        if binary.is_file():
            return binary
        if name == "codex" and (folder / "codex.cmd").is_file():
            for binary in _npm_binaries(folder):
                if binary.is_file():
                    return binary
    return None


def installed_providers():
    """Inspect local launchers only. Authentication and model checks are separate."""
    found = []
    for name in PROVIDERS:
        with suppress(OSError, RuntimeError):
            if executable(name):
                found.append(name)
    return tuple(found)


def _command():
    if not (exe := executable("codex")):
        return None
    # Per-process overrides only. Thread isolation additionally excludes configured MCP servers.
    command = [str(exe), "app-server", "--listen", "stdio://"]
    command.extend(["-c", "notify=[]", "-c", 'web_search="disabled"'])
    for feature in ("plugins", "apps", "hooks", "shell_tool"):
        command.extend(["--disable", feature])
    return command


def _own_process(pid):
    """Assign the suspended process before it can spawn children outside the job."""
    job = win32job.CreateJobObject(None, "")
    level = win32job.JobObjectExtendedLimitInformation
    limits = win32job.QueryInformationJobObject(job, level)
    limits["BasicLimitInformation"]["LimitFlags"] = win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(job, level, limits)
    handle = win32api.OpenProcess(win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, pid)
    try:
        win32job.AssignProcessToJobObject(job, handle)
    finally:
        handle.Close()
    return job


class _Server:
    """Keep both blocking pipes off Qt. Closing the job also releases a blocked write."""

    def __init__(self):
        self.outbox = queue.Queue(maxsize=16)
        self.lock = threading.Lock()
        self.job = None
        self.closed = False

    def stop(self):
        with self.lock:
            if self.closed:
                return
            self.closed = True
            job, self.job = self.job, None
        if job is not None:
            job.Close()
        with suppress(queue.Full):
            self.outbox.put_nowait(None)

    def _write(self, pipe):
        try:
            while not self.closed and (line := self.outbox.get()) is not None:
                pipe.write(line)
                pipe.flush()
            if not self.closed:
                pipe.close()  # A one-time command starts working when its input ends.
        except (OSError, ValueError):
            self.stop()

    def _exchange(self, process, deliver):
        job = _own_process(process.pid)
        with self.lock:
            if self.closed:
                job.Close()
                return
            self.job = job
        psutil.Process(process.pid).resume()
        threading.Thread(target=self._write, args=(process.stdin,), name="Chat input", daemon=True).start()
        deliver(None)
        while not self.closed and (line := process.stdout.readline(MAX_LINE + 1)):
            if len(line) > MAX_LINE or not line.endswith(b"\n"):
                break
            value = json.loads(line.decode("utf-8"))
            if not isinstance(value, dict):
                break
            deliver(value)

    def run(self, deliver, command_factory):
        reason = "failed"
        try:
            command = command_factory()
            if command is None:
                reason = "missing"
                return
            if self.closed:
                return
            with (
                TemporaryDirectory(prefix="iphonedesk-chat-", ignore_cleanup_errors=True) as cwd,
                subprocess.Popen(
                    command,
                    executable=command[0],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    cwd=cwd,
                    creationflags=subprocess.CREATE_NO_WINDOW | win32con.CREATE_SUSPENDED,
                ) as process,
            ):
                try:
                    self._exchange(process, deliver)
                finally:
                    self.stop()
                    process.kill()  # Also covers failure to assign the suspended process.
        except (OSError, ValueError, RuntimeError, psutil.Error, pywintypes.error):
            pass  # Never forward local paths, command output or diagnostics into a chat.
        finally:
            with suppress(RuntimeError):  # The window may have already been destroyed.
                deliver(reason)


def run_once(command, data, *, timeout, started, last=()):
    """Give a one-time command its input on this thread. Return its JSON lines and whether it took too long.

    started receives a function that ends the command early. A line whose type is in last is the
    final one, so don't wait for the command to clean up after it.
    """
    server, lines, late = _Server(), [], threading.Event()

    def expire():
        late.set()
        server.stop()

    def deliver(line):
        if isinstance(line, dict):
            lines.append(line)
            if line.get("type") in last:
                timer.cancel()
                server.stop()

    server.outbox.put(data if isinstance(data, bytes) else data.encode("utf-8", "replace"))
    server.outbox.put(None)
    timer = threading.Timer(timeout, expire)
    timer.daemon = True
    timer.start()
    try:
        started(server.stop)
        server.run(deliver, lambda: command)
    finally:
        timer.cancel()
    return lines, late.is_set()


class AsyncProcess:
    """A private CLI job for the phone worker's event loop. No Qt or shared transcript."""

    def __init__(self, command):
        self._server = _Server()
        self._messages = asyncio.Queue(maxsize=64)
        loop = asyncio.get_running_loop()

        def receive(message):
            if self._messages.full():
                self.close()
            else:
                self._messages.put_nowait(message)

        def deliver(message):
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(receive, message)

        threading.Thread(
            target=self._server.run, args=(deliver, lambda: command), name="Screen reader", daemon=True
        ).start()

    async def receive(self):
        message = await self._messages.get()
        if isinstance(message, str) or self._server.closed:
            raise RuntimeError("Reader stopped")
        return message

    def send(self, message):
        if self._server.closed:
            raise RuntimeError("Reader stopped")
        self._server.outbox.put_nowait(json.dumps(message, separators=(",", ":")).encode() + b"\n")

    def close(self):
        self._server.stop()


class ChatProcess(QObject):
    """Single-use transport. Only the owner thread emits public signals."""

    started = Signal()
    message = Signal(dict)
    stopped = Signal(str)
    _incoming = Signal(object)

    def __init__(self, parent=None, *, command_factory=None):
        super().__init__(parent)
        self._command_factory = command_factory
        self._server = _Server()
        self._used = self._ready = self._closed = False
        self._incoming.connect(self._deliver, Qt.ConnectionType.QueuedConnection)
        self.destroyed.connect(self._server.stop)

    def start(self):
        if self._used or self._closed:
            return
        self._used = True
        threading.Thread(
            target=self._server.run,
            args=(self._incoming.emit, self._command_factory or _command),
            name="Chat CLI",
            daemon=True,
        ).start()

    @Slot(object)
    def _deliver(self, value):
        if isinstance(value, str):
            self._ready = False
            self.stopped.emit("closed" if self._closed else value)
        elif not self._closed:
            if value is None:
                self._ready = True
                self.started.emit()
            else:
                self.message.emit(value)

    def send(self, message):
        if not self._ready or self._server.closed or not isinstance(message, dict):
            return False
        try:
            line = json.dumps(message, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            data = (line + "\n").encode("utf-8")
            if len(data) > MAX_LINE:
                return False
            self._server.outbox.put_nowait(data)
        except (TypeError, ValueError, RecursionError, queue.Full):
            return False
        return True

    def close(self):
        if not self._closed:
            self._closed = True
            self._server.stop()
