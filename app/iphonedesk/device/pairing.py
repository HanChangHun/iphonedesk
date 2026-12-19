"""Explicit, device-initiated iOS 27 pairing on one local IPv4 interface."""

import asyncio
import contextlib
import os
import re
import socket
from collections import deque
from pathlib import Path
from stat import S_ISREG
from tempfile import NamedTemporaryFile
from uuid import uuid4

from pymobiledevice3 import bonjour
from pymobiledevice3.exceptions import PyMobileDevice3Exception
from pymobiledevice3.remote.tunnel_service import PairableHost, PairableHostInfo
from PySide6.QtCore import QIODevice, QLockFile, QSaveFile

from iphonedesk.device import link, wifi_address, wireless
from iphonedesk.device.link import NotReady
from iphonedesk.diagnostics import Code

PAIR_TIMEOUT = 120
REVIEW_TIMEOUT = 60
NO_LAN = "무선 등록에 필요한 사설 IPv4 주소가 없습니다."
UNAVAILABLE = "PC의 네트워크와 방화벽을 확인한 뒤 다시 등록하세요."
TIMEOUT = "등록 시간이 지났습니다. 개발자 설정을 확인하고 다시 시도하세요."
FAILED = "등록하지 못했습니다. iPhone에서 페어링 상태를 확인하세요."
NOT_IPHONE = "기기 정보를 확인할 수 없어 등록하지 않았습니다."
EXISTS = (
    "기존 페어링을 유지했습니다. iPhone에서 새로 추가된 PC를 확인한 뒤 Wi-Fi로 연결하거나 USB로 재등록하세요."
)
SAVE_FAILED = "PC에 저장하지 못했습니다. iPhone에서 페어링을 확인하세요."
INTERRUPTED = "무선 등록이 중단됐습니다. iPhone의 페어링을 확인한 뒤 USB로 다시 등록하세요."
RECOVERY_FAILED = "무선 등록을 정리하지 못했습니다. 다른 창과 저장 폴더를 확인한 뒤 다시 여세요."


def _pending():
    return wireless.WIFI_TARGET.with_suffix(".pending")


def require_ready():
    """Never use a profile with an incomplete or unreadable registration."""
    try:
        _pending().lstat()
    except FileNotFoundError:
        return
    except OSError:
        pass
    raise NotReady(RECOVERY_FAILED, code=Code.PAIRING)


@contextlib.contextmanager
def _registration_lock():
    _pending().parent.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(_pending()) + ".lock")
    lock.setStaleLockTime(0)  # Never take over a live writer just because disk I/O is slow.
    if not lock.tryLock(0):
        raise NotReady(RECOVERY_FAILED, code=Code.PAIRING)
    try:
        yield
    finally:
        lock.unlock()


def _begin_registration(digest, allowed):
    """Persist only the existing device hash and which app permissions would be new."""
    require_ready()
    path = wireless.WIFI_TARGET
    wifi = link.read_hashes(path, wifi=True) if path.exists() else set()
    add_wifi = digest not in wifi
    # A missing USB list must never turn a previously restricted profile into an open one.
    pin = "-" if allowed is None else str(int(digest not in allowed))
    data = f"{digest} {int(add_wifi)}{pin}".encode("ascii")
    marker = QSaveFile(str(_pending()))
    if not marker.open(QIODevice.OpenModeFlag.WriteOnly):
        raise NotReady(SAVE_FAILED, code=Code.PAIRING)
    if marker.write(data) != len(data) or not marker.commit():
        raise NotReady(SAVE_FAILED, code=Code.PAIRING)


def _restore_permissions():
    # Only subtract this request's additions. Never delete library records, follow a stored
    # path, restore an entire old list, or turn a required USB list into unrestricted mode.
    marker = _pending()
    if not S_ISREG(marker.lstat().st_mode):
        raise NotReady(RECOVERY_FAILED, code=Code.PAIRING)
    with marker.open("rb") as data:
        match = re.fullmatch(rb"([0-9a-f]{64}) ([01])([01-])", data.read(68))
    if not match:
        raise NotReady(RECOVERY_FAILED, code=Code.PAIRING)
    digest = match[1].decode("ascii")
    for path, added, wifi in ((link.TARGET, match[3], False), (wireless.WIFI_TARGET, match[2], True)):
        if added == b"-" or (wifi and added == b"0"):
            continue
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            if wifi:  # Exited before the first Wi-Fi entry was written.
                continue
            raise
        if not S_ISREG(mode):
            raise NotReady(RECOVERY_FAILED, code=Code.PAIRING)
        pins = link.read_hashes(path, wifi=wifi)
        if added == b"1" and digest in pins:
            link.write_hashes(path, pins - {digest}, wifi=wifi)
    marker.unlink()


def recover_interrupted():
    """Run between requests, before discovery. A failed cleanup can safely be retried."""
    try:
        _pending().lstat()
    except FileNotFoundError:
        return False
    except OSError:
        raise NotReady(RECOVERY_FAILED, code=Code.PAIRING) from None
    try:
        with _registration_lock():
            _restore_permissions()
    except (OSError, NotReady):
        raise NotReady(RECOVERY_FAILED, code=Code.PAIRING) from None
    return True


@contextlib.contextmanager
def _registration(digest):
    with _registration_lock():
        allowed = link.allowed_phones()
        _begin_registration(digest, allowed)
        try:
            yield allowed
        except BaseException:
            # The in-process rollback has already run. Keep the marker if cleanup failed.
            _restore_permissions()
            raise
        else:
            _pending().unlink()


def sources():
    """List only private LAN addresses. This does not send packets or open a listener."""
    return sorted(str(ip) for ip in wireless.lan_interfaces() if wifi_address.private_address(str(ip)))


class _LocalQueries(asyncio.DatagramProtocol):
    """Deliver only questions routed through the interface the user picked."""

    def __init__(self, queue, source, routes):
        self.queue = queue
        self.source = source
        self.routes = routes
        self.send_errors = deque(maxlen=1)

    def error_received(self, exc):
        self.send_errors.append(exc)

    def datagram_received(self, data, addr):
        if self.queue.full() or not 12 <= len(data) <= 9000 or data[2] & 0x80:
            return
        if wifi_address.local_source(addr[0], self.routes) == self.source:
            self.queue.put_nowait((data, addr))


async def _bind_queries(queue, source):
    # A wildcard port is needed for multicast. Join the group on this interface only.
    routes = wireless.lan_interfaces()
    if wifi_address.private_address(source) not in routes:
        raise OSError("Selected interface is no longer available")
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("", bonjour.MDNS_PORT))
        membership = socket.inet_aton(bonjour.MDNS_MCAST_V4) + socket.inet_aton(source)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, membership)
        transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
            lambda: _LocalQueries(queue, source, routes), sock=sock
        )
        return transport, sock
    except BaseException:
        sock.close()
        raise


class _Advertisement(bonjour.MDNSResponder):
    """Use the pinned library's IPv4 transport only. Its default also sends on every IPv6 adapter."""

    async def __aenter__(self):
        ((_, source),) = self.addresses
        self._queue = asyncio.Queue(maxsize=16)
        self._transports = [await _bind_queries(self._queue, source)]
        try:
            self._serve_task = asyncio.create_task(self._serve())
            self._announce()
            await asyncio.sleep(0.25)
            self._announce()
            if bonjour.multicast_send_errors(self._transports):
                raise OSError("Local discovery is unavailable")
            return self
        except BaseException:
            # __aexit__ is not automatic if startup itself was cancelled.
            await self.__aexit__(None, None, None)
            raise


class _StagedPath(Path):
    """Route the pinned serializer's Path.write_bytes through the delete-on-close handle."""

    def __init__(self, output):
        super().__init__(output.name)
        self.output = output

    def with_segments(self, *segments):
        # Derived paths such as .parent must never inherit the staged file handle.
        return Path(*segments)

    def write_bytes(self, data):
        return self.output.write(data)


class _Host(PairableHost):
    """Let the library serialize its own record without opening the final path for writing."""

    staging = None

    @property
    def pair_record_path(self):
        return self.staging if self.staging is not None else super().pair_record_path

    def unused_path(self):
        path = self.pair_record_path
        if path.exists() or path.is_symlink():
            raise NotReady(EXISTS, code=Code.PAIRING)
        return path

    def publish(self, digest, check, commit):
        """Never replace another pairing. Publish the allowlist entry last if one is required."""
        path = self.unused_path()
        wifi = wireless.WIFI_TARGET
        with _registration(digest) as allowed, contextlib.ExitStack() as rollback:
            # Windows drops the staging name even if this process exits abruptly.
            with NamedTemporaryFile(dir=path.parent, prefix=".pair-", suffix=".tmp") as output:
                self.staging = _StagedPath(output)
                try:
                    self.save_pair_record()
                    output.flush()
                    check()
                    identity = os.fstat(output.fileno())
                    # A hard link publishes the entire file and fails if a record appeared meanwhile.
                    os.link(self.staging, path)
                    rollback.callback(_undo_record, path, identity)
                finally:
                    self.staging = None
            check()
            wireless.record_key(self.peer_device.udid)
            check()
            _add_selector(rollback, wifi, digest, wifi=True)
            if allowed is not None and digest not in allowed:
                check()
                _add_selector(rollback, link.TARGET, digest, wifi=False)
            check()
            # Only dropping rollback callbacks happens under the engine's selection lock.
            commit(rollback.pop_all)


def _undo_record(path, identity):
    if path.is_file() and os.path.samestat(path.stat(), identity):
        path.unlink()


def _add_selector(rollback, path, digest, *, wifi):
    """Restore only files still matching this request if the selection changes mid-save."""
    previous = link.read_hashes(path, wifi=wifi) if path.exists() else None
    if previous and digest in previous:
        return
    updated = (previous or set()) | {digest}

    def undo():
        if path.is_file() and link.read_hashes(path, wifi=wifi) == updated:
            if previous is None:
                path.unlink()
            else:
                link.write_hashes(path, previous, wifi=wifi)

    link.write_hashes(path, updated, wifi=wifi)
    rollback.callback(undo)


def _peer(host):
    peer = host.peer_device
    if (
        peer is None
        or not isinstance(peer.model, str)
        or not peer.model.startswith("iPhone")
        or not isinstance(peer.udid, str)
        or not re.fullmatch(r"(?:[0-9a-fA-F]{8}-[0-9a-fA-F]{16}|[0-9a-fA-F]{40})", peer.udid)
    ):
        raise NotReady(NOT_IPHONE, code=Code.DEVICE_TYPE)
    return link.device_hash(peer.udid), wireless.display_name(peer.name) or "iPhone"


async def _receive(source, info, notify, check):
    """Accept one on-link phone. No detached callback may complete pairing after cancellation."""
    incoming = asyncio.get_running_loop().create_future()

    def accept(reader, writer):
        remote = writer.get_extra_info("peername")
        if not incoming.done() and remote:
            with contextlib.suppress(OSError, ValueError):
                routes = wireless.lan_interfaces()
                if wifi_address.local_source(remote[0], routes) == source:
                    incoming.set_result((reader, writer))
                    return
        writer.close()

    def code(pin):
        check()
        if not isinstance(pin, str) or not re.fullmatch(r"[0-9]{6}", pin):
            raise NotReady(FAILED, code=Code.PAIRING)
        notify("code", pin)

    server = await asyncio.start_server(accept, source, 0, family=socket.AF_INET)
    try:
        port = server.sockets[0].getsockname()[1]
        async with _Advertisement(
            bonjour.REMOTEPAIRING_PAIRABLE_HOST_SERVICE_NAME,
            info.identifier,
            port,
            info.mdns_txt_records(),
            addresses=[(socket.AF_INET, source)],
        ):
            check()
            notify("waiting", info.name)
            reader, writer = await incoming
            server.close()
        check()
        host = _Host(reader, writer, info)
        await host.accept(pin_callback=code)
        check()
        return host
    finally:
        server.close()
        incoming.cancel()
        if not incoming.cancelled():
            _, writer = incoming.result()
            writer.close()
            with contextlib.suppress(OSError, TimeoutError):
                await asyncio.wait_for(writer.wait_closed(), 1)
        await server.wait_closed()


async def register(source, notify, confirm, *, check, commit):
    """Require both phone-side code entry and PC-side review. Never open a screen session."""
    check()
    require_ready()
    if source not in sources():
        raise NotReady(NO_LAN, code=Code.NETWORK)
    link.allowed_phones()
    if wireless.WIFI_TARGET.exists():
        link.read_hashes(wireless.WIFI_TARGET, wifi=True)
    # Avoid announcing a hostname-derived identifier. The library remembers this one
    # in the approved record and uses it for subsequent connections to that phone.
    identifier = str(uuid4()).upper()
    info = PairableHostInfo(name="iPhone Desk " + identifier[:4], identifier=identifier)
    try:
        async with asyncio.timeout(PAIR_TIMEOUT):
            host = await _receive(source, info, notify, check)
    except TimeoutError:
        raise NotReady(TIMEOUT, code=Code.TIMEOUT) from None
    except OSError:
        raise NotReady(UNAVAILABLE, code=Code.NETWORK) from None
    except (PyMobileDevice3Exception, KeyError, ValueError, TypeError):
        raise NotReady(FAILED, code=Code.PAIRING) from None
    check()
    digest, name = _peer(host)
    try:
        host.unused_path()
    except OSError:
        raise NotReady(SAVE_FAILED, code=Code.PAIRING) from None
    try:
        async with asyncio.timeout(REVIEW_TIMEOUT):
            await confirm(name)
    except TimeoutError:
        raise NotReady(TIMEOUT, code=Code.TIMEOUT) from None
    check()
    if source not in sources():
        raise NotReady(NO_LAN, code=Code.NETWORK)
    try:
        host.publish(digest, check, commit)
    except FileExistsError:
        raise NotReady(EXISTS, code=Code.PAIRING) from None
    except (OSError, ValueError, PyMobileDevice3Exception):
        raise NotReady(SAVE_FAILED, code=Code.PAIRING) from None
    return digest, name
