"""Wireless onboarding with disposable records, test devices and loopback-only sockets."""

import asyncio
import contextlib
import ipaddress
import socket
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock, patch

from pymobiledevice3 import bonjour, pair_records
from pymobiledevice3.remote import tunnel_service
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QDialog, QLabel, QPushButton

from iphonedesk import connection
from iphonedesk.device import link, pairing, probe, wifi_address, wifi_trust, wireless
from iphonedesk.diagnostics import Scan
from iphonedesk.engine import Engine, status_for
from iphonedesk.ui.widgets import DeskDialog
from tests.fixtures import WindowTestCase

SERIAL = "00000000-0000000000000001"
DIGEST = link.device_hash(SERIAL)
OTHER = link.device_hash("another")
SOURCE = "192.168.1.10"
CODE = "001234"


def mock_phone():
    info = pairing.PairableHostInfo(name="Test PC", identifier="D872AAAB-2A4F-487C-9A81-56D114C24C14")
    host = pairing._Host(Mock(), Mock(), info)
    host.peer_key = bytes(range(32))
    host.peer_device = tunnel_service.PeerDeviceInfo(
        account_id="untrusted",
        alt_irk=bytes(range(16)),
        model="iPhone17,1",
        name="Example\nPhone",
        udid=SERIAL,
    )
    return host


def isolated_records(case):
    directory = Path(case.enterContext(TemporaryDirectory()))
    case.enterContext(
        patch.object(tunnel_service, "create_pairing_records_cache_folder", return_value=directory)
    )
    case.enterContext(patch.object(pair_records, "get_home_folder", return_value=directory))
    case.enterContext(patch.object(wireless, "WIFI_TARGET", directory / "wifi.sha256"))
    case.enterContext(patch.object(link, "TARGET", directory / "device.sha256"))
    case.enterContext(patch.object(link, "PIN_REQUIRED", False))
    return directory


class RegistrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.directory = isolated_records(self)
        self.enterContext(patch.object(pairing, "sources", return_value=[SOURCE]))
        self.host = mock_phone()
        self.receive = self.enterContext(patch.object(pairing, "_receive", return_value=self.host))
        self.confirm = AsyncMock()
        self.notify = Mock()
        self.check = Mock()

    async def register(self):
        return await pairing.register(
            SOURCE, self.notify, self.confirm, check=self.check, commit=lambda keep: keep()
        )

    async def test_register_adds_exact_phone_to_existing_lists_after_review_without_usb_or_media(self):
        link.remember(link.TARGET, OTHER)
        link.remember(wireless.WIFI_TARGET, OTHER, wifi=True)

        async def review(name):
            self.assertEqual(name, "Example Phone")
            self.assertFalse(self.host.pair_record_path.exists())
            self.assertEqual(wireless.registered_phones(), {OTHER})

        self.confirm.side_effect = review
        with (
            patch.object(wireless, "create_using_usbmux") as usb,
            patch("pymobiledevice3.remote.userspace_tunnel.UserspaceRsdTunnel") as tunnel,
            patch.object(wireless, "save_address") as address,
        ):
            self.assertEqual(await self.register(), (DIGEST, "Example Phone"))
        self.confirm.assert_awaited_once()
        self.assertEqual(wireless.registered_phones(), {DIGEST, OTHER})
        self.assertEqual(link.allowed_phones(), {DIGEST, OTHER})
        self.assertEqual(wireless.selected_phone(DIGEST), SERIAL)
        self.assertEqual(wireless.record_key(SERIAL), self.host.peer_device.alt_irk)
        self.assertNotIn(SERIAL, wireless.WIFI_TARGET.read_text(encoding="ascii"))
        self.assertFalse(list(self.directory.glob(".pair-*")))
        usb.assert_not_called()
        tunnel.assert_not_called()
        address.assert_not_called()

    async def test_unrestricted_profile_stays_unrestricted_and_old_records_are_preserved(self):
        await self.register()
        self.assertIsNone(link.allowed_phones())
        record = self.host.pair_record_path
        before = record.read_bytes()
        self.receive.return_value = mock_phone()
        with self.assertRaisesRegex(link.NotReady, "기존 페어링"):
            await self.register()
        self.confirm.assert_awaited_once()
        self.assertEqual(record.read_bytes(), before)
        self.assertEqual(wireless.registered_phones(), {DIGEST})

    async def test_record_appearing_during_publish_is_preserved_and_staging_is_removed(self):
        record = self.host.pair_record_path

        def competing_save(staging, destination):
            self.assertEqual(destination, record)
            self.assertEqual(staging.parent, self.directory)
            self.assertIs(type(staging.parent), type(self.directory))
            self.assertGreater(staging.stat().st_size, 0)
            record.write_bytes(b"other process")
            raise FileExistsError

        with (
            patch.object(pairing.os, "link", competing_save),
            self.assertRaisesRegex(link.NotReady, "기존 페어링"),
        ):
            await self.register()
        self.assertEqual(record.read_bytes(), b"other process")
        self.assertEqual(list(self.directory.iterdir()), [record])
        self.assertFalse(wireless.registered_phones())

    async def test_missing_or_invalid_phone_identity_cannot_become_a_record_name(self):
        for udid, model in (("", "iPhone17,1"), ("../other", "iPhone17,1"), (SERIAL, "iPad15,1")):
            self.host.peer_device.udid, self.host.peer_device.model = udid, model
            with self.assertRaisesRegex(link.NotReady, "기기 정보"):
                await self.register()
        self.confirm.assert_not_awaited()
        self.assertFalse(list(self.directory.iterdir()))

    async def test_missing_allowlist_bad_profile_and_changed_network_fail_before_listening(self):
        with patch.object(link, "PIN_REQUIRED", True), self.assertRaises(link.NotReady):
            await self.register()
        with patch.object(pairing, "sources", return_value=[]), self.assertRaises(link.NotReady):
            await self.register()
        wireless.WIFI_TARGET.write_text("invalid", encoding="ascii")
        with self.assertRaises(link.NotReady):
            await self.register()
        self.receive.assert_not_awaited()

    async def test_cancel_after_phone_approval_does_not_save_or_mark_a_phone(self):
        async def decline(name):
            raise asyncio.CancelledError

        self.confirm.side_effect = decline
        with self.assertRaises(asyncio.CancelledError):
            await self.register()
        self.assertFalse(list(self.directory.iterdir()))

    async def test_losing_the_selected_address_during_review_never_uses_another_adapter(self):
        with (
            patch.object(pairing, "sources", side_effect=[[SOURCE, "10.0.0.2"], ["10.0.0.2"]]),
            self.assertRaisesRegex(link.NotReady, "IPv4"),
        ):
            await self.register()
        self.confirm.assert_awaited_once()
        self.assertFalse(list(self.directory.iterdir()))

    async def test_cancel_at_commit_restores_the_profile_but_a_later_cancel_keeps_the_receipt(self):
        engine = Engine()
        engine.auto_reconnect = True
        self.enterContext(patch.object(engine, "review_pairing"))
        paired = Mock()
        engine.paired.connect(paired)
        publish = self.host.publish

        def cancel_before_commit(digest, check, commit):
            def revoke(keep):
                engine.change(False)
                commit(keep)

            publish(digest, check, revoke)

        def cancel_after_commit(digest, check, commit):
            publish(digest, check, commit)
            engine.change(False)

        for cancel, saved in ((cancel_before_commit, False), (cancel_after_commit, True)):
            with self.subTest(saved=saved), patch.object(self.host, "publish", cancel):
                engine.change(True, "pair", address=SOURCE)
                await engine._run_session(engine.generation)
                self.assertEqual(self.host.pair_record_path.exists(), saved)
                self.assertEqual(wireless.registered_phones(), {DIGEST} if saved else set())
                self.assertEqual(engine.take_late_pairing_notice(), saved)
                self.assertFalse(engine.take_late_pairing_notice())
                self.assertIn(
                    "pair / register / " + ("ok" if saved else "cancelled"), engine.connection_report()
                )
                self.assertFalse(engine.enabled)
                self.assertEqual(engine.retry, 0)
                self.assertFalse(list(self.directory.glob(".pair-*")))
                paired.assert_not_called()

    async def test_timeout_with_reconnect_enabled_never_reopens_setup(self):
        engine = Engine()
        engine.auto_reconnect = True
        engine.change(True, "pair", address=SOURCE)
        self.receive.side_effect = TimeoutError
        await engine._run_session(engine.generation)
        self.receive.assert_awaited_once()
        self.assertIn("pair / register / timeout", engine.connection_report())
        self.assertFalse(engine.enabled)
        self.assertEqual(engine.retry, 0)
        self.assertFalse(list(self.directory.iterdir()))

    async def test_interruption_restores_only_additions_and_never_deletes_an_existing_pairing(self):
        link.remember(link.TARGET, OTHER)
        link.remember(wireless.WIFI_TARGET, OTHER, wifi=True)
        later = link.device_hash("another phone registered later")
        # Simulate a process exit after both selectors were written, before commit.
        original = self.host.pair_record_path
        original.write_bytes(b"library-owned record")
        pairing._begin_registration(DIGEST, {OTHER})
        journal = wireless.WIFI_TARGET.with_suffix(".pending")
        pending = journal.read_text(encoding="ascii")
        self.assertIn(DIGEST, pending)
        self.assertNotIn(SERIAL, pending)
        self.assertNotIn("Example", pending)
        link.write_hashes(wireless.WIFI_TARGET, {OTHER, DIGEST, later}, wifi=True)
        link.write_hashes(link.TARGET, {OTHER, DIGEST, later})
        self.assertTrue(pairing.recover_interrupted())
        self.assertEqual(link.allowed_phones(), {OTHER, later})
        self.assertEqual(wireless.registered_phones(), {OTHER, later})
        self.assertEqual(original.read_bytes(), b"library-owned record")
        self.assertFalse(journal.exists())
        self.assertFalse(pairing.recover_interrupted())

    async def test_partial_registration_preserves_prior_approval_and_recovery_is_repeatable(self):
        link.remember(link.TARGET, DIGEST)
        link.remember(wireless.WIFI_TARGET, OTHER, wifi=True)
        pairing._begin_registration(DIGEST, {DIGEST})
        link.remember(wireless.WIFI_TARGET, DIGEST, wifi=True)
        with (
            patch.object(link, "write_hashes", side_effect=PermissionError),
            self.assertRaises(link.NotReady),
        ):
            pairing.recover_interrupted()
        self.assertTrue(pairing.recover_interrupted())
        self.assertEqual(link.allowed_phones(), {DIGEST})
        self.assertEqual(link.read_hashes(wireless.WIFI_TARGET, wifi=True), {OTHER})
        # An existing Wi-Fi selector must not be removed when only USB authorization was new.
        pairing._begin_registration(OTHER, {DIGEST})
        link.remember(link.TARGET, OTHER)
        self.assertTrue(pairing.recover_interrupted())
        self.assertEqual(link.allowed_phones(), {DIGEST})
        self.assertEqual(link.read_hashes(wireless.WIFI_TARGET, wifi=True), {OTHER})

    def test_interrupted_wireless_upgrade_drops_only_its_own_key_and_can_retry(self):
        link.remember(wireless.WIFI_TARGET, DIGEST, wifi=True)
        path = self.host.pair_record_path
        sealed = self.host.sealed_record()
        pairing._begin_registration(DIGEST, None, sealed)
        path.write_bytes(sealed)
        self.assertTrue(pairing.recover_interrupted())
        self.assertFalse(path.exists())
        self.assertEqual(wireless.registered_phones(), {DIGEST})
        self.assertEqual(wireless.matching_records({DIGEST}), {})
        self.host.publish(DIGEST, self.check, lambda keep: keep())
        self.assertEqual(wireless.selected_phone(DIGEST), SERIAL)

    def test_registration_recovery_preserves_another_writers_key(self):
        pairing._begin_registration(DIGEST, None, self.host.sealed_record())
        replacement = mock_phone().sealed_record()
        self.host.pair_record_path.write_bytes(replacement)
        self.assertTrue(pairing.recover_interrupted())
        self.assertEqual(self.host.pair_record_path.read_bytes(), replacement)

    def test_usb_renewal_keeps_previous_key_on_wrong_record_or_late_cancellation(self):
        original = self.host.sealed_record()
        pairing.publish_usb(SERIAL, original, self.check)
        replacement = mock_phone().sealed_record()
        with self.assertRaises(link.NotReady):
            pairing.publish_usb(SERIAL, replacement[:-8], self.check)
        self.assertEqual(self.host.pair_record_path.read_bytes(), original)
        check = Mock(side_effect=[None, asyncio.CancelledError()])
        with self.assertRaises(asyncio.CancelledError):
            pairing.publish_usb(SERIAL, replacement, check)
        self.assertEqual(self.host.pair_record_path.read_bytes(), original)
        self.assertEqual(wireless.selected_phone(DIGEST), SERIAL)
        self.assertFalse(pairing.recover_interrupted())
        pairing.publish_usb(SERIAL, replacement, self.check)
        self.assertEqual(self.host.pair_record_path.read_bytes(), replacement)

    def test_usb_registration_rolls_back_selector_on_failed_key_save(self):
        link.remember(wireless.WIFI_TARGET, OTHER, wifi=True)
        with patch.object(wifi_trust, "save_usb", side_effect=OSError), self.assertRaises(link.NotReady):
            pairing.publish_usb(SERIAL, self.host.sealed_record(), self.check)
        self.assertEqual(wireless.registered_phones(), {OTHER})
        self.assertFalse(self.host.pair_record_path.exists())
        self.assertFalse(pairing.recover_interrupted())

    async def test_restart_recovers_before_discovery_and_reports_the_interruption(self):
        link.remember(link.TARGET, OTHER)
        pairing._begin_registration(DIGEST, {OTHER})
        link.remember(wireless.WIFI_TARGET, DIGEST, wifi=True)
        link.remember(link.TARGET, DIGEST)
        engine = Engine()
        statuses = []
        engine.status.connect(lambda *args: statuses.append(args))
        with patch.object(engine, "_wait_for_change") as wait:
            await engine._wait_at_picker(engine.generation)
        wait.assert_awaited_once_with(engine.generation)
        self.assertEqual(statuses, [(engine.generation, "pause", pairing.INTERRUPTED)])
        self.assertEqual(link.allowed_phones(), {OTHER})
        self.assertFalse(wireless.registered_phones())
        pairing.require_ready()

    async def test_missing_required_usb_list_cannot_be_treated_as_an_open_profile_on_restart(self):
        for allowed in ({OTHER}, {DIGEST}):
            with self.subTest(already_allowed=DIGEST in allowed):
                link.write_hashes(link.TARGET, allowed)
                pairing._begin_registration(DIGEST, allowed)
                link.TARGET.unlink()
                engine = Engine()
                with patch.object(engine, "_wait_for_change"):
                    await engine._wait_at_picker(engine.generation)
                self.assertEqual(engine.reason, pairing.RECOVERY_FAILED)
                with self.assertRaises(link.NotReady):
                    pairing.require_ready()
                link.write_hashes(link.TARGET, allowed)
                self.assertTrue(pairing.recover_interrupted())
                self.assertEqual(link.allowed_phones(), allowed)

    async def test_recovery_does_not_replace_a_newer_selection_or_require_a_new_usb_list(self):
        pairing._begin_registration(DIGEST, None)
        engine = Engine()
        recover = pairing.recover_interrupted

        def select_during_recovery():
            engine.change(True, "usb", OTHER)
            return recover()

        with patch.object(pairing, "recover_interrupted", side_effect=select_during_recovery):
            await engine._wait_at_picker(engine.generation)
        self.assertEqual(engine.target, OTHER)
        self.assertEqual(engine.reason, "")
        self.assertIsNone(link.allowed_phones())
        pairing.require_ready()

    async def test_unreadable_or_active_registration_prevents_new_grants_and_discovery(self):
        journal = wireless.WIFI_TARGET.with_suffix(".pending")
        journal.write_bytes(b"invalid")
        with self.assertRaises(link.NotReady):
            pairing.recover_interrupted()
        with self.assertRaises(link.NotReady):
            await self.register()
        self.receive.assert_not_called()
        self.assertEqual(journal.read_bytes(), b"invalid")
        self.assertFalse(self.host.pair_record_path.exists())
        engine = Engine()
        engine.change(True, "usb", OTHER)
        with patch.object(wireless, "discover") as discover, patch.object(connection, "find_phone") as find:
            await engine.scan(engine.generation)
            with self.assertRaises(link.NotReady):
                await engine.session(engine.generation)
        discover.assert_not_called()
        find.assert_not_called()

    async def test_standalone_status_check_waits_for_the_app_to_recover_a_registration(self):
        pairing._begin_registration(DIGEST, None)
        with patch.object(probe, "find_phone") as usb, patch.object(wireless, "connect") as wifi:
            for use_wifi in (False, True):
                with self.assertRaises(link.NotReady):
                    await probe.probe(use_wifi)
            usb.assert_not_called()
            wifi.assert_not_called()
        self.assertTrue(pairing.recover_interrupted())

    async def test_recovery_never_races_a_live_writer_or_leaves_a_marker_after_success(self):
        seen = []

        def check():
            if wireless.WIFI_TARGET.exists():
                with self.assertRaises(link.NotReady):
                    pairing.recover_interrupted()
                seen.append(True)

        self.check.side_effect = check
        await self.register()
        self.assertTrue(seen)
        self.assertFalse(pairing.recover_interrupted())
        self.assertEqual(wireless.registered_phones(), {DIGEST})
        self.assertFalse(list(self.directory.glob("*.pending*")))

    async def test_write_failure_restores_previous_records_and_does_not_expand_access(self):
        link.remember(link.TARGET, OTHER)
        link.remember(wireless.WIFI_TARGET, OTHER, wifi=True)
        original = link.write_hashes

        def refuse(path, value, *, wifi):
            if path == link.TARGET:
                raise link.NotReady("test failure")
            original(path, value, wifi=wifi)

        with patch.object(link, "write_hashes", refuse), self.assertRaises(link.NotReady):
            await self.register()
        self.assertFalse(self.host.pair_record_path.exists())
        self.assertEqual(link.read_hashes(wireless.WIFI_TARGET, wifi=True), {OTHER})
        self.assertEqual(link.allowed_phones(), {OTHER})

    async def test_superseded_during_last_write_rolls_back_only_the_new_registration(self):
        link.remember(link.TARGET, OTHER)

        def changed():
            if DIGEST in link.allowed_phones():
                raise asyncio.CancelledError

        self.check.side_effect = changed
        with self.assertRaises(asyncio.CancelledError):
            await self.register()
        self.assertEqual(link.allowed_phones(), {OTHER})
        self.assertFalse(self.host.pair_record_path.exists())
        self.assertFalse(wireless.WIFI_TARGET.exists())

    async def test_receiver_and_review_timeouts_end_neither_with_a_record_nor_a_code_in_diagnostics(self):
        async def wait(*args):
            await asyncio.Future()

        self.receive.side_effect = wait
        with patch.object(pairing, "PAIR_TIMEOUT", 0.02), self.assertRaisesRegex(link.NotReady, "시간"):
            await self.register()
        self.receive.side_effect = None
        self.confirm.side_effect = wait
        with patch.object(pairing, "REVIEW_TIMEOUT", 0.02), self.assertRaisesRegex(link.NotReady, "시간"):
            await self.register()
        self.assertFalse(list(self.directory.iterdir()))

    async def test_error_text_never_includes_a_code_device_or_path(self):
        for error in (ValueError, OSError, RuntimeError):
            self.receive.side_effect = error(f"{CODE} {SERIAL} C:/Users/private")
            with self.assertRaises((link.NotReady, RuntimeError)) as caught:
                await self.register()
            message = status_for(caught.exception, "pair")
            for value in (CODE, SERIAL, "private"):
                self.assertNotIn(value, message)


class ListenerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.routes = {ipaddress.ip_address(SOURCE): ipaddress.ip_network("192.168.1.0/24")}
        self.enterContext(patch.object(wireless, "lan_interfaces", return_value=self.routes))
        self.host = mock_phone()
        self.notify = Mock()
        self.server = AsyncMock()
        self.server.close = Mock()
        self.server.sockets = [Mock()]
        self.server.sockets[0].getsockname.return_value = (SOURCE, 12345)
        self.started = asyncio.Event()

    async def receive(self):
        return await pairing._receive(SOURCE, self.host.host_info, self.notify, wireless.standalone)

    def simulate_listener(self):
        async def start(accept, source, port, *, family):
            self.assertEqual((source, port, family), (SOURCE, 0, socket.AF_INET))
            self.accept = accept
            return self.server

        def ready(step, value):
            if step == "waiting":
                self.started.set()

        self.notify.side_effect = ready
        self.enterContext(patch.object(asyncio, "start_server", start))
        self.enterContext(patch.object(pairing, "_Advertisement"))
        self.enterContext(
            patch.object(
                wifi_address,
                "local_source",
                side_effect=lambda peer, routes: SOURCE if peer == "192.168.1.20" else None,
            )
        )

    def client(self, address):
        writer = Mock()
        writer.wait_closed = AsyncMock()
        writer.get_extra_info.return_value = (address, 3400)
        self.accept(Mock(), writer)
        return writer

    def test_only_private_ipv4_sources_are_offered(self):
        for addr in ("127.0.0.1", "169.254.1.2", "2001:db8::7", "203.0.113.1", "fd00::1"):
            self.routes[ipaddress.ip_address(addr)] = None
        self.assertEqual(pairing.sources(), [SOURCE])

    async def test_one_local_peer_only_and_a_leading_zero_code_stays_intact(self):
        self.simulate_listener()

        async def exchange(*, pin_callback):
            pin_callback(CODE)

        with patch.object(pairing._Host, "accept", side_effect=exchange) as handshake:
            task = asyncio.create_task(self.receive())
            await asyncio.wait_for(self.started.wait(), 2)
            wrong = self.client("192.168.30.9")
            first = self.client("192.168.1.20")
            extra = self.client("192.168.1.20")
            await asyncio.wait_for(task, 2)
        wrong.close.assert_called_once()
        first.close.assert_called_once()
        extra.close.assert_called_once()
        handshake.assert_awaited_once()
        self.notify.assert_called_with("code", CODE)
        self.server.wait_closed.assert_awaited_once()

    async def test_no_listener_is_left_when_wait_is_cancelled(self):
        self.simulate_listener()
        task = asyncio.create_task(self.receive())
        await asyncio.wait_for(self.started.wait(), 2)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        late = self.client("192.168.1.20")
        late.close.assert_called_once()
        self.server.wait_closed.assert_awaited_once()
        self.notify.assert_called_once()

    async def test_mdns_joins_one_adapter_and_drops_other_interfaces_responses_and_overflow(self):
        queue = asyncio.Queue(maxsize=1)
        loop = asyncio.get_running_loop()
        sock, transport = Mock(), Mock()
        self.routes[ipaddress.ip_address("10.0.0.1")] = ipaddress.ip_network("10.0.0.0/24")
        with (
            patch.object(pairing.socket, "socket", return_value=sock),
            patch.object(loop, "create_datagram_endpoint", return_value=(transport, None)) as endpoint,
        ):
            self.assertEqual(await pairing._bind_queries(queue, SOURCE), (transport, sock))
            protocol = endpoint.await_args.args[0]()
        memberships = [
            c.args[2] for c in sock.setsockopt.call_args_list if c.args[1] == socket.IP_ADD_MEMBERSHIP
        ]
        self.assertEqual(memberships, [socket.inet_aton(bonjour.MDNS_MCAST_V4) + socket.inet_aton(SOURCE)])
        peer = ("192.168.1.20", bonjour.MDNS_PORT)
        question = bytes(12)
        with patch.object(wifi_address, "local_source", side_effect=["10.0.0.1", None, SOURCE]) as route:
            protocol.datagram_received(question, ("10.0.0.2", peer[1]))
            protocol.datagram_received(question, ("192.168.2.1", peer[1]))
            protocol.datagram_received(b"short", peer)
            protocol.datagram_received(bytes(9001), peer)
            protocol.datagram_received(bytes([0, 0, 128]) + bytes(9), peer)
            self.assertTrue(queue.empty())
            protocol.datagram_received(question, peer)
            protocol.datagram_received(question, peer)
        self.assertEqual(route.call_count, 3)
        self.assertEqual(queue.get_nowait(), (question, peer))
        self.assertTrue(queue.empty())

    async def test_multicast_binding_never_falls_back_to_the_default_network(self):
        queue = asyncio.Queue(maxsize=1)
        with patch.object(pairing.socket, "socket") as create:
            with self.assertRaises(OSError):
                await pairing._bind_queries(queue, "10.20.30.40")
            create.assert_not_called()
            sock = create.return_value
            sock.setsockopt.side_effect = [None, OSError("membership unavailable")]
            with self.assertRaises(OSError):
                await pairing._bind_queries(queue, SOURCE)
            sock.close.assert_called_once()
            sock.sendto.assert_not_called()

    async def test_cancel_during_announcement_stops_multicast_and_uses_only_selected_address(self):
        protocol = Mock(send_errors=[])
        sock = Mock(family=socket.AF_INET)
        transport = Mock()
        transport.get_protocol.return_value = protocol
        sent = asyncio.Event()
        sock.sendto.side_effect = lambda *args: sent.set()
        info = self.host.host_info
        service = pairing._Advertisement(
            bonjour.REMOTEPAIRING_PAIRABLE_HOST_SERVICE_NAME,
            info.identifier,
            12345,
            info.mdns_txt_records(),
            addresses=[(socket.AF_INET, SOURCE)],
        )
        with patch.object(pairing, "_bind_queries", return_value=(transport, sock)) as bind:
            task = asyncio.create_task(service.__aenter__())
            await asyncio.wait_for(sent.wait(), 2)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(bind.await_args.args[1], SOURCE)
        self.assertGreater(bind.await_args.args[0].maxsize, 0)
        transport.close.assert_called_once()
        self.assertEqual(sock.sendto.call_count, 2)
        sock.setsockopt.assert_called_with(
            socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(SOURCE)
        )
        records = bonjour.parse_mdns_message(sock.sendto.call_args_list[0].args[0])
        self.assertEqual([r["address"] for r in records if r["type"] == bonjour.QTYPE_A], [SOURCE])
        self.assertNotIn(CODE.encode(), sock.sendto.call_args_list[0].args[0])
        self.assertNotIn(SERIAL.encode(), sock.sendto.call_args_list[0].args[0])

    async def test_real_loopback_cancel_closes_accepted_socket_and_listener_without_publishing(self):
        opened = asyncio.get_running_loop().create_future()
        entered = asyncio.Event()

        @contextlib.asynccontextmanager
        async def fake_advertisement(_service, _name, port, _txt, *, addresses):
            self.assertEqual(addresses, [(socket.AF_INET, "127.0.0.1")])
            opened.set_result(port)
            yield

        async def handshake(*, pin_callback):
            pin_callback(CODE)
            entered.set()
            await asyncio.Future()

        with (
            patch.object(pairing, "_Advertisement", fake_advertisement),
            patch.object(wifi_address, "local_source", return_value="127.0.0.1"),
            patch.object(pairing._Host, "accept", side_effect=handshake),
            patch.object(pairing._Host, "save_pair_record") as save,
        ):
            task = asyncio.create_task(
                pairing._receive("127.0.0.1", self.host.host_info, self.notify, wireless.standalone)
            )
            port = await asyncio.wait_for(opened, 2)
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            try:
                await asyncio.wait_for(entered.wait(), 2)
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await asyncio.wait_for(task, 3)
                self.assertEqual(await asyncio.wait_for(reader.read(), 1), b"")
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                    probe.bind(("127.0.0.1", port))
            finally:
                writer.close()
                await writer.wait_closed()
            save.assert_not_called()


class SessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = Engine()
        self.engine.loop = asyncio.get_running_loop()
        self.engine.wakeup = asyncio.Event()
        self.engine.auto_reconnect = True
        self.engine.change(True, "pair", address=SOURCE)
        self.gen = self.engine.generation
        self.review = asyncio.Event()
        self.saved = Mock()
        self.steps = []
        self.engine.pairing_step.connect(self.progress)
        self.paired = Mock()
        self.engine.paired.connect(self.paired)
        self.share = self.enterContext(patch.object(self.engine, "stream"))
        self.enterContext(patch.object(pairing, "register", self.exchange))

    def progress(self, gen, step, value):
        self.steps.append(step)
        if step == "review":
            self.review.set()

    async def exchange(self, source, notify, confirm, *, check, commit):
        self.assertEqual(source, SOURCE)
        notify("waiting", "Test PC")
        notify("code", CODE)
        await confirm("Example Phone")
        check()
        commit(self.saved)
        return DIGEST, "Example Phone"

    async def open_review(self):
        task = asyncio.create_task(self.engine._run_session(self.gen))
        await asyncio.wait_for(self.review.wait(), 2)
        self.assertEqual(self.steps, ["waiting", "code", "review"])
        self.saved.assert_not_called()
        return task

    async def test_approval_is_specific_to_the_current_generation_and_never_streams(self):
        task = await self.open_review()
        self.engine.approve_pairing(self.gen - 1)
        await asyncio.sleep(0)
        self.saved.assert_not_called()
        self.engine.approve_pairing(self.gen)
        await asyncio.wait_for(task, 2)
        self.saved.assert_called_once()
        self.paired.assert_called_once_with(self.gen, DIGEST, "Example Phone")
        self.share.assert_not_called()
        self.assertFalse(self.engine.enabled)
        self.assertIsNone(self.engine.target)
        self.assertEqual(self.engine.transport, "wifi")
        self.assertEqual(self.engine.retry, 0)
        summary = self.engine.connection_report()
        self.assertIn("Last: pair / register / ok", summary)
        self.assertIn("Wi-Fi: ok 0  fail 0  cancel 0", summary)
        for private in (SOURCE, "Test PC", CODE, "Example Phone", DIGEST):
            self.assertNotIn(private, summary + str(self.engine.last_status) + self.engine.reason)

    async def test_switching_to_another_phone_revokes_a_queued_approval(self):
        task = await self.open_review()
        self.engine.approve_pairing(self.gen)
        self.engine.change(True, "wifi", OTHER, view_only=True)
        await asyncio.wait_for(task, 2)
        self.paired.assert_not_called()
        self.saved.assert_not_called()
        self.assertIsNone(self.engine._pairing_review)
        self.assertTrue(self.engine.view_only)
        self.assertEqual(self.engine.target, OTHER)


class ImageTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.engine = Engine()
        self.engine.change(True, "wifi", DIGEST, view_only=True)
        self.stream = self.enterContext(patch.object(self.engine, "stream"))
        self.select = self.enterContext(patch.object(wireless, "selected_phone", return_value=SERIAL))
        self.enterContext(patch.object(wireless, "addresses", self.addresses))
        self.connect = self.enterContext(patch("pymobiledevice3.remote.userspace_tunnel.UserspaceRsdTunnel"))
        self.first, self.second = AsyncMock(), AsyncMock()
        self.connect.side_effect = [self.first, self.second]
        self.missing = self.first.aopen.return_value
        self.ready = self.second.aopen.return_value
        for rsd in (self.missing, self.ready):
            rsd.udid = SERIAL
            rsd.product_type = "iPhone17,1"
            rsd.product_version = "27.0"
            rsd.get_developer_mode_status.return_value = True
            rsd.get_value.return_value = "Example"
        self.missing.peer_info = {"Services": {}}
        self.ready.peer_info = {"Services": {wireless.DisplayService.SERVICE_NAME: {}}}
        self.installed = AsyncMock(return_value=None)
        self.enterContext(
            patch.object(connection, "CryptexdService")
        ).return_value._installed_ddi = self.installed
        self.mount = self.enterContext(patch.object(connection, "auto_mount"))
        self.address = self.enterContext(patch.object(wireless, "update_saved_address"))
        self.usb = self.enterContext(patch.object(connection, "tunnel"))
        self.addCleanup(self.usb.assert_not_called)

    async def addresses(self, serial):
        self.assertEqual(serial, SERIAL)
        yield "192.168.1.20", 49000

    async def run_request(self):
        await self.engine.session(self.engine.generation)

    async def test_direct_wifi_can_prepare_once_then_reopens_the_same_verified_phone(self):
        async def reopen():
            self.first.aclose.assert_awaited_once()
            return self.ready

        self.second.aopen.side_effect = reopen
        await self.run_request()
        self.mount.assert_awaited_once_with(self.missing, replace=False)
        self.stream.assert_awaited_once_with(self.ready, self.engine.generation, "27.0")
        self.assertTrue(self.engine.view_only)
        self.assertEqual(self.connect.call_count, 2)
        for call in self.connect.call_args_list:
            self.assertEqual(call.kwargs["serial"], SERIAL)
            self.assertFalse(call.kwargs["autopair"])
            self.assertFalse(call.kwargs["remotepairing_fallback"])
        self.address.assert_called_once()
        self.second.aclose.assert_awaited_once()

    async def test_missing_service_after_prepare_never_loops_or_replaces_an_image(self):
        self.ready.peer_info = {"Services": {}}
        with self.assertRaisesRegex(link.NotReady, "개발자 이미지"):
            await self.run_request()
        self.mount.assert_awaited_once_with(self.missing, replace=False)
        self.assertEqual(self.connect.call_count, 2)
        self.address.assert_not_called()
        self.stream.assert_not_called()

    async def test_install_failure_offers_usb_but_never_switches_to_it(self):
        self.mount.side_effect = OSError("private path")
        with self.assertRaises(link.NotReady) as caught:
            await self.run_request()
        self.assertEqual(str(caught.exception), wireless.IMAGE_FAILED)
        self.first.aclose.assert_awaited_once()
        self.stream.assert_not_called()

    async def test_image_already_present_is_never_replaced(self):
        self.installed.return_value = object()
        with self.assertRaises(link.NotReady):
            await self.run_request()
        self.mount.assert_not_called()
        self.stream.assert_not_called()

    async def test_non_stream_probe_does_not_install_an_image(self):
        with self.assertRaises(link.NotReady):
            async with wireless.connect(DIGEST):
                self.fail("Unexpected display service")
        self.mount.assert_not_called()
        self.installed.assert_not_called()

    async def test_recovery_does_not_prepare_an_image(self):
        self.engine.retry = 1
        with self.assertRaises(link.NotReady):
            await connection.ConnectionAttempt(self.engine, self.engine.generation).run()
        self.mount.assert_not_called()
        self.installed.assert_not_called()

    async def test_cancel_during_image_lookup_stops_before_mount(self):
        async def stop():
            self.engine.change(False)

        self.installed.side_effect = stop
        await self.run_request()
        self.mount.assert_not_called()
        self.stream.assert_not_called()
        self.first.aclose.assert_awaited_once()

    async def test_reopened_peer_must_still_match(self):
        self.ready.udid = "another"
        with self.assertRaisesRegex(link.NotReady, "달라서"):
            await self.run_request()
        self.stream.assert_not_called()
        self.address.assert_not_called()
        self.second.aclose.assert_awaited_once()

    async def test_initial_identity_and_developer_mode_are_checked_before_preparation(self):
        self.missing.udid = "wrong"
        self.ready.get_developer_mode_status.return_value = False
        self.ready.peer_info = {"Services": {}}
        for _ in range(2):
            with self.assertRaises(link.NotReady):
                await self.run_request()
        self.mount.assert_not_called()
        self.installed.assert_not_called()
        self.address.assert_not_called()
        self.stream.assert_not_called()


class PairingWindowTests(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.sources = self.enterContext(patch.object(pairing, "sources", return_value=[SOURCE]))
        self.open_window((322, 442))
        self.picker = self.window.picker

    def start(self):
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            self.picker.pair_btn.click()
        self.assertTrue(self.engine.enabled)
        self.assertEqual(self.engine.transport, "pair")
        self.assertIsNone(self.engine.target)
        return self.engine.generation

    def test_sources_are_not_listed_on_startup_scan_or_menu_and_cancel_never_opens_a_listener(self):
        self.picker.show_phones(0, [], "iPhone의 잠금을 풀고 USB로 연결해 주세요.")
        menu = self.window.make_menu()
        self.addCleanup(menu.deleteLater)
        manage = next(a.menu() for a in menu.actions() if a.text() == "Wi-Fi 관리")
        setup = next(a for a in manage.actions() if a.text() == "케이블 없이 등록…")
        self.sources.assert_not_called()
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Rejected):
            setup.trigger()
        self.sources.assert_called_once()
        self.assertFalse(self.engine.enabled)
        self.assertEqual(self.engine.generation, 0)
        self.sources.return_value = []
        self.picker.start_pairing()
        self.assertEqual(self.picker.description.text(), pairing.NO_LAN)
        self.assertTrue(self.picker.find_btn.property("primary"))
        self.assertFalse(self.picker.pair_btn.property("primary"))
        self.assertTrue(self.picker.pair_btn.isEnabled() and self.picker.pair_btn.isVisible())
        self.assertIn(self.picker.find_btn.text(), self.picker.intro.steps[-1].text())
        self.picker.show_phones(0, [], "")
        self.assertTrue(self.picker.pair_btn.property("primary"))
        self.assertIn(self.picker.pair_btn.text(), self.picker.intro.steps[-1].text())
        self.assertFalse(self.engine.enabled)

    def test_registration_recovery_notice_survives_an_offline_discovery_result(self):
        phone = wireless.Phone(OTHER, "Office", wifi=True)
        for notice in (pairing.INTERRUPTED, pairing.RECOVERY_FAILED):
            self.picker.notice = notice
            self.picker.show_phones(0, [phone], wireless.OFFLINE)
            self.assertEqual(self.picker.description.text(), notice)
            self.assertFalse(self.engine.enabled)

    def test_multiple_adapters_require_an_explicit_source(self):
        self.sources.return_value = [SOURCE, "10.1.2.3"]

        def choose(dialog):
            choices = dialog.findChild(QComboBox)
            self.assertFalse(dialog.approve.isEnabled())
            self.assertEqual(choices.currentIndex(), -1)
            choices.setCurrentIndex(1)
            self.assertTrue(dialog.approve.isEnabled())
            return QDialog.DialogCode.Accepted

        with patch.object(DeskDialog, "exec", choose):
            self.picker.start_pairing()
        self.assertEqual(self.engine.address, "10.1.2.3")
        self.assertTrue(self.engine.enabled)

    def test_details_do_not_hide_pairing_risks_or_choose_an_adapter(self):
        self.sources.return_value = [SOURCE, "10.1.2.3"]

        def review(dialog):
            dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
            dialog.show()
            self.app.processEvents()
            choices = dialog.findChild(QComboBox)
            toggle = dialog.findChild(QPushButton, "detailsToggle")
            labels = dialog.findChildren(QLabel, "description")
            summary = " ".join(label.text() for label in labels if label.isVisible())
            ko = self.window.ui.code == "ko"
            for phrase in ("2분", "신뢰", "조작") if ko else ("2 minutes", "trusted", "control"):
                self.assertIn(phrase, summary)
            toggle.click()
            self.app.processEvents()
            self.assertIn("iOS 27", " ".join(label.text() for label in labels if label.isVisible()))
            self.assertFalse(dialog.approve.isEnabled())
            self.assertEqual(choices.currentIndex(), -1)
            choices.setCurrentIndex(1)
            toggle.click()
            self.assertEqual(choices.currentIndex(), 1)
            self.assertTrue(dialog.approve.isEnabled())
            self.assertFalse(dialog.approve.isDefault())
            dialog.reject()
            return dialog.result()

        with patch.object(DeskDialog, "exec", review):
            for language in ("ko", "en"):
                self.window.set_language(language)
                self.picker.start_pairing()
                self.assertFalse(self.engine.enabled)
                self.assertEqual(self.engine.generation, 0)

    def test_lock_while_reviewing_network_consent_cancels_the_request(self):
        def revoke(dialog):
            self.window.revoke_session()
            return QDialog.DialogCode.Accepted

        with patch.object(DeskDialog, "exec", revoke):
            self.picker.start_pairing()
        self.assertFalse(self.engine.enabled)

    def test_code_only_in_transient_label_and_no_automatic_share_after_approval(self):
        gen = self.start()
        self.engine.pairing_step.emit(gen, "waiting", "iPhoneDesk 123A")
        self.assertEqual(self.picker.pair_value.text(), "iPhoneDesk 123A")
        self.engine.pairing_step.emit(gen, "code", CODE)
        for lang in ("ko", "en"):
            self.window.set_language(lang)
            self.app.processEvents()
            self.assertTrue(self.picker.pair_value.isVisible())
            self.assertEqual(self.picker.pair_value.text(), CODE)
            self.assertTrue(self.picker.approve_pair.isHidden())
            self.assertNotIn(CODE, str(self.settings.mock_calls))
            self.assertNotIn(CODE, self.engine.connection_report())
            self.assertNotIn(CODE, self.picker.hint_source)
            self.assertLessEqual(self.window.minimumSizeHint().width(), 322)
        name = "<b>" + ("Work" * 22) + "</b>"
        self.engine.pairing_step.emit(gen, "review", name)
        self.assertEqual(self.picker.pair_value.text(), "")
        self.assertEqual(self.picker.pair_name.text(), name)
        self.assertTrue(self.picker.pair_name.isReadOnly())
        self.assertTrue(self.picker.approve_pair.isVisible())
        with patch.object(self.engine, "approve_pairing") as confirm:
            self.picker.approve_pair.click()
            self.picker.approve_pair.click()
        confirm.assert_called_once_with(gen)
        self.engine.paired.emit(gen, DIGEST, name)
        self.assertEqual(self.picker.chosen, DIGEST)
        self.assertEqual(self.picker.pair_name.text(), "")
        self.assertFalse(self.engine.running)
        self.assertIsNone(self.engine.control)
        self.assertIsNone(self.engine.media)

    def test_revocation_clears_code_immediately_and_late_signals_are_discarded(self):
        gen = self.start()
        self.engine.pairing_step.emit(gen, "code", CODE)
        self.window.revoke_session()
        self.assertEqual(self.picker.pair_value.text(), "")
        self.engine.pairing_step.emit(gen, "code", CODE)
        self.engine.pairing_step.emit(gen, "review", "Old phone")
        self.engine.paired.emit(gen, DIGEST, "Old phone")
        self.assertFalse(self.engine.enabled)
        self.assertEqual(self.picker.pair_value.text(), "")
        self.assertFalse(self.picker.approve_pair.isVisible())
        self.assertNotEqual(self.picker.chosen, DIGEST)
        self.assertNotIn("Old phone", str(self.settings.mock_calls))

    def test_minimizing_during_pairing_stops_the_listener_request(self):
        gen = self.start()
        self.engine.pairing_step.emit(gen, "code", CODE)
        self.window.showMinimized()
        self.app.processEvents()
        self.assertFalse(self.engine.enabled)
        self.assertEqual(self.picker.pair_value.text(), "")
        self.assertTrue(self.picker.pair_value.isHidden())

    def test_lock_after_commit_shows_a_receipt_without_restoring_the_previous_selection(self):
        gen = self.start()
        self.engine.pairing_step.emit(gen, "review", "Old phone")
        self.assertTrue(self.engine.commit_pairing(gen, Mock()))
        self.window.revoke_session()
        self.assertEqual(self.picker.pair_name.text(), "")
        self.engine.paired.emit(gen, DIGEST, "Old phone")
        self.picker.chosen = OTHER
        self.engine.status.emit(self.engine.generation, "pause", "연결할 iPhone을 선택하세요.")
        self.picker.show_phones(self.engine.generation, [], wireless.OFFLINE)
        self.assertTrue(self.picker.session_label.isVisible())
        self.assertIn("등록이 이미 완료", self.picker.session_label.text())
        self.window.set_language("en")
        self.assertIn("Pairing had already finished", self.picker.session_label.text())
        self.assertEqual(self.picker.chosen, OTHER)
        self.assertNotIn("Old phone", str(self.settings.mock_calls))
        self.assertFalse(self.engine.enabled)
        self.window.status("pause", "")
        self.assertTrue(self.picker.session_label.isHidden())

    def test_worker_and_picker_cancel_then_pair_without_connecting(self):
        """Exercise queued Qt signals in both directions with the real asyncio worker."""
        directory = isolated_records(self)
        picker, engine = self.picker, self.engine
        attempts = []
        scans = []

        async def discover(on_usb):
            records = wireless.registered_phones()
            scans.append(records)
            phones = [wireless.Phone(d, wifi=True, ip="192.168.1.23") for d in records]
            return phones, "", Scan()

        async def receive(source, info, notify, check):
            attempts.append(info)
            notify("waiting", info.name)
            notify("code", CODE)
            if len(attempts) == 1:
                await asyncio.Future()
            check()
            host = mock_phone()
            host.host_info = info
            return host

        def wait_until(condition):
            deadline = time.monotonic() + 4
            while not condition():
                self.assertLess(time.monotonic(), deadline, engine.connection_report())
                self.app.processEvents()
                time.sleep(0.005)

        self.enterContext(patch.object(wireless, "discover", discover))
        self.enterContext(patch.object(pairing, "_receive", receive))
        share = self.enterContext(patch.object(engine, "stream"))
        tunnel = self.enterContext(patch("pymobiledevice3.remote.userspace_tunnel.UserspaceRsdTunnel"))
        engine.thread.start()
        try:
            wait_until(lambda: scans and not picker.scanning)
            first = self.start()
            wait_until(lambda: picker.pair_step == "code")
            self.assertEqual(picker.pair_value.text(), CODE)
            picker.connect_btn.click()
            self.assertEqual(picker.pair_value.text(), "")
            wait_until(lambda: self.window.state == "pause" and not picker.scanning)
            self.start()
            wait_until(lambda: picker.pair_step == "review")
            engine.approve_pairing(first)
            self.assertFalse(list(directory.iterdir()))
            self.assertEqual(picker.pair_name.text(), "Example Phone")
            picker.approve_pair.click()
            wait_until(lambda: picker.selected_phone() is not None and not picker.scanning)
            self.assertEqual(picker.selected_phone().digest, DIGEST)
            self.assertEqual(wireless.selected_phone(DIGEST), SERIAL)
            first_id, paired_id = (item.identifier for item in attempts)
            self.assertNotEqual(first_id, paired_id)
            self.assertEqual(attempts[1].name, "iPhoneDesk " + paired_id[:4])
            record = wifi_trust.load(wireless.WIFI_TARGET.parent, DIGEST)
            self.assertEqual(record["host_identifier"], paired_id)
            self.assertTrue(picker.wifi_btn.isEnabled())
            self.assertFalse(picker.pair_step)
            self.assertFalse(engine.enabled)
            self.assertNotIn(CODE, str(self.settings.mock_calls) + engine.connection_report())
            share.assert_not_called()
            tunnel.assert_not_called()
        finally:
            engine.closing = True
            engine.change(False)
            engine.thread.join(4)
            self.assertFalse(engine.thread.is_alive())
