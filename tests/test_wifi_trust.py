"""Offline RemotePairing contract tests. All test identities are disposable."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pymobiledevice3.exceptions import PairingError
from pymobiledevice3.remote.pair_setup import PairingDataComponentTLV8 as Component
from pymobiledevice3.remote.tunnel_service import (
    PEER_ALT_IRK_KEY,
    RemotePairingLockdownService,
    RemotePairingTunnelService,
)

from iphonedesk.device import link, wifi_trust, wireless
from iphonedesk.device.wifi_trust import TLV, Field
from iphonedesk.diagnostics import Code
from tests.test_pairing import DIGEST, SERIAL, mock_phone


def encode(*entries):
    return TLV.build([Component(field, data) for field, data in entries])


def proof(client, signer):
    """One valid Pair Verify M2 for the specified fresh test session."""
    ephemeral = X25519PrivateKey.generate()
    public = ephemeral.public_key().public_bytes_raw()
    identifier = b"test-phone"
    signed = public + identifier + client.public_bytes_raw()
    identity = encode((Field.IDENTIFIER, identifier), (Field.SIGNATURE, signer.sign(signed)))
    key = HKDF(
        algorithm=hashes.SHA512(),
        length=32,
        salt=b"Pair-Verify-Encrypt-Salt",
        info=b"Pair-Verify-Encrypt-Info",
    ).derive(ephemeral.exchange(client))
    return encode(
        (Field.STATE, b"\x02"),
        (Field.PUBLIC_KEY, public),
        (Field.ENCRYPTED_DATA, ChaCha20Poly1305(key).encrypt(b"\0\0\0\0PV-Msg02", identity, b"")),
    )


class TrustTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(wireless, "WIFI_TARGET", self.directory / "wifi.sha256"))
        self.enterContext(patch.object(wireless, "allowed_phones", return_value={DIGEST}))
        self.peer = Ed25519PrivateKey.generate()
        self.key = self.peer.public_key().public_bytes_raw()
        self.host = Ed25519PrivateKey.generate()
        self.host_id = str(uuid4()).upper()
        self.irk = bytes(range(16))
        self.path = wifi_trust.record_path(self.directory, DIGEST)
        self.sealed = wifi_trust.seal(SERIAL, self.host_id, self.host, self.key, self.irk)
        self.end = encode((Field.STATE, b"\x04"))

    def enroll(self):
        wifi_trust.save_usb(self.directory, SERIAL, self.sealed)
        link.remember(wireless.WIFI_TARGET, DIGEST, wifi=True)
        return wifi_trust.load(self.directory, DIGEST)

    def test_record_is_protected_bound_to_device_and_removed_only_for_this_app(self):
        old = self.directory / "remote_example.plist"
        old.write_bytes(b"owned by other tools")
        record = self.enroll()
        self.assertEqual(record["peer_public_key"], self.key)
        self.assertEqual(record["private_key"], self.host.private_bytes_raw())
        self.assertEqual(record["host_identifier"], self.host_id)
        self.assertEqual(wireless.record_key(SERIAL), self.irk)
        for value in (self.host.private_bytes_raw(), SERIAL.encode(), self.irk, self.key):
            self.assertNotIn(value, self.path.read_bytes())
        other = link.device_hash("other")
        duplicate = wifi_trust.record_path(self.directory, other)
        duplicate.write_bytes(self.path.read_bytes())
        with self.assertRaises(link.NotReady):
            wifi_trust.load(self.directory, other)
        with patch.object(wireless, "save_address"):
            wireless.forget_wifi(DIGEST)
        self.assertFalse(self.path.exists())
        self.assertFalse(wireless.registered_phones())
        self.assertTrue(duplicate.is_file())
        self.assertEqual(old.read_bytes(), b"owned by other tools")

    async def test_no_plaintext_or_unauthenticated_fallback_on_missing_or_damaged_record(self):
        link.remember(wireless.WIFI_TARGET, DIGEST, wifi=True)
        with (
            patch.object(wifi_trust.VerifiedTunnel, "connect") as connect,
            patch.object(wireless, "browse_remotepairing") as browse,
        ):
            for data in (None, b"old pairing", self.sealed[:-8]):
                if data:
                    self.path.write_bytes(data)
                pins, addresses, issues = await wireless.wifi_listing()
                self.assertEqual(pins, {DIGEST})
                self.assertEqual(addresses, {})
                self.assertEqual(issues, {DIGEST: wireless.PAIRING_MISSING})
                with self.assertRaises(link.NotReady):
                    await wifi_trust.provider(self.directory, SERIAL, ("192.0.2.2", 1234))
            connect.assert_not_called()
            browse.assert_not_called()

    def test_enrollment_keeps_the_phone_key_from_authenticated_identity_only(self):
        host = mock_phone()
        host.decode_tlv([Component(Field.STATE, b"\x05"), Component(Field.PUBLIC_KEY, self.key)])
        with self.assertRaises(link.NotReady):
            host.sealed_record()
        with self.assertRaises(PairingError):
            host.decode_tlv([Component(Field.INFO, b"test")])
        host.decode_tlv([Component(Field.INFO, b"test"), Component(Field.PUBLIC_KEY, self.key)])
        self.path.write_bytes(host.sealed_record())
        self.assertEqual(wifi_trust.load(self.directory, DIGEST)["peer_public_key"], self.key)
        with self.assertRaises(PairingError):
            host.save_pair_record()

    async def test_trusted_usb_registration_retains_decrypted_peer_key_without_plaintext_record(self):
        device = wifi_trust.USBPairing(Mock(), SERIAL)
        device.peer_alt_irk = self.irk
        identity = [Component(Field.INFO, b"test"), Component(Field.PUBLIC_KEY, self.key)]
        with patch.object(RemotePairingLockdownService, "_save_pair_record_on_peer", return_value=identity):
            await device._save_pair_record_on_peer()
        device.save_pair_record()
        self.assertEqual(list(self.directory.iterdir()), [])
        wifi_trust.save_usb(self.directory, SERIAL, device.sealed_record)
        result = wifi_trust.load(self.directory, DIGEST)
        self.assertEqual(result["peer_public_key"], self.key)
        self.assertNotEqual(
            result["peer_public_key"], device.ed25519_private_key.public_key().public_bytes_raw()
        )
        self.assertEqual(result[PEER_ALT_IRK_KEY], self.irk)

    async def test_library_pair_verify_accepts_only_the_saved_peer_and_this_session(self):
        record = self.enroll()
        service = wifi_trust.VerifiedTunnel(record, "192.0.2.2", 1234, 1)
        message = proof(service.x25519_private_key.public_key(), self.peer)
        with patch.object(
            RemotePairingTunnelService, "_send_receive_pairing_data", side_effect=[message, self.end]
        ) as transport:
            self.assertTrue(await service._validate_pairing())
            self.assertEqual(service.identifier, self.host_id)
            self.assertEqual(transport.await_count, 2)
        another = wifi_trust.VerifiedTunnel(record, "192.0.2.2", 1234, 1)
        with patch.object(
            RemotePairingTunnelService, "_send_receive_pairing_data", return_value=message
        ) as transport:
            with self.assertRaises(wifi_trust.UnverifiedPeer):
                await another._validate_pairing()
            self.assertEqual(transport.await_count, 1)

    async def test_invalid_signature_or_incomplete_identity_stops_before_host_proof(self):
        record = self.enroll()
        for case in ("other", "missing", "truncated", "damaged", "extra"):
            service = wifi_trust.VerifiedTunnel(record, "192.0.2.2", 1234, 1)
            public = service.x25519_private_key.public_key()
            message = proof(public, self.peer)
            replies = {
                "other": proof(public, Ed25519PrivateKey.generate()),
                "missing": encode((Field.STATE, b"\x02")),
                "truncated": message[:-5],
                "damaged": message[:-1] + bytes([message[-1] ^ 1]),
                "extra": message + b"\x01",
            }
            with (
                self.subTest(case=case),
                patch.object(
                    RemotePairingTunnelService, "_send_receive_pairing_data", return_value=replies[case]
                ) as transport,
                self.assertRaises(wifi_trust.UnverifiedPeer),
            ):
                await service._validate_pairing()
            self.assertEqual(transport.await_count, 1)
            self.assertFalse(service._verified)

    async def test_library_change_cannot_skip_verification(self):
        service = wifi_trust.VerifiedTunnel(self.enroll(), "192.0.2.2", 1234, 1)
        with (
            patch.object(RemotePairingTunnelService, "_validate_pairing", return_value=True),
            self.assertRaises(wifi_trust.UnverifiedPeer),
        ):
            await service._validate_pairing()
        with (
            patch.object(RemotePairingTunnelService, "connect", return_value=None),
            patch.object(RemotePairingTunnelService, "close") as close,
            self.assertRaises(wifi_trust.UnverifiedPeer),
        ):
            await wifi_trust.provider(self.directory, SERIAL, ("192.0.2.2", 1234))
        close.assert_awaited_once()

    async def test_provider_requires_both_peer_and_connection_confirmation(self):
        self.enroll()

        async def connect(service, *, autopair):
            self.assertFalse(autopair)
            message = proof(service.x25519_private_key.public_key(), self.peer)
            with patch.object(
                RemotePairingTunnelService, "_send_receive_pairing_data", side_effect=[message, end]
            ):
                await service._validate_pairing()

        with patch.object(RemotePairingTunnelService, "connect", connect):
            end = encode((Field.STATE, b"\x02"))
            with self.assertRaises(wifi_trust.UnverifiedPeer):
                await wifi_trust.provider(self.directory, SERIAL, ("192.0.2.2", 1234))
            end = self.end
            result = await wifi_trust.provider(self.directory, SERIAL, ("192.0.2.2", 1234))
            self.assertTrue(result[0]._verified)

    async def test_rejected_provider_cannot_open_a_session_or_update_an_address(self):
        self.enroll()

        async def addresses(_serial):
            yield "192.0.2.2", 1234

        connection = AsyncMock()
        connection.aopen.side_effect = wifi_trust.UnverifiedPeer("unverified")
        with (
            patch.object(wireless, "addresses", addresses),
            patch.object(wireless, "update_saved_address") as update,
            patch("pymobiledevice3.remote.userspace_tunnel.UserspaceRsdTunnel", return_value=connection),
            self.assertRaises(link.NotReady) as rejected,
        ):
            async with wireless.connect(DIGEST, prepare=AsyncMock()):
                self.fail("opened an unverified session")
        self.assertEqual(rejected.exception.code, Code.IDENTITY)
        connection.aclose.assert_awaited_once()
        update.assert_not_called()
