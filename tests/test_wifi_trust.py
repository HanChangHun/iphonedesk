"""Offline RemotePairing contract tests. All test identities are disposable."""

import asyncio
import contextlib
import socket
import ssl
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pymobiledevice3.remote.pair_setup import PairingDataComponentTLV8 as Component
from pymobiledevice3.remote.tunnel_service import (
    PEER_ALT_IRK_KEY,
    RemotePairingLockdownService,
    RemotePairingTunnelService,
)

from iphonedesk.device import link, wifi_trust, wireless
from iphonedesk.device.wifi_trust import TLV, Field
from iphonedesk.diagnostics import Code
from tests.test_pairing import DIGEST, SERIAL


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

    @contextlib.asynccontextmanager
    async def tunnel(self, port, key=b"K" * 32, host="127.0.0.1"):
        """Open only the encrypted transport of a tunnel to this PC."""

        @contextlib.asynccontextmanager
        async def established(tunnel, _metadata):
            yield tunnel

        service = wifi_trust.VerifiedTunnel(self.enroll(), host, 1234, 1)
        service.encryption_key = key
        with (
            patch.object(service, "create_tcp_listener", return_value={"port": port}),
            patch.object(service, "_established", established),
        ):
            async with service.start_tcp_tunnel() as tunnel:
                yield tunnel

    async def test_tunnel_transport_uses_the_agreed_key_and_closes_without_the_phone(self):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.maximum_version = ssl.TLSVersion.TLSv1_2
        context.set_ciphers("PSK")
        context.set_psk_server_callback(lambda _identity: b"K" * 32)
        done = threading.Event()
        self.addCleanup(done.set)

        def serve(listener):
            for _ in range(2):
                conn, _address = listener.accept()
                with conn, contextlib.suppress(OSError), context.wrap_socket(conn, server_side=True) as tls:
                    tls.sendall(tls.recv(5))
                    done.wait(10)  # Never confirms that the connection has ended.

        for host, family in (("127.0.0.1", socket.AF_INET), ("::1", socket.AF_INET6)):
            done.clear()
            with self.subTest(host=host), socket.create_server((host, 0), family=family) as listener:
                port = listener.getsockname()[1]
                worker = threading.Thread(target=serve, args=(listener,), daemon=True)
                worker.start()
                with self.assertRaises(OSError):
                    async with self.tunnel(port, key=b"X" * 32, host=host):
                        self.fail("Accepted another key")
                async with self.tunnel(port, host=host) as tunnel:
                    tunnel._writer.write(b"hello")
                    self.assertEqual(await tunnel._reader.readexactly(5), b"hello")
                    tunnel._writer.close()
                    async with asyncio.timeout(wifi_trust.CLOSE_TIMEOUT + 2):
                        with contextlib.suppress(OSError):
                            await tunnel._writer.wait_closed()
                done.set()
                await asyncio.to_thread(worker.join, 5)

    async def test_cancelling_while_a_failed_start_is_undone_still_closes_the_connection(self):
        closed = asyncio.Event()

        async def close():
            await asyncio.sleep(0.1)
            closed.set()

        writer = Mock(is_closing=Mock(return_value=False), wait_closed=close)
        task = asyncio.create_task(wifi_trust._Transport(Mock(), writer).stop_tunnel())
        await asyncio.sleep(0.02)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        writer.close.assert_called_once()
        self.assertTrue(closed.is_set())

    async def test_another_server_at_the_address_is_refused_at_once(self):
        service = wifi_trust.VerifiedTunnel(self.enroll(), "192.0.2.2", 1234, 1)
        for data, error in (
            (b"HTTP/1.1 400 Bad Request\r\n\r\n", wifi_trust.UnverifiedPeer),
            (b"RPPairing\x00\x04{}", wifi_trust.ConnectionTerminatedError),
        ):
            service._reader = asyncio.StreamReader()
            service._reader.feed_data(data)
            if error is wifi_trust.ConnectionTerminatedError:
                service._reader.feed_eof()
            with self.subTest(data=data), self.assertRaises(error):
                await asyncio.wait_for(service.receive_response(), 1)
        service._reader = asyncio.StreamReader()
        service._reader.feed_data(b'RPPairing\x00\x08{"a": 1}')
        self.assertEqual(await service.receive_response(), {"a": 1})

    async def test_whatever_another_device_answers_only_ends_this_attempt(self):
        self.enroll()
        for wrong, seen in (
            (AttributeError(), wifi_trust.ConnectionTerminatedError),
            (RecursionError(), wifi_trust.ConnectionTerminatedError),
            (ValueError(), wifi_trust.ConnectionTerminatedError),
            (ConnectionResetError(), ConnectionResetError),
            (wifi_trust.UnverifiedPeer(), wifi_trust.UnverifiedPeer),
            (asyncio.CancelledError(), asyncio.CancelledError),
        ):
            with (
                self.subTest(wrong=wrong),
                patch.object(RemotePairingTunnelService, "connect", side_effect=wrong),
                patch.object(RemotePairingTunnelService, "close") as close,
                self.assertRaises(seen),
            ):
                await wifi_trust.provider(self.directory, SERIAL, ("192.0.2.2", 1234))
            close.assert_awaited_once()

        async def silent(_service, *, autopair):
            await asyncio.Event().wait()

        with (
            patch.object(RemotePairingTunnelService, "connect", silent),
            patch.object(wifi_trust, "VERIFY_TIMEOUT", 0.02),
            self.assertRaises(TimeoutError),
        ):
            await wifi_trust.provider(self.directory, SERIAL, ("192.0.2.2", 1234))

    async def test_phone_that_stops_answering_cannot_block_the_event_loop(self):
        loop = asyncio.get_running_loop()
        sockets = []

        async def silent(sock, _address):
            sockets.append(sock)
            await asyncio.Event().wait()

        with patch.object(loop, "sock_connect", silent):
            with patch.object(wifi_trust, "CONNECT_TIMEOUT", 0.05), self.assertRaises(TimeoutError):
                async with self.tunnel(9):
                    self.fail("Opened without an answer")

            async def wait():
                async with self.tunnel(9):
                    self.fail("Opened without an answer")

            task = asyncio.create_task(wait())
            await asyncio.sleep(0.05)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual([sock.fileno() for sock in sockets], [-1, -1])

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

        async def addresses(_serial, *_args, **_options):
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
