"""Keep app-owned Wi-Fi identities and authenticate each new RemotePairing transport."""

import plistlib
import re
from stat import S_ISREG
from uuid import uuid4

import pywintypes
import win32crypt
from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pymobiledevice3.exceptions import PairingError
from pymobiledevice3.remote.pair_setup import PairingDataComponentTLVBuf as TLV
from pymobiledevice3.remote.pair_setup import PairingDataComponentType as Field
from pymobiledevice3.remote.tunnel_service import (
    PEER_ALT_IRK_KEY,
    PairableHost,
    RemotePairingLockdownService,
    RemotePairingTunnelService,
)
from PySide6.QtCore import QIODevice, QSaveFile

from iphonedesk.device.link import device_hash
from iphonedesk.device.profile import NotReady
from iphonedesk.diagnostics import Code

MISSING = "Wi-Fi 기기를 확인하려면 케이블 없이 다시 등록하거나 USB로 재등록하세요."
MISMATCH = "등록한 iPhone의 서명을 확인할 수 없어 Wi-Fi 연결을 중단했습니다."
SAVE_FAILED = "이 PC에 Wi-Fi 등록 정보를 저장하지 못했습니다."
_LABEL = "iPhoneDesk Wi-Fi v1"
_NO_UI = 1  # CRYPTPROTECT_UI_FORBIDDEN. Do not use CRYPTPROTECT_LOCAL_MACHINE.
MAX_RECORD = 16 * 1024


def record_path(directory, digest):
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise NotReady(MISSING, code=Code.PAIRING)
    return directory / f"wifi-{digest}.dpapi"


def _validate(record, digest):
    if not isinstance(record, dict):
        raise TypeError
    serial = record["peer_udid"]
    host = record["host_identifier"]
    if (
        not isinstance(serial, str)
        or not serial
        or device_hash(serial) != digest
        or not isinstance(host, str)
        or not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", host, re.IGNORECASE | re.ASCII)
    ):
        raise ValueError
    for field, length in (("private_key", 32), ("peer_public_key", 32), (PEER_ALT_IRK_KEY, 16)):
        data = record[field]
        if not isinstance(data, bytes) or len(data) != length:
            raise ValueError


def seal(serial, host, private_key, peer_key, irk):
    """Serialize only the fields needed for the next connection. No plaintext staging file."""
    digest = device_hash(serial)
    record = {
        "peer_udid": serial,
        "host_identifier": host,
        "private_key": private_key.private_bytes_raw(),
        "peer_public_key": peer_key,
        PEER_ALT_IRK_KEY: irk,
    }
    try:
        _validate(record, digest)
        raw = plistlib.dumps(record, fmt=plistlib.FMT_BINARY)
        return win32crypt.CryptProtectData(raw, _LABEL, bytes.fromhex(digest), None, None, _NO_UI)
    except (ValueError, TypeError, pywintypes.error):
        raise NotReady(SAVE_FAILED, code=Code.PAIRING) from None


def _unseal(data, digest):
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_RECORD:
        raise ValueError
    label, raw = win32crypt.CryptUnprotectData(data, bytes.fromhex(digest), None, None, _NO_UI)
    if label != _LABEL:
        raise ValueError
    record = plistlib.loads(raw, fmt=plistlib.FMT_BINARY)
    _validate(record, digest)
    return record


def load(directory, digest):
    """Never learn a public key from discovery, a legacy plist, or a network reconnect."""
    path = record_path(directory, digest)
    try:
        if not S_ISREG(path.lstat().st_mode):
            raise ValueError
        with path.open("rb") as src:
            return _unseal(src.read(MAX_RECORD + 1), digest)
    except (OSError, ValueError, TypeError, KeyError, plistlib.InvalidFileException, pywintypes.error):
        raise NotReady(MISSING, code=Code.PAIRING) from None


def save_usb(directory, serial, sealed, *, check=None):
    """Only explicit setup on the trusted USB channel can replace an existing record."""
    digest = device_hash(serial)
    try:
        # Validate before the atomic replacement so a failed renewal keeps the working key.
        _unseal(sealed, digest)
    except (ValueError, TypeError, KeyError, plistlib.InvalidFileException, pywintypes.error):
        raise NotReady(SAVE_FAILED, code=Code.PAIRING) from None
    path = record_path(directory, digest)
    directory.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise NotReady(SAVE_FAILED, code=Code.PAIRING)
    dest = QSaveFile(str(path))
    if not dest.open(QIODevice.OpenModeFlag.WriteOnly) or dest.write(sealed) != len(sealed):
        raise NotReady(SAVE_FAILED, code=Code.PAIRING)
    if check is not None:
        check()
    if not dest.commit():
        raise NotReady(SAVE_FAILED, code=Code.PAIRING)


def _peer_key(fields):
    key = fields.get(Field.PUBLIC_KEY)
    if not isinstance(key, bytes) or len(key) != 32 or Field.ERROR in fields:
        raise PairingError("Missing RemotePairing public key")
    return key


class PairingHost(PairableHost):
    """Retain the peer key from the PIN-authenticated M5 that supplies the device info."""

    peer_key = None

    def save_pair_record(self):
        # PairingHost is published only by the reviewed, transactional path in pairing.py.
        raise PairingError("An explicit Wi-Fi enrollment is required")

    def decode_tlv(self, components):
        fields = super().decode_tlv(components)
        # In the pinned library the final decode is the authenticated M5 plaintext.
        # Reset at every decode so an outer message can never provide a fallback key.
        self.peer_key = None
        if Field.INFO in fields and Field.STATE not in fields:
            self.peer_key = _peer_key(fields)
        return fields

    def sealed_record(self):
        return seal(
            self.peer_device.udid,
            self.host_info.identifier,
            self.ed25519_private_key,
            self.peer_key,
            self.peer_device.alt_irk,
        )


class USBPairing(RemotePairingLockdownService):
    """Create an independent pairing over verified USB, preserving records owned by other tools."""

    sealed_record = None

    def __init__(self, service, remote_identifier):
        super().__init__(service, remote_identifier)
        self.identifier = str(uuid4()).upper()

    @property
    def pair_record(self):
        # This enrollment uses a new host identifier. The library must not reuse another host's key.
        return None

    async def _save_pair_record_on_peer(self):
        # The pinned library already authenticated and decrypted the M6 identity on lockdown.
        components = await super()._save_pair_record_on_peer()
        self.peer_key = _peer_key(self.decode_tlv(components))
        return components

    def save_pair_record(self):
        self.sealed_record = seal(
            self.remote_identifier,
            self.identifier,
            self.ed25519_private_key,
            self.peer_key,
            self.peer_alt_irk,
        )


class UnverifiedPeer(PairingError):
    """The responding address did not authenticate as the registered device."""


def _decode(data):
    if not isinstance(data, bytes) or not 0 < len(data) <= 4096:
        raise ValueError
    components = TLV.parse(data)
    # The library parser otherwise tolerates a truncated trailing TLV.
    if TLV.build(components) != data:
        raise ValueError
    fields = RemotePairingTunnelService.decode_tlv(components)
    if Field.ERROR in fields:
        raise ValueError
    return fields


def _verify_peer(response, ephemeral, pinned):
    """Verify Apple Pair Verify M2 before the client releases its own identity in M3."""
    try:
        data = _decode(response)
        if data[Field.STATE] != b"\x02":
            raise ValueError
        peer = data[Field.PUBLIC_KEY]
        secret = ephemeral.exchange(X25519PublicKey.from_public_bytes(peer))
        key = HKDF(
            algorithm=hashes.SHA512(),
            length=32,
            salt=b"Pair-Verify-Encrypt-Salt",
            info=b"Pair-Verify-Encrypt-Info",
        ).derive(secret)
        proof = _decode(ChaCha20Poly1305(key).decrypt(b"\0\0\0\0PV-Msg02", data[Field.ENCRYPTED_DATA], b""))
        identifier = proof[Field.IDENTIFIER]
        if not identifier or len(identifier) > 256:
            raise ValueError
        signed = peer + identifier + ephemeral.public_key().public_bytes_raw()
        Ed25519PublicKey.from_public_bytes(pinned).verify(proof[Field.SIGNATURE], signed)
    except (KeyError, ValueError, TypeError, InvalidSignature, InvalidTag):
        raise UnverifiedPeer(MISMATCH) from None


class VerifiedTunnel(RemotePairingTunnelService):
    """Use the library handshake and transport, adding its missing device signature check."""

    def __init__(self, record, host, port, timeout):
        super().__init__(record["peer_udid"], host, port, connect_timeout=timeout)
        self._record = record
        self._expected = None
        self._verified = False

    @property
    def pair_record(self):
        return self._record

    async def _validate_pairing(self):
        self._verified = False
        self._expected = 2
        try:
            if not await super()._validate_pairing() or self._expected != 0:
                raise UnverifiedPeer(MISMATCH)
            self._verified = True
            return True
        finally:
            self._expected = None

    async def _send_receive_pairing_data(self, request):
        initial = self._expected == 2
        if (
            self._expected not in (2, 4)
            or request.get("kind") != "verifyManualPairing"
            or request.get("startNewSession") is not initial
        ):
            raise UnverifiedPeer(MISMATCH)
        response = await super()._send_receive_pairing_data(request)
        if initial:
            _verify_peer(response, self.x25519_private_key, self._record["peer_public_key"])
            self._expected = 4
        else:
            try:
                if _decode(response)[Field.STATE] != b"\x04":
                    raise ValueError
            except (KeyError, TypeError, ValueError):
                raise UnverifiedPeer(MISMATCH) from None
            self._expected = 0
        return response


async def provider(directory, serial, address):
    from pymobiledevice3.remote.userspace_tunnel import REMOTEPAIRING_CONNECT_TIMEOUT, TunnelProvider

    record = load(directory, device_hash(serial))
    service = VerifiedTunnel(record, *address, REMOTEPAIRING_CONNECT_TIMEOUT)
    try:
        await service.connect(autopair=False)
        if not service._verified:
            raise UnverifiedPeer(MISMATCH)
        return TunnelProvider(service)
    except BaseException:
        await service.close()
        raise
