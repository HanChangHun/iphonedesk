"""Offline checks for optional per-phone IPv4 discovery. No device or Windows profile access."""

import asyncio
import base64
import contextlib
import ctypes
import ipaddress
import socket
import struct
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from pymobiledevice3 import bonjour
from pymobiledevice3.exceptions import InvalidServiceError, UserDeniedPairingError
from pymobiledevice3.remote.siphash import compute_auth_tag

from iphonedesk.device import mdns, wifi_address, wifi_trust, wireless
from iphonedesk.device.link import LinkLost, NotReady, device_hash
from iphonedesk.diagnostics import Code
from iphonedesk.engine import Engine
from iphonedesk.ui import window as desk
from tests.fixtures import WindowTestCase

PHONE = device_hash("sample")
OTHER = device_hash("another")
HOST, NEW, PC = "192.168.22.43", "192.168.22.61", "192.168.22.2"
KEY = b"A" * 16
PORT = 49168
LAN = {ipaddress.ip_address(PC): ipaddress.ip_network("192.168.22.0/24")}
TX = b"\x02\x05"


def properties(key=KEY):
    tag = compute_auth_tag(key, "example")
    return {"identifier": "example", "authTag": base64.b64encode(tag).decode("ascii")}


def answer(ip=NEW, key=KEY):
    return SimpleNamespace(port=PORT, properties=properties(key), addresses=[SimpleNamespace(ip=ip)])


def packet(
    *,
    ip=HOST,
    key=KEY,
    ttl=90,
    port=PORT,
    target="phone.local.",
    service=wifi_address.SERVICE,
    txt_name=None,
    conflict=False,
    flags=0x8400,
    extra=(),
):
    name = "sample." + service
    rr = bonjour._build_rr

    def address(value):
        host = ipaddress.ip_address(value)
        kind = bonjour.QTYPE_A if host.version == 4 else bonjour.QTYPE_AAAA
        return rr("phone.local.", kind, host.packed, ttl, True)

    records = [
        rr(service, bonjour.QTYPE_PTR, bonjour.encode_name(name), ttl, False),
        rr(txt_name or name, bonjour.QTYPE_TXT, bonjour._encode_txt(properties(key)), ttl, True),
        rr(name, bonjour.QTYPE_SRV, bonjour._encode_srv(0, 0, port, target), ttl, True),
        *(address(value) for value in (ip, *extra)),
    ]
    if conflict:
        records.append(rr(name, bonjour.QTYPE_SRV, bonjour._encode_srv(0, 0, port + 1, target), ttl, True))
    return TX + struct.pack("!5H", flags, 0, 1, 0, len(records) - 1) + b"".join(records)


def fake_network():
    return SimpleNamespace(
        socket=MagicMock(),
        AF_INET=socket.AF_INET,
        SOCK_DGRAM=socket.SOCK_DGRAM,
        IPPROTO_IP=socket.IPPROTO_IP,
        IP_TTL=socket.IP_TTL,
    )


class AddressTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.profile = Path(temp) / "wifi-addresses.ini"
        self.enterContext(patch.object(wifi_address, "PROFILE", self.profile))

    def test_preferences_are_opt_in_and_separate_per_phone(self):
        self.assertEqual(wifi_address.read(PHONE), "")
        self.assertFalse(self.profile.exists())
        wifi_address.save(PHONE, HOST)
        wifi_address.save(OTHER, NEW)
        self.assertEqual(wifi_address.read(PHONE), HOST)
        self.assertEqual(wifi_address.read(OTHER), NEW)
        self.assertNotIn("sample", self.profile.read_text())
        wifi_address.save(PHONE, "")
        self.assertEqual(wifi_address.read(PHONE), "")
        self.assertEqual(wifi_address.read(OTHER), NEW)
        with self.assertRaises(ValueError):
            wifi_address.save("../other", HOST)

    def test_only_strict_private_ipv4_literals(self):
        for value in ("10.1.2.3", "172.16.0.1", "172.31.5.2", HOST):
            self.assertIsNotNone(wifi_address.private_address(value))
        for value in (
            "example.com",
            "10.0.01.1",
            "127.0.0.1",
            "8.8.8.8",
            "172.32.0.1",
            "172.15.0.1",
            "100.64.0.1",
            "224.0.0.251",
            "169.254.1.2",
            "::1",
            "10.0.0.1:1",
            HOST + "\n",
            None,
            123,
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                wifi_address.save(PHONE, value)
        self.assertFalse(self.profile.exists())
        self.profile.write_text("[hosts]\n" + PHONE + "=example.com\n")
        self.assertEqual(wifi_address.read(PHONE), "")

    def test_route_rejects_self_broadcast_tether_and_other_networks(self):
        with patch.object(wifi_address, "socket", fake_network()) as net:
            for ip in (PC, "192.168.22.0", "192.168.22.255", "172.20.10.1", "10.0.0.5", "example.com"):
                self.assertIsNone(wifi_address.local_source(ip, LAN))
            net.socket.assert_not_called()
            route = net.socket.return_value.__enter__.return_value
            route.getsockname.return_value = ("10.0.0.1", 1)
            self.assertIsNone(wifi_address.local_source(HOST, LAN))
            route.getsockname.return_value = (PC, 1)
            self.assertEqual(wifi_address.local_source(HOST, LAN), PC)
            route.send.assert_not_called()
            route.sendto.assert_not_called()

    def test_requires_matching_signed_service_source_and_current_transaction(self):
        def verify(data):
            return wifi_address.verified_port(data, TX, HOST, KEY)

        self.assertEqual(verify(packet()), PORT)
        invalid = (
            b"",
            packet()[:-7],
            b"xx" + packet()[2:],
            packet() + bytes(9001),
            packet(ip=NEW),
            packet(key=b"B" * 16),
            packet(ttl=0),
            packet(port=0),
            packet(target="other.local."),
            packet(service="_other._tcp.local."),
            packet(txt_name="other." + wifi_address.SERVICE),
            packet(conflict=True),
            packet(flags=0),
            packet(flags=0x8600),
            packet(flags=0x8403),
            TX + struct.pack("!5H", 0x8400, 0, 65535, 0, 0),
            TX + struct.pack("!5H", 0x8400, 0, 1, 0, 0) + b"\xc0\xff",
        )
        for i, data in enumerate(invalid):
            with self.subTest(i=i):
                self.assertIsNone(verify(data))


def windows_records(data):
    """Let Windows parse a raw packet, exactly as its mDNS client does before the callback."""
    counts = struct.unpack_from("!4H", data, 4)
    # The function expects the counts of the header in host byte order.
    message = ctypes.create_string_buffer(data[:4] + struct.pack("=4H", *counts) + data[12:], len(data))
    records = ctypes.POINTER(mdns._Record)()
    extract = ctypes.WinDLL("dnsapi").DnsExtractRecordsFromMessage_W
    extract.argtypes = ctypes.c_void_p, ctypes.c_ushort, ctypes.c_void_p
    if error := extract(message, len(data), ctypes.byref(records)):
        raise ValueError(error)
    return records


class WindowsSearch:
    """Stands in for the search functions. Record lists are real and are really freed."""

    def __init__(self, *packets, error=0):
        self.packets, self.error = packets, error
        self.started, self.open, self.unfreed = threading.Event(), None, 0

    def answer(self, data):
        self.unfreed += 1
        self.report(windows_records(data))

    def report(self, records=None):
        result = mdns._Result(version=1, status=0 if records else 1223, records=records)
        self.open.callback(self.open.context, None, ctypes.byref(result))

    def DnsStartMulticastQuery(self, request, handle):
        if self.error:
            return self.error
        self.open = request._obj
        worker = threading.Thread(target=lambda: [self.answer(data) for data in self.packets])
        worker.start()
        worker.join()
        self.started.set()
        return 0

    def DnsStopMulticastQuery(self, handle):
        self.report()
        self.stopped, self.open = self.open, None
        return 0

    def DnsFree(self, records, kind):
        mdns_free(records, kind)
        self.unfreed -= 1


mdns_free = mdns.API.DnsFree


class MulticastTests(unittest.IsolatedAsyncioTestCase):
    async def collect(self, *packets, timeout=0.05):
        api = WindowsSearch(*packets)
        with (
            patch.object(mdns, "API", api),
            patch.object(wireless, "local_route", return_value=True),
        ):
            replies = await wireless.browse_remotepairing(timeout=timeout)
            matches = wireless.bonjour_matches(replies, {PHONE: KEY}, LAN, set())
        self.assertIsNone(api.open)
        self.assertEqual(api.unfreed, 0)
        self.assertEqual(mdns._searches, {})
        self.assertEqual(api.stopped.query + ".", wifi_address.SERVICE)
        self.assertEqual((api.stopped.type, api.stopped.options), (bonjour.QTYPE_PTR, 0x8))
        return matches

    def test_structures_match_the_windows_sdk(self):
        self.assertEqual(ctypes.sizeof(mdns._Handle), 544)
        self.assertEqual(ctypes.sizeof(mdns._Request), 64)
        self.assertEqual(ctypes.sizeof(mdns._Result), 32)
        self.assertEqual(mdns._Record.data.offset, 32)
        self.assertEqual(mdns._Result.records.offset, 16)
        fields = ("query", "type", "options", "interface", "callback", "context")
        self.assertEqual([getattr(mdns._Request, name).offset for name in fields], [8, 16, 24, 32, 40, 48])
        self.assertEqual(mdns.FREE_RECORDS, 1)  # DnsFreeRecordList

    async def test_search_never_listens_on_the_mdns_port_itself(self):
        # That brings up the Windows firewall prompt after every update.
        with patch("socket.socket.bind") as listen:
            self.assertEqual(await self.collect(packet()), [(PHONE, HOST, PORT)])
        listen.assert_not_called()

    async def test_cancelling_the_search_stops_it_in_windows(self):
        api = WindowsSearch()
        with patch.object(mdns, "API", api):
            task = asyncio.create_task(wireless.browse_remotepairing(timeout=2.4))
            while not api.started.is_set():
                await asyncio.sleep(0)
            late = api.open
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertIsNone(api.open)
            self.assertEqual(mdns._searches, {})
            # A reply already on its way is freed and dropped.
            api.open = late
            api.answer(packet())
        self.assertEqual(api.unfreed, 0)

    async def test_windows_refusing_the_search_is_an_os_error(self):
        api = WindowsSearch(error=9003)
        with patch.object(mdns, "API", api), self.assertRaises(OSError):
            await wireless.browse_remotepairing(timeout=0.01)
        self.assertEqual(mdns._searches, {})

    async def test_unrelated_and_withdrawn_services_are_ignored(self):
        ignored = [
            packet(ttl=0),
            packet(service="_other._tcp.local."),
            packet(key=b"B" * 16),
            packet(txt_name="other." + wifi_address.SERVICE),
            packet(target="other.local."),
        ]
        self.assertEqual(await self.collect(*ignored), [])
        self.assertEqual(await self.collect(*ignored, packet(), packet()), [(PHONE, HOST, PORT)])

    async def test_busy_network_cannot_extend_discovery_or_flood_it(self):
        with patch.object(wireless, "MDNS_REPLY_LIMIT", 34):
            matches = await self.collect(*([packet()] * 34), packet(ip=NEW), timeout=60)
        self.assertEqual(matches, [(PHONE, HOST, PORT)])
        with patch.object(mdns, "RECORD_LIMIT", 3):  # The address is the fourth record.
            self.assertEqual(await self.collect(packet()), [])

    async def test_search_ends_as_soon_as_every_phone_has_answered(self):
        api = WindowsSearch(packet(key=b"C" * 16), packet(), packet(ip=NEW))
        with patch.object(mdns, "API", api), patch.object(wireless, "local_route", return_value=True):

            async def search(keys, *packets):
                api.packets = packets
                window = wireless._discovery_window(keys, LAN, {}, set(), 0.4, listing=True)
                started = asyncio.get_running_loop().time()
                found = [match async for match in window]
                return found, asyncio.get_running_loop().time() - started

            found, seconds = await search({PHONE: KEY}, packet(key=b"C" * 16), packet())
            self.assertEqual(found, [(PHONE, HOST, PORT)])
            self.assertLess(seconds, 0.3)
            # Another phone is still missing, or only the fallback address has arrived.
            # Each reply is checked once, however many arrive.
            with patch.object(wireless, "validate_auth_tag", return_value=False) as checks:
                self.assertEqual((await search({PHONE: KEY}, *[packet()] * 40))[0], [])
            self.assertEqual(checks.call_count, 80)
            for keys, *packets in (
                ({PHONE: KEY, OTHER: b"B" * 16}, packet()),
                ({PHONE: KEY}, packet(ip="fd00::3")),
            ):
                found, seconds = await search(keys, *packets)
                self.assertEqual(len(found), 1)
                self.assertGreater(seconds, 0.3)
        self.assertEqual(api.unfreed, 0)

    async def test_records_of_different_replies_are_never_joined(self):
        raw = packet()
        offset = 12
        for _ in range(3):
            _, offset = bonjour.parse_rr(raw, offset)
        service = TX + struct.pack("!5H", 0x8400, 0, 3, 0, 0) + raw[12:offset]
        address = TX + struct.pack("!5H", 0x8400, 0, 1, 0, 0) + raw[offset:]
        self.assertEqual(await self.collect(service, address), [])
        self.assertEqual(await self.collect(address, service, raw), [(PHONE, HOST, PORT)])

    async def test_ipv4_comes_first_and_ipv6_is_used_only_without_it(self):
        both = packet(ip="fd00::3", extra=(HOST,))
        self.assertEqual(await self.collect(both), [(PHONE, HOST, PORT)])
        matches = await self.collect(
            packet(ip="fd00::10"), packet(ip="fd00::5"), packet(), packet(ip="192.168.22.5")
        )
        self.assertEqual([ip for _, ip, _ in matches], ["192.168.22.5", HOST, "fd00::5", "fd00::10"])


class ConnectTests(unittest.IsolatedAsyncioTestCase):
    """One click on Wi-Fi connect, with a phone that does not answer every time."""

    def setUp(self):
        self.routes = self.enterContext(patch.dict(wireless._last_routes, clear=True))
        self.enterContext(patch.object(wireless, "lan_interfaces", return_value=LAN))
        self.enterContext(patch.object(wireless, "local_route", return_value=True))
        self.enterContext(patch.object(wireless, "selected_phone", return_value="sample"))
        self.enterContext(patch.object(wireless, "record_key", return_value=KEY))
        self.enterContext(patch.object(wireless, "RETRY_PAUSE", 0.01))
        self.enterContext(patch.object(wireless, "SEARCH_PAUSE", 0.01))
        self.enterContext(patch.object(wifi_address, "read", return_value=""))
        self.browser = self.enterContext(patch.object(wireless, "browse_remotepairing"))
        self.browser.side_effect = self.search
        self.answers = [answer(HOST)]
        self.searching = 0
        self.tunnel = self.enterContext(patch("pymobiledevice3.remote.userspace_tunnel.UserspaceRsdTunnel"))
        self.tunnel.side_effect = self.open
        self.tried, self.closed = [], []
        self.results = []

    async def search(self, **kw):
        self.searching += 1
        try:
            await asyncio.sleep(0)
            if not self.answers:
                await asyncio.sleep(0.02)
            return self.answers
        finally:
            self.searching -= 1

    def open(self, **options):
        address = options["provider_factory"].args[2]
        self.tried.append(address)
        result = self.results.pop(0) if self.results else None
        rsd = AsyncMock(udid="sample", product_type="iPhone17,1", product_version="27.1")
        rsd.peer_info = {"Services": {wireless.DisplayService.SERVICE_NAME: {}}}
        rsd.get_developer_mode_status.return_value = True
        conn = AsyncMock()
        conn.aopen.return_value = rsd
        conn.aclose.side_effect = lambda: self.closed.append(address)
        if callable(result):
            result(conn, rsd)
        else:
            conn.aopen.side_effect = result
        return conn

    async def connect(self, limit=2):
        with patch.object(wireless, "CONNECT_LIMIT", limit):
            async with asyncio.timeout(5), wireless.connect(PHONE) as rsd:
                self.assertEqual(self.searching, 0)
                return rsd

    async def test_the_same_address_is_tried_again_after_a_lost_attempt(self):
        def lost_after_opening(conn, rsd):
            rsd.get_developer_mode_status.side_effect = TimeoutError

        self.results = [
            ConnectionResetError(),
            TimeoutError(),
            asyncio.IncompleteReadError(b"", 9),
            lost_after_opening,
        ]
        await self.connect()
        self.assertEqual(self.tried, [(HOST, PORT)] * 5)
        self.assertEqual(self.closed, self.tried)

    async def test_a_silent_attempt_ends_and_the_next_one_connects(self):
        def silent(conn, rsd):
            conn.aopen.side_effect = asyncio.Event().wait

        self.results = [silent]
        with patch.object(wireless, "OPEN_LIMIT", 0.05):
            await self.connect()
        self.assertEqual(self.tried, [(HOST, PORT)] * 2)

    async def test_the_listed_route_is_used_without_waiting_for_another_search(self):
        with (
            patch.object(wireless, "registered_phones", return_value={PHONE}),
            patch.object(wireless, "matching_records", return_value={PHONE: "sample"}),
        ):
            _, ips, _ = await wireless.wifi_listing()
        self.assertEqual(ips, {PHONE: HOST})
        self.browser.side_effect = OSError
        await self.connect()
        self.assertEqual(self.tried, [(HOST, PORT)])

    async def test_a_new_address_replaces_the_remembered_one(self):
        self.routes[PHONE] = HOST, PORT
        self.answers = [answer(NEW)]
        self.results = [TimeoutError(), TimeoutError(), TimeoutError()]
        await self.connect()
        self.assertEqual(self.tried, [(HOST, PORT)] + [(NEW, PORT)] * 3)
        self.assertEqual(self.routes[PHONE], (NEW, PORT))

    async def test_an_address_that_fails_the_signature_check_is_tried_once(self):
        self.routes[PHONE] = HOST, PORT
        self.answers = [answer(NEW)]
        self.results = [wifi_trust.UnverifiedPeer("other device")]
        await self.connect()
        self.assertEqual(self.tried, [(HOST, PORT), (NEW, PORT)])
        self.tried.clear()
        self.results = [wifi_trust.UnverifiedPeer("other device")] * 9
        with patch.object(wireless, "REFUSED_LIMIT", 0.1), self.assertRaises(NotReady) as refused:
            await self.connect(limit=60)
        self.assertEqual(refused.exception.code, Code.IDENTITY)
        self.assertEqual(self.tried, [(NEW, PORT)])

    async def test_another_device_at_the_old_address_does_not_blame_a_missing_phone(self):
        self.routes[PHONE] = HOST, PORT
        self.answers, self.results = [], [wifi_trust.UnverifiedPeer("other device")]
        with patch.object(wireless, "REFUSED_LIMIT", 0.05), self.assertRaises(LinkLost) as lost:
            await self.connect(limit=0.3)
        self.assertEqual(str(lost.exception), wireless.NO_ROUTE)
        self.assertEqual(self.tried, [(HOST, PORT)])

    async def test_a_faster_dead_address_does_not_hide_the_working_one(self):
        async def search(*, timeout, enough):
            # The working address answers only once.
            replies.append([answer(HOST)] if replies else [answer(HOST), answer(NEW)])
            return replies[-1][:1] if enough and enough(replies[-1][:1]) else replies[-1]

        for failure in (
            ConnectionResetError(),
            wifi_trust.UnverifiedPeer("other device"),
            UserDeniedPairingError(),
        ):
            replies = []
            self.browser.side_effect = search
            self.results = [failure]
            self.tried.clear()
            self.routes.clear()
            with self.subTest(failure=failure):
                with patch.object(wireless, "RETRY_PAUSE", 0.1):
                    await self.connect()
                self.assertEqual(self.tried, [(HOST, PORT), (NEW, PORT)])

    async def test_a_refused_address_does_not_hide_the_remembered_one(self):
        self.routes[PHONE] = HOST, PORT
        self.answers = [answer(NEW)]
        self.results = [TimeoutError(), wifi_trust.UnverifiedPeer("copied advertisement"), None]
        await self.connect()
        self.assertEqual(self.tried, [(HOST, PORT), (NEW, PORT), (HOST, PORT)])

    async def test_a_recognized_phone_is_not_reported_as_another_device(self):
        def lost_after_opening(conn, rsd):
            rsd.get_developer_mode_status.side_effect = TimeoutError

        self.answers = [answer(HOST), answer(NEW)]
        self.results = [wifi_trust.UnverifiedPeer("other device")] + [lost_after_opening] * 99
        with self.assertRaises(LinkLost):
            await self.connect(limit=0.1)
        self.assertEqual(self.tried.count((HOST, PORT)), 1)

    async def test_a_busy_event_loop_cannot_start_anything_after_the_limit(self):
        self.routes[PHONE] = HOST, PORT
        self.answers, self.results = [], [ConnectionResetError()] * 9
        loop = asyncio.get_running_loop()
        loop.call_later(0.05, time.sleep, 0.3)
        with patch.object(wireless, "RETRY_PAUSE", 0.1), self.assertRaises(LinkLost):
            await self.connect(limit=0.2)
        self.assertEqual(self.tried, [(HOST, PORT)])

    async def test_no_attempt_starts_after_the_limit(self):
        self.results = [ConnectionResetError()] * 9
        with patch.object(wireless, "RETRY_PAUSE", 0.15), self.assertRaises(LinkLost):
            await self.connect(limit=0.2)
        self.assertEqual(len(self.tried), 2)

    async def test_an_answer_that_cannot_change_is_not_repeated(self):
        def without_lockdown(conn, rsd):
            rsd.get_developer_mode_status.side_effect = InvalidServiceError("missing", "example", "27.1")

        self.results = [without_lockdown]
        with self.assertRaises(InvalidServiceError):
            await self.connect()
        self.assertEqual((len(self.tried), len(self.closed)), (1, 1))

    async def test_a_missing_phone_ends_the_attempt_at_the_limit(self):
        for known in ({}, {PHONE: (HOST, PORT)}):
            self.routes.update(known)
            self.answers, self.results = [], [ConnectionRefusedError()] * 999
            started = asyncio.get_running_loop().time()
            with self.subTest(known=known), self.assertRaises(LinkLost) as lost:
                await self.connect(limit=0.2)
            self.assertEqual(str(lost.exception), wireless.NO_ROUTE)
            self.assertGreaterEqual(asyncio.get_running_loop().time() - started, 0.18)
            self.assertEqual(bool(self.tried), bool(known))
        self.assertEqual(self.searching, 0)

    async def test_many_answers_cannot_crowd_out_an_address(self):
        self.answers = [answer(f"192.168.22.{n}") for n in range(100, 140)]
        self.results = [ConnectionRefusedError()] * 6
        await self.connect()
        self.assertEqual(len(set(self.tried)), wireless.ROUTE_LIMIT)

    async def test_cancelling_stops_the_search_and_the_open_attempt(self):
        def silent(conn, rsd):
            conn.aopen.side_effect = asyncio.Event().wait

        for answers in ([], [answer(HOST)]):
            self.answers, self.results = answers, [silent]
            self.tried.clear()
            self.closed.clear()
            task = asyncio.create_task(self.connect(limit=60))
            await asyncio.sleep(0.05)
            task.cancel()
            with self.subTest(answers=len(answers)), self.assertRaises(asyncio.CancelledError):
                await task
            self.assertEqual((self.searching, len(self.closed)), (0, len(answers)))

    async def test_no_network_is_reported_at_once(self):
        with patch.object(wireless, "lan_interfaces", return_value={}), self.assertRaises(NotReady) as none:
            await self.connect(limit=60)
        self.assertEqual(str(none.exception), wireless.LAN_REQUIRED)
        self.browser.assert_not_called()


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.saved = {}
        self.enterContext(patch.dict(wireless._last_routes, clear=True))
        self.enterContext(patch.object(wifi_address, "read", side_effect=lambda d: self.saved.get(d, "")))
        self.write = self.enterContext(patch.object(wifi_address, "save"))
        self.enterContext(patch.object(wireless, "lan_interfaces", return_value=LAN))
        self.enterContext(patch.object(wireless, "local_route", return_value=True))
        self.browser = self.enterContext(patch.object(wireless, "browse_remotepairing", return_value=[]))

    async def test_picker_can_find_a_new_address_without_writing_or_opening_a_tunnel(self):
        self.saved[PHONE] = HOST
        self.browser.return_value = [answer(NEW)]
        with (
            patch.object(wireless, "usb_listing", return_value=({}, None)),
            patch.object(wireless, "registered_phones", return_value={PHONE}),
            patch.object(wireless, "allowed_phones", return_value={PHONE}),
            patch.object(wireless, "matching_records", return_value={PHONE: "sample"}),
            patch.object(wireless, "record_key", return_value=KEY),
            patch.object(wifi_address, "resolve", return_value=None) as direct,
            patch("pymobiledevice3.remote.userspace_tunnel.UserspaceRsdTunnel") as tunnel,
            patch.object(wireless, "remember") as remember,
        ):
            phones, hint, _ = await wireless.discover()
        self.assertEqual(phones, [wireless.Phone(PHONE, wifi=True, ip=NEW)])
        self.assertEqual(hint, "")
        direct.assert_awaited_once_with(PHONE, HOST, KEY, LAN)
        self.write.assert_not_called()
        remember.assert_not_called()
        tunnel.assert_not_called()

    async def test_single_unicast_query_has_no_identifier_or_key(self):
        loop = asyncio.get_running_loop()
        with (
            patch.object(wifi_address, "local_source", return_value=PC),
            patch.object(wifi_address, "socket", fake_network()) as net,
            patch.object(wifi_address.secrets, "randbelow", return_value=int.from_bytes(TX, "big") - 1),
            patch.object(loop, "sock_connect") as connect,
            patch.object(loop, "sock_sendall") as send,
            patch.object(loop, "sock_recv", side_effect=[packet(key=b"B" * 16), packet()]),
        ):
            found = await wifi_address.resolve(PHONE, HOST, KEY, LAN)
            sock = net.socket.return_value.__enter__.return_value
            sock.bind.assert_called_once_with((PC, 0))
            sock.setsockopt.assert_called_once_with(socket.IPPROTO_IP, socket.IP_TTL, 1)
            connect.assert_awaited_once_with(sock, (HOST, bonjour.MDNS_PORT))
            query = bonjour.build_query(wifi_address.SERVICE, bonjour.QTYPE_PTR)
            send.assert_awaited_once_with(sock, TX + query[2:])
            self.assertEqual(found, (PHONE, HOST, PORT))
            net.socket.return_value.__exit__.assert_called_once()

    async def test_timeout_closes_socket_and_leaves_selection_unchanged(self):
        loop = asyncio.get_running_loop()

        async def wait(*args):
            await asyncio.Event().wait()

        with (
            patch.object(wifi_address, "local_source", return_value=PC),
            patch.object(wifi_address, "TIMEOUT", 0.02),
            patch.object(wifi_address, "socket", fake_network()) as net,
            patch.object(loop, "sock_connect"),
            patch.object(loop, "sock_sendall"),
            patch.object(loop, "sock_recv", side_effect=wait),
        ):
            self.assertIsNone(await wifi_address.resolve(PHONE, HOST, KEY, LAN))
            net.socket.return_value.__exit__.assert_called_once()
        self.write.assert_not_called()

    async def test_unpaired_and_unselected_devices_never_get_queried(self):
        self.saved[OTHER] = HOST
        with patch.object(wifi_address, "resolve") as direct:
            self.assertEqual([result async for result in wireless.endpoints({})], [])
            self.browser.assert_not_awaited()
            self.assertEqual([result async for result in wireless.endpoints({PHONE: KEY})], [])
            direct.assert_not_awaited()

    async def test_quick_direct_answer_cancels_pending_multicast(self):
        self.saved[PHONE] = HOST
        began, stopped = asyncio.Event(), asyncio.Event()

        async def pending(**kw):
            began.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        async def fast(*args):
            await began.wait()
            return PHONE, HOST, PORT

        self.browser.side_effect = pending
        with patch.object(wifi_address, "resolve", side_effect=fast):
            async with asyncio.timeout(1):
                found = [p async for p in wireless.endpoints({PHONE: KEY}, listing=True)]
            self.assertEqual(found, [(PHONE, HOST, PORT)])
            self.assertTrue(stopped.is_set())
        self.write.assert_not_called()

    async def test_abort_on_first_result_drains_pending_lookups(self):
        self.saved.update({PHONE: HOST, OTHER: NEW})
        stopped = asyncio.Event()

        async def direct(d, *args):
            if d == OTHER:
                try:
                    await asyncio.Event().wait()
                finally:
                    stopped.set()
            return PHONE, HOST, PORT

        with patch.object(wifi_address, "resolve", side_effect=direct):
            async with contextlib.aclosing(wireless.endpoints({PHONE: KEY, OTHER: b"B" * 16})) as stream:
                self.assertEqual(await anext(stream), (PHONE, HOST, PORT))
            self.assertTrue(stopped.is_set())

    async def test_changed_address_falls_back_without_trusting_or_saving_the_advertisement(self):
        self.saved[PHONE] = HOST
        self.browser.return_value = [answer(HOST, b"B" * 16), answer(NEW)]
        with patch.object(wifi_address, "resolve", return_value=None) as direct:
            found = [p async for p in wireless.endpoints({PHONE: KEY}, listing=True)]
            direct.assert_awaited_once_with(PHONE, HOST, KEY, LAN)
            self.assertEqual(found, [(PHONE, NEW, PORT)])
        self.write.assert_not_called()

    async def test_one_quick_result_does_not_cut_short_the_other_registered_phone(self):
        second_key = b"B" * 16
        self.saved.update({PHONE: HOST, OTHER: NEW})
        self.browser.side_effect = [[], [], [answer(NEW, second_key)]]

        async def direct(digest, *args):
            return (PHONE, HOST, PORT) if digest == PHONE else None

        with patch.object(wifi_address, "resolve", side_effect=direct) as resolve:
            found = [p async for p in wireless.endpoints({PHONE: KEY, OTHER: second_key}, listing=True)]
        self.assertEqual(found, [(PHONE, HOST, PORT), (OTHER, NEW, PORT)])
        attempts = [call.args[0] for call in resolve.await_args_list]
        self.assertEqual(attempts.count(PHONE), 1)
        self.assertEqual(attempts.count(OTHER), 3)
        self.write.assert_not_called()

    async def test_both_paths_may_miss_once_or_reply_for_the_same_phone(self):
        self.saved[PHONE] = HOST
        self.browser.side_effect = [[], [answer(HOST), answer(NEW, b"B" * 16)]]
        with patch.object(wifi_address, "resolve", side_effect=[None, (PHONE, HOST, PORT)]) as direct:
            found = [p async for p in wireless.endpoints({PHONE: KEY, OTHER: b"B" * 16}, listing=True)]
            self.assertEqual(direct.await_count, 2)
            self.assertEqual(found, [(PHONE, HOST, PORT), (OTHER, NEW, PORT)])
        self.write.assert_not_called()

    async def test_no_response_never_offers_a_cached_route(self):
        self.saved[PHONE] = HOST
        self.browser.side_effect = OSError()
        with (
            patch.object(wifi_address, "resolve", return_value=None) as direct,
            patch.object(wireless, "registered_phones", return_value={PHONE}),
            patch.object(wireless, "matching_records", return_value={PHONE: "sample"}),
            patch.object(wireless, "record_key", return_value=KEY),
        ):
            _, ips, _ = await wireless.wifi_listing()
            self.assertEqual(ips, {})
            self.assertGreaterEqual(direct.await_count, 2)
            self.assertLessEqual(direct.await_count, 3)
        self.write.assert_not_called()

    async def test_remember_changed_ip_only_after_matching_tunnel_and_only_for_opted_in_phone(self):
        async def candidates(serial, *_args, **_options):
            yield NEW, PORT

        with (
            patch.object(wireless, "registered_phones", return_value={PHONE}),
            patch.object(wireless, "selected_phone", return_value="sample"),
            patch.object(wireless, "addresses", candidates),
            patch("pymobiledevice3.remote.userspace_tunnel.UserspaceRsdTunnel") as make,
            patch.object(wifi_address, "local_source", return_value=PC),
        ):
            conn = AsyncMock()
            make.return_value = conn
            rsd = conn.aopen.return_value
            rsd.udid, rsd.product_type, rsd.product_version = "sample", "iPhone17,1", "27.1"
            rsd.get_developer_mode_status.return_value = True
            rsd.peer_info = {"Services": {wireless.DisplayService.SERVICE_NAME: {}}}
            async with wireless.connect(PHONE):
                self.write.assert_not_called()
            self.saved[PHONE] = HOST
            rsd.udid = "wrong"
            with self.assertRaises(NotReady):
                async with wireless.connect(PHONE):
                    self.fail("Connected to a different phone")
            self.write.assert_not_called()
            rsd.udid = "sample"
            async with wireless.connect(PHONE):
                self.write.assert_called_once_with(PHONE, NEW)
            self.assertFalse(make.call_args.kwargs["autopair"])

    async def test_verify_only_with_selected_key_and_active_local_route(self):
        with (
            patch.object(wireless, "selected_phone", return_value="sample") as select,
            patch.object(wireless, "record_key", return_value=KEY),
            patch.object(wifi_address, "local_source", return_value=None) as route,
            patch.object(wifi_address, "resolve", return_value=None) as direct,
            patch("pymobiledevice3.remote.userspace_tunnel.UserspaceRsdTunnel") as tunnel,
        ):
            for value in ("example.com", "127.0.0.1", NEW):
                with self.assertRaises(NotReady):
                    await wireless.verify_address(PHONE, value)
            direct.assert_not_awaited()
            route.return_value = PC
            with self.assertRaises(NotReady):
                await wireless.verify_address(PHONE, HOST)
            self.assertEqual(direct.await_count, 2)
            direct.return_value = (PHONE, HOST, PORT)
            await wireless.verify_address(PHONE, HOST)
            select.assert_called_with(PHONE)
            direct.assert_awaited_with(PHONE, HOST, KEY, LAN)
            tunnel.assert_not_called()
            self.write.assert_not_called()

    async def test_switch_during_the_final_registration_check_cannot_save_the_old_address(self):
        engine = Engine()
        engine.change(True, "address", PHONE, address=HOST)

        def register_check():
            engine.change(True, "wifi", OTHER)
            return {PHONE, OTHER}

        with (
            patch.object(wireless, "verify_address"),
            patch.object(wireless, "registered_phones", side_effect=register_check),
        ):
            await engine.session(engine.generation)
        self.assertEqual(engine.target, OTHER)
        self.write.assert_not_called()
        self.assertFalse(engine.reason)

    async def test_engine_does_not_pair_or_share_and_ignores_a_cancelled_save(self):
        engine = Engine()
        with (
            patch.object(wireless, "registered_phones", return_value={PHONE}),
            patch.object(wireless, "verify_address") as verify,
            patch.object(wireless, "register") as pair,
            patch.object(wireless, "connect") as connect,
            patch.object(engine, "stream") as media,
        ):
            for value in (HOST, ""):
                engine.change(True, "address", PHONE, address=value)
                await engine.session(engine.generation)
                self.write.assert_called_once_with(PHONE, value)
                self.write.reset_mock()
            engine.change(True, "address", PHONE, address=HOST)
            verify.side_effect = lambda *args, **kwargs: engine.change(False)
            await engine.session(engine.generation)
            self.write.assert_not_called()
            with self.assertRaises(NotReady):
                wireless.save_address(OTHER, HOST)
            self.write.assert_not_called()
            pair.assert_not_called()
            connect.assert_not_called()
            media.assert_not_called()


class PickerTests(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.read = self.enterContext(patch.object(wifi_address, "read", return_value=""))
        self.open_window((364, 690))
        self.phone = wireless.Phone(PHONE, "Example", wifi=True)
        self.window.picker.show_phones(0, [self.phone], "")

    def test_offline_menu_verifies_selected_phone_without_starting_stream(self):
        menu = self.window.make_menu()
        manage = menu.actions()[0].menu()
        action = manage.actions()[0]
        self.assertEqual(action.text(), "IP 주소로 찾기…")
        self.assertFalse(self.window.picker.wifi_btn.isVisible())

        def check(dialog):
            self.assertFalse(dialog.approve.isEnabled())
            dialog.address.setText("example.com")
            self.assertFalse(dialog.approve.isEnabled())
            dialog.address.setText("  " + HOST + "  ")
            self.assertTrue(dialog.approve.isEnabled())
            return desk.QDialog.DialogCode.Accepted

        with patch.object(desk.DeskDialog, "exec", check):
            action.trigger()
        self.assertEqual(
            (self.engine.transport, self.engine.target, self.engine.address), ("address", PHONE, HOST)
        )
        self.assertFalse(self.engine.running)
        menu.deleteLater()

    def test_clear_address_only_after_explicit_approval(self):
        self.read.return_value = HOST

        def clear(dialog):
            self.assertEqual(dialog.address.text(), HOST)
            self.assertEqual(dialog.approve.text(), "저장")
            self.assertFalse(dialog.approve.property("destructive"))
            dialog.address.clear()
            self.assertTrue(dialog.approve.isEnabled())
            self.assertFalse(dialog.approve.isDefault())
            self.assertEqual(dialog.approve.text(), "주소 삭제")
            self.assertTrue(dialog.approve.property("destructive"))
            dialog.address.setText(HOST)
            self.assertFalse(dialog.approve.property("destructive"))
            self.assertEqual(dialog.approve.text(), "저장")
            dialog.address.clear()
            return desk.QDialog.DialogCode.Accepted

        with patch.object(desk.DeskDialog, "exec", return_value=desk.QDialog.DialogCode.Rejected):
            self.window.picker.edit_address()
        self.assertFalse(self.engine.enabled)
        with patch.object(desk.DeskDialog, "exec", clear):
            self.window.picker.edit_address()
        self.assertEqual((self.engine.transport, self.engine.address), ("address", ""))

    def test_changed_selection_during_dialog_cannot_overwrite_either_phone(self):
        def switch(dialog):
            dialog.address.setText(HOST)
            self.window.picker.show_phones(0, [wireless.Phone(OTHER, "Example 2", wifi=True)], "")
            self.window.picker.phones.setCurrentRow(0)
            return desk.QDialog.DialogCode.Accepted

        with patch.object(desk.DeskDialog, "exec", switch):
            self.window.picker.edit_address()
        self.assertFalse(self.engine.enabled)

    def test_lock_during_dialog_cancels_address_verification(self):
        def lock(dialog):
            dialog.address.setText(HOST)
            self.window.revoke_session()
            return desk.QDialog.DialogCode.Accepted

        with patch.object(desk.DeskDialog, "exec", lock):
            self.window.picker.edit_address()
        self.assertFalse(self.engine.enabled)
        self.assertFalse(self.window.picker.confirming)

    def test_address_error_survives_an_offline_scan(self):
        self.engine.transport = "address"
        self.window.picker.notice = "이 PC에 Wi-Fi 주소 설정을 저장하지 못했습니다."
        self.window.picker.show_phones(0, [self.phone], wireless.OFFLINE)
        self.assertEqual(self.window.picker.hint_source, "이 PC에 Wi-Fi 주소 설정을 저장하지 못했습니다.")
        self.assertFalse(self.engine.enabled)
