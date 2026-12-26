"""Offline checks for optional per-phone IPv4 discovery. No device or Windows profile access."""

import asyncio
import base64
import contextlib
import ipaddress
import socket
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from pymobiledevice3 import bonjour
from pymobiledevice3.remote.siphash import compute_auth_tag

from iphonedesk.device import wifi_address, wireless
from iphonedesk.device.link import NotReady, device_hash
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
):
    name = "sample." + service
    rr = bonjour._build_rr
    host = ipaddress.ip_address(ip)
    address_type = bonjour.QTYPE_A if host.version == 4 else bonjour.QTYPE_AAAA
    records = [
        rr(service, bonjour.QTYPE_PTR, bonjour.encode_name(name), ttl, False),
        rr(txt_name or name, bonjour.QTYPE_TXT, bonjour._encode_txt(properties(key)), ttl, True),
        rr(name, bonjour.QTYPE_SRV, bonjour._encode_srv(0, 0, port, target), ttl, True),
        rr("phone.local.", address_type, host.packed, ttl, True),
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


class MulticastTests(unittest.IsolatedAsyncioTestCase):
    async def collect(self, *packets):
        transports = [(MagicMock(), MagicMock()), (MagicMock(), MagicMock())]
        queue = SimpleNamespace(get=AsyncMock(side_effect=[*packets, TimeoutError]))
        with (
            patch.object(bonjour, "_open_mdns_sockets", return_value=(transports, queue)),
            patch.object(bonjour, "_send_query_all") as send,
            patch.object(wireless, "local_route", return_value=True),
        ):
            replies = await wireless.browse_remotepairing(timeout=1.2)
            matches = wireless.bonjour_matches(replies, {PHONE: KEY}, LAN, set())
        send.assert_awaited_once_with(
            transports, bonjour.build_query(wifi_address.SERVICE, bonjour.QTYPE_PTR)
        )
        for transport, _ in transports:
            transport.close.assert_called_once_with()
        return matches

    async def test_cancelling_multicast_closes_all_transports(self):
        transports = [(MagicMock(), MagicMock()), (MagicMock(), MagicMock())]
        listening = asyncio.Event()

        async def receive():
            listening.set()
            await asyncio.Future()

        queue = SimpleNamespace(get=receive)
        with (
            patch.object(bonjour, "_open_mdns_sockets", return_value=(transports, queue)),
            patch.object(bonjour, "_send_query_all"),
        ):
            task = asyncio.create_task(wireless.browse_remotepairing(timeout=2.4))
            await asyncio.wait_for(listening.wait(), 1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        for transport, _ in transports:
            transport.close.assert_called_once_with()

    async def test_bad_multicast_packets_do_not_interrupt_discovery(self):
        sender = (HOST, bonjour.MDNS_PORT)
        invalid = [
            (b"short", sender),
            (packet()[:-3], sender),
            (packet()[:14], sender),
            (packet(flags=0), sender),
            (packet(ttl=0), sender),
            (packet(), (HOST, 12345)),
            (packet() + bytes(9000), sender),
        ]
        self.assertEqual(await self.collect(*invalid), [])
        matches = await self.collect(*invalid, (packet(), sender), (packet()[:-2], sender))
        self.assertEqual(matches, [(PHONE, HOST, PORT)])

    async def test_busy_multicast_queue_cannot_extend_discovery_indefinitely(self):
        sender = (HOST, bonjour.MDNS_PORT)
        with patch.object(wireless, "MDNS_PACKET_LIMIT", 34):
            matches = await self.collect(*([(packet(), sender)] * 34), (None, None))
        self.assertEqual(matches, [(PHONE, HOST, PORT)])

    async def test_split_multicast_records_must_share_sender_and_match_source_address(self):
        raw = packet()
        offset = 12
        for _ in range(3):
            _, offset = bonjour.parse_rr(raw, offset)
        service = TX + struct.pack("!5H", 0x8400, 0, 3, 0, 0) + raw[12:offset]
        address = TX + struct.pack("!5H", 0x8400, 0, 1, 0, 0) + raw[offset:]
        sender, other = (HOST, bonjour.MDNS_PORT), (NEW, bonjour.MDNS_PORT)
        self.assertEqual(await self.collect((raw, other)), [])
        self.assertEqual(await self.collect((service, other), (address, sender)), [])
        self.assertEqual(await self.collect((address, sender), (service, sender)), [(PHONE, HOST, PORT)])

    async def test_multicast_prefers_numeric_ipv4_then_ipv6_and_rejects_other_aaaa_targets(self):
        def ipv6(source, address):
            return packet(ip=address), (source, bonjour.MDNS_PORT, 0, 0)

        matches = await self.collect(
            ipv6("fd00::1", "fd00::3"),
            ipv6("fd00::10", "fd00::10"),
            ipv6("fd00::5", "fd00::5"),
            (packet(), (HOST, bonjour.MDNS_PORT)),
            (packet(ip="192.168.22.5"), ("192.168.22.5", bonjour.MDNS_PORT)),
        )
        self.assertEqual([ip for _, ip, _ in matches], ["192.168.22.5", HOST, "fd00::5", "fd00::10"])


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.saved = {}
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
        async def candidates(serial):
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
