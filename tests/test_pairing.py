"""Wi-Fi registration and recovery with disposable records and test devices."""

import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock, patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pymobiledevice3 import pair_records
from pymobiledevice3.remote import tunnel_service

from iphonedesk import connection
from iphonedesk.device import link, pairing, probe, wifi_trust, wireless
from iphonedesk.engine import Engine
from tests.fixtures import WindowTestCase

SERIAL = "00000000-0000000000000001"
DIGEST = link.device_hash(SERIAL)
OTHER = link.device_hash("another")
HOST = "D872AAAB-2A4F-487C-9A81-56D114C24C14"


class Record:
    """A new key for the same phone, sealed the way USB setup hands it over."""

    def __init__(self):
        key = Ed25519PrivateKey.generate()
        self.sealed = wifi_trust.seal(SERIAL, HOST, key, bytes(range(32)), bytes(range(16)))

    @property
    def path(self):
        return wifi_trust.record_path(wireless.WIFI_TARGET.parent, DIGEST)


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
        self.record = Record()
        self.check = Mock()

    def register(self):
        pairing.publish_usb(SERIAL, self.record.sealed, self.check)

    async def test_interruption_restores_only_additions_and_never_deletes_an_existing_pairing(self):
        link.remember(link.TARGET, OTHER)
        link.remember(wireless.WIFI_TARGET, OTHER, wifi=True)
        later = link.device_hash("another phone registered later")
        # Simulate a process exit after both selectors were written, before commit.
        original = self.record.path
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
        path = self.record.path
        sealed = self.record.sealed
        pairing._begin_registration(DIGEST, None, sealed)
        path.write_bytes(sealed)
        self.assertTrue(pairing.recover_interrupted())
        self.assertFalse(path.exists())
        self.assertEqual(wireless.registered_phones(), {DIGEST})
        self.assertEqual(wireless.matching_records({DIGEST}), {})
        self.register()
        self.assertEqual(wireless.selected_phone(DIGEST), SERIAL)

    def test_registration_recovery_preserves_another_writers_key(self):
        pairing._begin_registration(DIGEST, None, self.record.sealed)
        replacement = Record().sealed
        self.record.path.write_bytes(replacement)
        self.assertTrue(pairing.recover_interrupted())
        self.assertEqual(self.record.path.read_bytes(), replacement)

    def test_usb_renewal_keeps_previous_key_on_wrong_record_or_late_cancellation(self):
        original = self.record.sealed
        pairing.publish_usb(SERIAL, original, self.check)
        replacement = Record().sealed
        with self.assertRaises(link.NotReady):
            pairing.publish_usb(SERIAL, replacement[:-8], self.check)
        self.assertEqual(self.record.path.read_bytes(), original)
        check = Mock(side_effect=[None, asyncio.CancelledError()])
        with self.assertRaises(asyncio.CancelledError):
            pairing.publish_usb(SERIAL, replacement, check)
        self.assertEqual(self.record.path.read_bytes(), original)
        self.assertEqual(wireless.selected_phone(DIGEST), SERIAL)
        self.assertFalse(pairing.recover_interrupted())
        pairing.publish_usb(SERIAL, replacement, self.check)
        self.assertEqual(self.record.path.read_bytes(), replacement)

    def test_usb_registration_rolls_back_selector_on_failed_key_save(self):
        link.remember(wireless.WIFI_TARGET, OTHER, wifi=True)
        with patch.object(wifi_trust, "save_usb", side_effect=OSError), self.assertRaises(link.NotReady):
            pairing.publish_usb(SERIAL, self.record.sealed, self.check)
        self.assertEqual(wireless.registered_phones(), {OTHER})
        self.assertFalse(self.record.path.exists())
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
            self.register()
        self.assertEqual(journal.read_bytes(), b"invalid")
        self.assertFalse(self.record.path.exists())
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

    def test_registration_never_races_recovery_or_leaves_a_marker_after_success(self):
        seen = []

        def check():
            if wireless.WIFI_TARGET.exists():
                with self.assertRaises(link.NotReady):
                    pairing.recover_interrupted()
                seen.append(True)

        self.check.side_effect = check
        self.register()
        self.assertTrue(seen)
        self.assertFalse(pairing.recover_interrupted())
        self.assertEqual(wireless.registered_phones(), {DIGEST})
        self.assertFalse(list(self.directory.glob("*.pending*")))

    def test_registration_adds_one_phone_and_never_widens_usb_access(self):
        link.remember(wireless.WIFI_TARGET, OTHER, wifi=True)
        self.register()
        self.assertIsNone(link.allowed_phones())
        self.assertEqual(wireless.registered_phones(), {DIGEST, OTHER})
        self.assertEqual(wireless.selected_phone(DIGEST), SERIAL)
        self.assertNotIn(SERIAL, wireless.WIFI_TARGET.read_text(encoding="ascii"))
        self.record.path.unlink()
        link.remember(link.TARGET, OTHER)
        link.write_hashes(wireless.WIFI_TARGET, {OTHER}, wifi=True)
        with self.assertRaises(link.NotReady):  # USB access to this phone was never approved.
            self.register()
        self.assertEqual(link.allowed_phones(), {OTHER})
        self.assertEqual(wireless.registered_phones(), {OTHER})
        self.assertFalse(self.record.path.exists())

    def test_missing_allowlist_or_unreadable_list_blocks_registration(self):
        with patch.object(link, "PIN_REQUIRED", True), self.assertRaises(link.NotReady):
            self.register()
        self.assertFalse(wireless.WIFI_TARGET.exists())
        wireless.WIFI_TARGET.write_text("invalid", encoding="ascii")
        with self.assertRaises(link.NotReady):
            self.register()
        self.assertFalse(self.record.path.exists())

    def test_cancelled_or_failed_write_restores_the_previous_list(self):
        link.remember(wireless.WIFI_TARGET, OTHER, wifi=True)
        self.check.side_effect = [None, asyncio.CancelledError()]
        with self.assertRaises(asyncio.CancelledError):
            self.register()
        self.check.side_effect = None
        with (
            patch.object(link, "write_hashes", side_effect=link.NotReady("test failure")),
            self.assertRaises(link.NotReady),
        ):
            self.register()
        self.assertEqual(link.read_hashes(wireless.WIFI_TARGET, wifi=True), {OTHER})
        self.assertFalse(self.record.path.exists())
        self.assertFalse(pairing.recover_interrupted())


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

    async def addresses(self, serial, *_args, **_options):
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
        self.open_window((322, 442))
        self.picker = self.window.picker

    def wifi_menu(self):
        menu = self.window.make_menu()
        self.addCleanup(menu.deleteLater)
        return next((a.menu() for a in menu.actions() if a.text() == "Wi-Fi 관리"), None)

    def test_wifi_menu_lists_only_actions_for_a_registered_phone(self):
        self.picker.show_phones(0, [], "")
        self.assertIsNone(self.wifi_menu())
        self.picker.show_phones(0, [wireless.Phone(OTHER, "Office", usb=True)], "")
        self.assertIsNone(self.wifi_menu())
        self.picker.show_phones(0, [wireless.Phone(OTHER, "Office", usb=True, wifi=True)], "")
        self.assertEqual(
            [a.text() for a in self.wifi_menu().actions()],
            ["IP 주소로 찾기…", "USB로 Wi-Fi 다시 등록", "Wi-Fi 목록에서 빼기"],
        )
        self.assertFalse(self.engine.enabled)

    def test_registration_recovery_notice_survives_an_offline_discovery_result(self):
        phone = wireless.Phone(OTHER, "Office", wifi=True)
        for notice in (pairing.INTERRUPTED, pairing.RECOVERY_FAILED):
            self.picker.notice = notice
            self.picker.show_phones(0, [phone], wireless.OFFLINE)
            self.assertEqual(self.picker.description.text(), notice)
            self.assertFalse(self.engine.enabled)
