"""Wi-Fi discovery and verified CoreDevice connections. USB setup remains available."""

import asyncio
import contextlib
import ipaddress
import socket
from dataclasses import dataclass

import ifaddr
from pymobiledevice3.bonjour import browse_remotepairing
from pymobiledevice3.common import get_home_folder
from pymobiledevice3.exceptions import (
    PyMobileDevice3Exception,
    RemotePairingCompletedError,
)
from pymobiledevice3.lockdown import create_using_usbmux
from pymobiledevice3.pair_records import (
    get_local_pairing_record,
    get_remote_pairing_record_filename,
    iter_remote_paired_identifiers,
)
from pymobiledevice3.remote.siphash import validate_auth_tag
from pymobiledevice3.remote.tunnel_service import (
    PEER_ALT_IRK_KEY,
    RemotePairingLockdownService,
)
from pymobiledevice3.remote.userspace_tunnel import UserspaceRsdTunnel

from iphonedesk.device import wifi_address
from iphonedesk.device.link import (
    TARGET,
    DisplayService,
    LinkLost,
    NotReady,
    allowed_phones,
    check_phone,
    choose,
    close_tunnel,
    device_hash,
    find_phone,
    pairing_issue,
    read_hashes,
    remember,
    supported_version,
    usb_devices,
    verify_usb,
    write_hashes,
)
from iphonedesk.diagnostics import Code, Scan
from support import STATE

WIFI_TARGET = STATE / "wifi.sha256"
SETUP_REQUIRED = "Wi-Fi 관리에서 무선 등록을 시작하거나 USB로 등록하세요."
IMAGE_FAILED = "Wi-Fi로 개발자 이미지를 준비하지 못했습니다. 인터넷 연결을 확인하거나 USB로 한 번 연결하세요."
NO_ROUTE = "같은 네트워크에서 iPhone의 Wi-Fi와 잠금 해제를 확인해 주세요."
OFFLINE = "iPhone 잠금을 풀고 PC와 같은 네트워크에 연결하세요. 위쪽 메뉴의 Wi-Fi 관리에서 IP 주소로도 찾을 수 있습니다."
PAIRING_MISSING = "무선 등록을 확인할 수 없습니다. USB로 다시 등록하세요."
LAN_REQUIRED = "PC를 iPhone과 같은 공유기의 Wi-Fi 또는 유선 LAN에 연결해 주세요."
WIFI_SCAN_LIMIT = 5.25
USB_HINTS = {
    Code.TRUST: "iPhone에서 이 PC를 신뢰한 뒤 새로고침하세요.",
    Code.LOCKED: "iPhone 잠금을 풀고 다시 시도하세요.",
    Code.PAIRING: "USB 페어링 정보를 확인하지 못했습니다. Apple 기기 앱에서 연결을 확인하세요.",
    Code.IDENTITY: "USB 기기가 바뀌었습니다. 다시 연결하고 새로고침하세요.",
    Code.DEVICE_TYPE: "USB에 연결한 기기가 iPhone인지 확인해 주세요.",
    Code.TIMEOUT: "USB 응답이 늦습니다. iPhone 잠금을 풀고 다시 찾아보세요.",
    Code.USB_READ: "USB 기기 정보를 읽지 못했습니다. Apple 기기 앱에서 연결을 확인하세요.",
    Code.USB_SERVICE: "USB 기기를 찾을 수 없습니다. Apple 기기 앱을 확인하세요.",
}


def registered():
    """The library owns the pairing record. A saved address never grants access."""
    try:
        return WIFI_TARGET.is_file() and bool(read_hashes(WIFI_TARGET, wifi=True))
    except NotReady:
        return False


def forget_wifi(target):
    """Forget the selector and address for this phone without changing system pairing."""
    if not target or target not in registered_phones():
        raise NotReady("기기 목록을 새로고침해 주세요.")
    pins = read_hashes(WIFI_TARGET, wifi=True)
    save_address(target, "")
    write_hashes(WIFI_TARGET, pins - {target}, wifi=True)


def record_key(serial):
    record = get_local_pairing_record(get_remote_pairing_record_filename(serial), get_home_folder())
    if not record or not record.get(PEER_ALT_IRK_KEY):
        raise NotReady(SETUP_REQUIRED)
    return record[PEER_ALT_IRK_KEY]


def registered_phones():
    if not WIFI_TARGET.is_file():
        return set()
    wifi = read_hashes(WIFI_TARGET, wifi=True)
    pins = allowed_phones()
    return wifi if pins is None else wifi & pins


def matching_records(pins):
    if not pins:
        return {}
    return {
        digest: serial
        for serial in iter_remote_paired_identifiers()
        if (digest := device_hash(serial)) in pins
    }


def selected_phone(target=None):
    return choose(matching_records(registered_phones()), target, SETUP_REQUIRED)


def standalone():
    """Standalone tools have no window selection that can supersede their request."""


async def verify_address(target, value, *, check=standalone):
    """Only check the selected phone's service. Do not pair, open a tunnel or start sharing."""
    if not target or not isinstance(value, str):
        raise NotReady("기기 목록을 새로고침해 주세요.")
    if not value:
        return
    serial = selected_phone(target)
    if not wifi_address.private_address(value):
        raise NotReady("iPhone의 사설 IPv4 주소를 입력해 주세요.")
    routes = lan_interfaces()
    if not wifi_address.local_source(value, routes):
        raise NotReady("이 PC와 같은 네트워크에 있는 iPhone의 IP 주소를 입력하세요.")
    key = record_key(serial)
    for _ in range(2):
        check()
        if await wifi_address.resolve(target, value, key, routes):
            return
    raise NotReady("이 주소에서 등록한 iPhone을 확인하지 못했습니다. 주소와 Wi-Fi를 확인하세요.")


def save_address(target, value, *, check=standalone):
    if not target or target not in registered_phones():
        raise NotReady("기기 목록을 새로고침해 주세요.")
    check()
    try:
        wifi_address.save(target, value)
    except (ValueError, OSError) as exc:
        raise NotReady("이 PC에 Wi-Fi 주소 설정을 저장하지 못했습니다.") from exc


def update_saved_address(serial, host, *, check=standalone):
    """Follow a changed DHCP lease only after the selected peer authenticated."""
    digest = device_hash(serial)
    previous = wifi_address.read(digest)
    if previous and previous != host and wifi_address.private_address(host):
        with contextlib.suppress(NotReady, OSError, ValueError):
            if wifi_address.local_source(host, lan_interfaces()):
                save_address(digest, host, check=check)


def display_name(value):
    """Device names are labels only. Keep one line and strip direction overrides."""
    if not isinstance(value, str):
        return ""
    clean = "".join(ch for ch in value if ch.isprintable() or ch.isspace())
    return " ".join(clean.split())[:100]


@dataclass(frozen=True, repr=False)
class Phone:
    digest: str
    name: str = ""
    usb: bool = False
    wifi: bool = False
    ip: str = ""
    allowed: bool = True
    wifi_issue: str = ""

    @property
    def available(self):
        return self.allowed and (self.usb or bool(self.ip))

    @property
    def needs_pairing(self):
        return self.wifi_issue == PAIRING_MISSING

    @property
    def details(self):
        if not self.allowed:
            return "USB  ·  이 PC에 추가 필요"
        if self.ip:
            return ("USB + Wi-Fi" if self.usb else "Wi-Fi") + "  ·  " + self.ip
        if self.usb:
            return "USB"
        if self.needs_pairing:
            return "Wi-Fi  ·  등록 확인 필요"
        if self.wifi_issue == LAN_REQUIRED:
            return "Wi-Fi  ·  PC 네트워크 확인"
        return "저장된 기기  ·  Wi-Fi 응답 없음"


async def usb_name(serial):
    async with await create_using_usbmux(serial=serial, connection_type="USB", autopair=False) as ld:
        verify_usb(ld, serial)
        return display_name(ld.all_values.get("DeviceName")) or display_name(ld.display_name)


async def add_usb(target, *, check=standalone):
    """Expand an existing allowlist only after the user approves this specific USB device."""
    check()
    if allowed_phones() is None or not target:
        raise NotReady("기기 목록을 새로고침해 주세요.")
    serial = choose(await usb_devices(), target, "추가할 iPhone을 USB로 연결해 주세요.")
    check()
    await usb_name(serial)
    check()
    remember(TARGET, target)


async def register(target=None, *, check=standalone):
    """Pair only during an explicit request, with an already trusted USB device."""
    check()
    serial = await find_phone(target)
    check()
    await check_phone(serial)
    check()
    async with await create_using_usbmux(serial=serial, connection_type="USB", autopair=False) as ld:
        verify_usb(ld, serial)
        name = display_name(ld.all_values.get("DeviceName")) or display_name(ld.display_name)
        check()
        service = await RemotePairingLockdownService.create(ld)
        try:
            check()
            await service.connect(autopair=True)
        except RemotePairingCompletedError:
            # A successful new registration closes its control channel.
            pass
        finally:
            await service.close()
    check()
    record_key(serial)
    check()
    remember(WIFI_TARGET, device_hash(serial), wifi=True)
    return name


def lan_interfaces():
    """Keep directly attached networks, excluding the iPhone's USB tether."""
    routes = {}
    for adapter in ifaddr.get_adapters():
        name = adapter.nice_name.casefold()
        if any(
            s in name
            for s in ("apple mobile device", "iphone", "bluetooth", "loopback", "tailscale", "hyper-v")
        ):
            continue
        for addr in adapter.ips:
            try:
                host = addr.ip if addr.is_IPv4 else addr.ip[0]
                interface = ipaddress.ip_interface(f"{host}/{addr.network_prefix}")
            except (ValueError, TypeError, IndexError):
                continue
            ip = interface.ip
            if not (ip.is_link_local or ip.is_loopback or ip.is_unspecified):
                routes[ip] = interface.network
    return routes


def local_route(host, routes):
    """Ask Windows which source it would use. UDP connect sends no data."""
    peer = ipaddress.ip_address(host)
    if peer in routes or peer.is_multicast or peer.is_unspecified or peer.is_link_local or peer.is_loopback:
        return False
    if not any(peer in net for net in routes.values()):
        return False
    family = socket.AF_INET if peer.version == 4 else socket.AF_INET6
    try:
        with socket.socket(family, socket.SOCK_DGRAM) as probe:
            probe.connect((host, 49152))
            source = ipaddress.ip_address(probe.getsockname()[0])
    except OSError:
        return False
    return source in routes and peer in routes[source]


def authenticated_phones(answer, keys):
    """Yield only registered phones whose key authenticates this advertisement."""
    identifier = answer.properties.get("identifier")
    tag = answer.properties.get("authTag")
    if not identifier or not tag or not isinstance(answer.port, int) or not 0 < answer.port <= 65535:
        return
    for digest, key in keys.items():
        with contextlib.suppress(TypeError, ValueError, AttributeError):
            if validate_auth_tag(key, identifier, tag):
                yield digest


def bonjour_matches(replies, keys, routes, seen):
    """Prefer IPv4 and ignore duplicate or off-network endpoints."""
    matches = set()
    for answer in replies:
        for digest in authenticated_phones(answer, keys):
            for address in answer.addresses:
                dest = (digest, address.ip, answer.port)
                if dest in seen or dest in matches:
                    continue
                with contextlib.suppress(ValueError, OSError):
                    if local_route(address.ip, routes):
                        matches.add(dest)
    return sorted(matches, key=lambda entry: (":" in entry[1], entry))


async def _discovery_window(keys, routes, hints, seen, timeout):
    """Run the saved-address checks alongside one Bonjour collection window."""
    browser = asyncio.create_task(browse_remotepairing(timeout=timeout))
    direct = [
        asyncio.create_task(wifi_address.resolve(digest, host, keys[digest], routes))
        for digest, host in hints.items()
    ]
    try:
        for future in asyncio.as_completed(direct):
            match = await future
            if match:
                yield match
        try:
            replies = await browser
        except OSError:
            if not direct:
                raise
            replies = []
    finally:
        # The picker can stop on a direct answer while Bonjour is still listening.
        for task in (browser, *direct):
            if not task.done():
                task.cancel()
        await asyncio.gather(browser, *direct, return_exceptions=True)
    for match in bonjour_matches(replies, keys, routes, seen):
        yield match


async def endpoints(keys, *, listing=False):
    """List authenticated routes or try alternatives for one selected phone."""
    if not keys:
        return
    routes = lan_interfaces()
    if not routes:
        raise NotReady(LAN_REQUIRED)
    hints = {digest: host for digest in keys if (host := wifi_address.read(digest))}
    seen = set()
    resolved = set()
    # A tether can answer before Wi-Fi. Space retries beyond the one-second
    # multicast suppression window (RFC 6762 §6), even after a recent refresh.
    for attempt, timeout in enumerate((1.2, 2.4, 1.2)):
        if not listing and attempt == 2 and seen:
            break
        # A quick reply from one phone must not shorten another phone's search.
        pending = {digest: host for digest, host in hints.items() if digest not in resolved}
        replies = _discovery_window(keys, routes, pending, seen, timeout)
        async with contextlib.aclosing(replies):
            async for match in replies:
                if match in seen:
                    continue
                seen.add(match)
                resolved.add(match[0])
                yield match
                if listing and len(resolved) == len(keys):
                    return


async def addresses(serial):
    keys = {device_hash(serial): record_key(serial)}
    async with contextlib.aclosing(endpoints(keys)) as stream:
        count = 0
        async for _, host, port in stream:
            yield host, port
            count += 1
            if count == 3:
                return


async def usb_listing():
    devices = await asyncio.wait_for(usb_devices(), 2)
    names = await asyncio.gather(
        *(asyncio.wait_for(usb_name(serial), 2) for serial in devices.values()), return_exceptions=True
    )
    trusted = {d: name for d, name in zip(devices, names, strict=True) if isinstance(name, str)}
    failures = {usb_issue(result) for result in names if not isinstance(result, str)}
    # A mixed set of errors does not establish that the user declined trust.
    issue = next(iter(failures), None) if len(failures) <= 1 else Code.USB_READ
    return trusted, issue


def usb_issue(error):
    if isinstance(error, TimeoutError):
        return Code.TIMEOUT
    if isinstance(error, NotReady) and isinstance(error.code, Code) and error.code in USB_HINTS:
        return error.code
    return pairing_issue(error) or Code.USB_READ


async def wifi_listing():
    pins = registered_phones()
    keys = {}
    for digest, serial in matching_records(pins).items():
        with contextlib.suppress(NotReady, OSError, ValueError):
            keys[digest] = record_key(serial)
    issues = dict.fromkeys(pins - keys.keys(), PAIRING_MISSING)
    ips = {}
    try:
        # A stalled Bonjour browser must not discard a working USB result.
        async with asyncio.timeout(WIFI_SCAN_LIMIT):
            async for digest, host, _ in endpoints(keys, listing=True):
                ips.setdefault(digest, host)
    except NotReady:
        issues.update(dict.fromkeys(keys.keys() - ips.keys(), LAN_REQUIRED))
    except OSError:
        pass
    return pins, ips, issues


async def discover(on_usb=None):
    """List verified routes without a media or RSD tunnel. A sole trusted USB route can be used early."""

    async def wired_first():
        devices, issue = await usb_listing()
        if on_usb and len(devices) == 1 and not issue:
            digest, name = next(iter(devices.items()))
            # Do not preselect one device while other registered phones are still being resolved.
            # registered_phones also checks the USB allowlist.
            with contextlib.suppress(NotReady, OSError):
                if registered_phones() == {digest}:
                    on_usb(Phone(digest, name, usb=True, wifi=True))
        return devices, issue

    wired, radio = await asyncio.gather(wired_first(), wifi_listing(), return_exceptions=True)
    if isinstance(wired, Exception):
        usb, issue = {}, Code.TIMEOUT if isinstance(wired, TimeoutError) else Code.USB_SERVICE
    else:
        usb, issue = wired
    paired, ips, issues = (set(), {}, {}) if isinstance(radio, Exception) else radio
    allowed = allowed_phones()
    phones = [
        Phone(
            digest,
            usb.get(digest, ""),
            digest in usb,
            digest in paired,
            ips.get(digest, ""),
            allowed is None or digest in allowed,
            issues.get(digest, ""),
        )
        for digest in sorted(usb.keys() | paired)
    ]
    phones.sort(key=lambda p: (not p.available, not p.usb))
    if not phones and issue:
        hint = USB_HINTS[issue]
    elif isinstance(radio, Exception):
        hint = PAIRING_MISSING
    elif not phones:
        hint = "iPhone의 잠금을 풀고 USB로 연결해 주세요."
    elif len(phones) == 1 and phones[0].wifi_issue:
        hint = phones[0].wifi_issue
    elif not any(p.available or not p.allowed for p in phones):
        hint = OFFLINE
    else:
        hint = ""
    usb_result = issue or (Code.OK if usb else Code.EMPTY)
    if usb and not any(p.usb and p.allowed for p in phones):
        usb_result = Code.NOT_ADDED
    if isinstance(radio, Exception):
        wifi_result = Code.TIMEOUT if isinstance(radio, TimeoutError) else Code.ERROR
    elif ips:
        wifi_result = Code.OK
    elif not paired:
        wifi_result = Code.NOT_REGISTERED
    elif PAIRING_MISSING in issues.values():
        wifi_result = Code.PAIRING
    elif LAN_REQUIRED in issues.values():
        wifi_result = Code.NETWORK
    else:
        wifi_result = Code.OFFLINE
    return phones, hint, Scan(usb_result, wifi_result)


@contextlib.asynccontextmanager
async def _verified_tunnel(serial, check):
    async with contextlib.aclosing(addresses(serial)) as candidates:
        async for address in candidates:
            check()
            conn = UserspaceRsdTunnel(
                serial=serial,
                autopair=False,
                remotepairing=True,
                remotepairing_address=address,
                remotepairing_fallback=False,
            )
            try:
                try:
                    rsd = await asyncio.wait_for(conn.aopen(), 7)
                except (OSError, asyncio.IncompleteReadError, PyMobileDevice3Exception):
                    check()
                    continue
                check()
                if rsd.udid != serial or not str(rsd.product_type).startswith("iPhone"):
                    raise NotReady("등록한 iPhone과 달라서 Wi-Fi 연결을 중단했습니다.", code=Code.IDENTITY)
                supported_version(rsd.product_version)
                if not await asyncio.wait_for(rsd.get_developer_mode_status(), 4):
                    raise NotReady(
                        "설정 → 개인정보 보호 및 보안에서 개발자 모드를 켜 주세요.", code=Code.DEVELOPER_MODE
                    )
                await candidates.aclose()
                check()
                yield rsd, address[0]
                return
            finally:
                await close_tunnel(conn)
    raise LinkLost(NO_ROUTE)


@contextlib.asynccontextmanager
async def connect(target=None, *, check=standalone, prepare=None):
    """Only an explicit screen request can prepare an image. Inspection remains read-only."""
    check()
    serial = selected_phone(target)
    for attempt in range(2):
        check()
        if attempt and selected_phone(target) != serial:
            raise NotReady("선택한 iPhone이 바뀌어 연결을 중단했습니다.", code=Code.IDENTITY)
        async with _verified_tunnel(serial, check) as (rsd, host):
            check()
            if DisplayService.SERVICE_NAME in rsd.peer_info["Services"]:
                update_saved_address(serial, host, check=check)
                check()
                yield rsd
                return
            if attempt:
                raise NotReady(IMAGE_FAILED)
            if not target or prepare is None:
                raise NotReady("개발자 화면 서비스가 열려 있지 않아 상태를 확인할 수 없습니다.")
            await prepare(rsd)
        # Re-read services only on a fresh authenticated tunnel to the same phone.
        check()
        await asyncio.sleep(1)
