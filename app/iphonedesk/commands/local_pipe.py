"""One local Windows pipe for the current sign-in and installation. No network listener."""

import hashlib
import json
import os
import struct
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import psutil
import pywintypes
import win32api
import win32con
import win32file
import win32pipe
import win32security
import winerror
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from support import INSTALL, ROOT

FIRST_INSTANCE = 0x00080000
MAX_REQUEST = 16_384
MAX_REPLY = 6 * 1024 * 1024
CHUNK = 32_768
OFF = "Command access is off. In a control session, open Settings in iPhoneDesk and allow local commands."
DOMAIN = b"iPhone Desk local command v2\x00"


class PipeError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Peer:
    public: bytes
    mode: str
    pid: int

    def same_client(self, other):
        # Each CLI invocation starts a new process. A stdio adapter must keep its PID.
        return (
            self.mode == other.mode
            and self.public == other.public
            and (self.mode == "cli" or self.pid == other.pid)
        )

    def program(self):
        """Local display only. Inspect the pipe's OS-reported PID, never a client-supplied name."""
        try:
            path = psutil.Process(self.pid).exe()
        except (psutil.Error, OSError):
            return None
        if not path or not path.isprintable() or not Path(path).is_absolute():
            return None
        return path


def signed_bytes(nonce, pid, mode, body):
    if len(nonce) != 32 or type(pid) is not int or not 0 < pid <= 0xFFFFFFFF:
        raise ValueError("Invalid command challenge")
    data = json.dumps([pid, mode, body], sort_keys=True, allow_nan=False, separators=(",", ":"))
    return DOMAIN + nonce + data.encode("ascii")


class Client:
    """One ephemeral key per stdio adapter, or an explicit key for a trusted CLI shell."""

    def __init__(self, seed=None):
        self.mode = "mcp" if seed is None else "cli"
        self.private = (
            Ed25519PrivateKey.generate() if seed is None else Ed25519PrivateKey.from_private_bytes(seed)
        )

    def envelope(self, nonce, body):
        signature = self.private.sign(signed_bytes(nonce, os.getpid(), self.mode, body))
        return {
            "key": self.private.public_key().public_bytes_raw().hex(),
            "mode": self.mode,
            "signature": signature.hex(),
            "body": body,
        }


def authenticate(message, nonce, pid):
    if (
        set(message) != {"key", "mode", "signature", "body"}
        or message["mode"] not in ("mcp", "cli")
        or not isinstance(message["body"], dict)
        or not isinstance(message["key"], str)
        or len(message["key"]) != 64
        or not isinstance(message["signature"], str)
        or len(message["signature"]) != 128
    ):
        raise ValueError("Malformed command envelope")
    key = bytes.fromhex(message["key"])
    mode, body = message["mode"], message["body"]
    Ed25519PublicKey.from_public_bytes(key).verify(
        bytes.fromhex(message["signature"]), signed_bytes(nonce, pid, mode, body)
    )
    return Peer(key, mode, pid), body


def logon_sid(process=None):
    token = win32security.OpenProcessToken(
        win32api.GetCurrentProcess() if process is None else process, win32con.TOKEN_QUERY
    )
    try:
        groups = win32security.GetTokenInformation(token, win32security.TokenGroups)
        return next(sid for sid, flags in groups if (flags & 0xC0000000) == 0xC0000000)
    finally:
        token.Close()


def endpoint():
    sid = win32security.ConvertSidToStringSid(logon_sid())
    identity = (sid + "\n" + os.path.normcase(str(INSTALL or ROOT))).encode("utf-8")
    return r"\\.\pipe\iPhoneDesk-v2-" + hashlib.sha256(identity).hexdigest()[:32]


def create_pipe(name):
    acl = win32security.ACL()
    acl.AddAccessAllowedAce(
        win32security.ACL_REVISION, win32con.GENERIC_READ | win32con.GENERIC_WRITE, logon_sid()
    )
    attributes = pywintypes.SECURITY_ATTRIBUTES()
    attributes.bInheritHandle = False
    attributes.SECURITY_DESCRIPTOR.SetSecurityDescriptorDacl(True, acl, False)
    return win32pipe.CreateNamedPipe(
        name,
        win32pipe.PIPE_ACCESS_DUPLEX | FIRST_INSTANCE,
        win32pipe.PIPE_TYPE_BYTE | win32pipe.PIPE_NOWAIT | win32pipe.PIPE_REJECT_REMOTE_CLIENTS,
        1,
        2 * CHUNK,
        CHUNK,
        1000,
        attributes,
    )


def check_server(pipe):
    # Do not send text or coordinates to an unrelated process that squatted on the name.
    pid = win32pipe.GetNamedPipeServerProcessId(pipe)
    process = psutil.Process(pid)
    exe = Path(process.exe()).resolve()
    runtimes = {Path(sys.executable).resolve().parent, Path(sys.base_prefix).resolve()}
    scripts = {ROOT / "desk.py"}
    if INSTALL is not None:
        # A long-lived MCP process can outlive an app update. Trust only the
        # currently active runtime next to the installed launcher.
        current = (INSTALL / "current.txt").read_text("ascii").strip()
        if current and Path(current).name == current and ":" not in current and current not in (".", ".."):
            runtime = INSTALL / "versions" / current / "runtime"
            if runtime.resolve() == runtime:
                runtimes.add(runtime)
                scripts.add(runtime.parent / "app" / "desk.py")
    if exe.parent not in runtimes or exe.name.casefold() not in ("python.exe", "pythonw.exe"):
        raise PipeError("Unexpected local server. Check the running iPhoneDesk version.")
    handle = win32api.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    try:
        if logon_sid(handle) != logon_sid():
            raise PipeError("Unexpected Windows sign-in session.")
    finally:
        handle.Close()
    if pid != os.getpid():
        args = process.cmdline()[1:]
        while args and args[0] in ("-B", "-I", "-X"):
            if args[0] == "-X" and args[1:2] != ["utf8"]:
                break
            args = args[2:] if args[0] == "-X" else args[1:]
        if len(args) != 1 or (Path(process.cwd()) / args[0]).resolve() not in scripts:
            raise PipeError("Unexpected command server. Start iPhoneDesk from the same installation.")


def check_time(stop, deadline):
    if stop.is_set() or time.monotonic() >= deadline:
        raise PipeError("Command interrupted. Check the phone before trying again.")


def read_exact(pipe, size, stop, deadline):
    buf = bytearray()
    while len(buf) < size:
        check_time(stop, deadline)
        _, available, _ = win32pipe.PeekNamedPipe(pipe, 0)
        if not available:
            stop.wait(0.006)
            continue
        _, data = win32file.ReadFile(pipe, min(CHUNK, available, size - len(buf)))
        if not data:
            raise PipeError("Pipe closed.")
        buf.extend(data)
    return bytes(buf)


def receive(pipe, limit, stop, timeout):
    deadline = time.monotonic() + timeout
    size = struct.unpack("<I", read_exact(pipe, 4, stop, deadline))[0]
    if not 0 < size <= limit:
        raise PipeError("Unexpected message length.")
    message = json.loads(read_exact(pipe, size, stop, deadline).decode("utf-8"))
    if not isinstance(message, dict):
        raise PipeError("Expected an object.")
    return message


def send(pipe, obj, limit, stop, timeout):
    data = json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    if not 0 < len(data) <= limit:
        raise PipeError("Message too large.")
    data = struct.pack("<I", len(data)) + data
    offset = 0
    deadline = time.monotonic() + timeout
    while offset < len(data):
        check_time(stop, deadline)
        _, n = win32file.WriteFile(pipe, data[offset : offset + CHUNK])
        if not n:
            stop.wait(0.006)
        offset += n


class Listener:
    """A single bounded worker. No stored command queue or replay after disconnect."""

    def __init__(self, dispatch):
        self.dispatch = dispatch
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, name="iPhoneDesk commands", daemon=True)
        self.pipe = create_pipe(endpoint())

    def start(self):
        self.thread.start()

    def close(self):
        self.stop.set()

    def run(self):
        try:
            while not self.stop.is_set():
                try:
                    win32pipe.ConnectNamedPipe(self.pipe, None)
                except pywintypes.error as exc:
                    if exc.winerror == winerror.ERROR_PIPE_LISTENING:
                        self.stop.wait(0.025)
                        continue
                    if exc.winerror != winerror.ERROR_PIPE_CONNECTED:
                        if exc.winerror == winerror.ERROR_NO_DATA:
                            win32pipe.DisconnectNamedPipe(self.pipe)
                            continue
                        return
                try:
                    pid = win32pipe.GetNamedPipeClientProcessId(self.pipe)
                    nonce = os.urandom(32)
                    send(self.pipe, {"challenge": nonce.hex()}, 128, self.stop, 1)
                    request = receive(self.pipe, MAX_REQUEST, self.stop, 1.25)
                    peer, body = authenticate(request, nonce, pid)
                    if self.stop.is_set():
                        break
                    response = self.dispatch(peer, body)
                    send(self.pipe, response, MAX_REPLY, self.stop, 2.5)
                    # Avoid a blocking FlushFileBuffers if a caller abandons a response.
                    read_exact(self.pipe, 1, self.stop, time.monotonic() + 0.75)
                except (PipeError, pywintypes.error, InvalidSignature, ValueError, RecursionError):
                    pass
                finally:
                    request = body = response = None
                    try:
                        win32pipe.DisconnectNamedPipe(self.pipe)
                    except pywintypes.error:
                        pass
        finally:
            self.stop.set()
            self.pipe.Close()


def call(request, *, client):
    """Send once. Never retry a phone action after an ambiguous failure."""
    try:
        name = endpoint()
        # Windows can report BUSY for a few milliseconds after the previous
        # reply was acknowledged. Only retry opening, never writing.
        until = time.monotonic() + 0.25
        while True:
            try:
                pipe = win32file.CreateFile(
                    name,
                    win32con.GENERIC_READ | win32con.GENERIC_WRITE,
                    0,
                    None,
                    win32con.OPEN_EXISTING,
                    win32con.SECURITY_SQOS_PRESENT,
                    None,
                )
                break
            except pywintypes.error as exc:
                if exc.winerror != winerror.ERROR_PIPE_BUSY or time.monotonic() >= until:
                    raise
                time.sleep(0.01)
    except pywintypes.error as exc:
        if exc.winerror == winerror.ERROR_PIPE_BUSY:
            raise PipeError("Phone controls are busy. Wait for the other command to finish.") from exc
        raise PipeError(OFF) from exc
    try:
        check_server(pipe)
        win32pipe.SetNamedPipeHandleState(pipe, win32pipe.PIPE_NOWAIT, None, None)
        stop = threading.Event()
        challenge = receive(pipe, 128, stop, 2)
        if set(challenge) != {"challenge"} or not isinstance(challenge["challenge"], str):
            raise PipeError("Invalid command challenge.")
        nonce = bytes.fromhex(challenge["challenge"])
        send(pipe, client.envelope(nonce, request), MAX_REQUEST, stop, 1)
        result = receive(pipe, MAX_REPLY, stop, 10)
        win32file.WriteFile(pipe, b".")
        return result
    except (pywintypes.error, psutil.Error, ValueError, RecursionError, OSError) as exc:
        raise PipeError("Local connection lost. Check the phone before trying again.") from exc
    finally:
        pipe.Close()
