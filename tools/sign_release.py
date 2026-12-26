"""Manage encrypted publisher backups and sign Windows releases on a trusted PC."""

import argparse
import base64
import getpass
import hashlib
import hmac
import json
import os
import sys
import time
import warnings
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4
from zipfile import is_zipfile

import pywintypes
import win32cred
import win32crypt
import win32file
import winerror
from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "app"))
from support import VERSION  # noqa: E402 - direct CLI execution needs the checkout on sys.path

KEY_FILE = Path(os.environ["LOCALAPPDATA"]) / "iPhoneDesk Publisher" / "update-key.dpapi"
LABEL = "iPhone Desk release signing key"
MAGIC = b"iPhone Desk encrypted key v1\x00"
SCRYPT_N = 2**17
MAX_BACKUP = 4096


@dataclass(frozen=True)
class Identity:
    private: Ed25519PrivateKey
    generation: int = 0
    certificate: str = ""

    @property
    def public(self):
        return base64.b64encode(self.private.public_key().public_bytes_raw()).decode("ascii")

    @property
    def path(self):
        return KEY_FILE.with_name("release-key.dpapi") if self.generation else KEY_FILE

    def check(self, initial_pin=None):
        if initial_pin is None:
            from iphonedesk.updates import release_key

            public = release_key(self.generation, self.public, self.certificate)
        elif self.generation == 0 and not self.certificate and self.public == initial_pin:
            public = self.private.public_key()
        else:
            raise ValueError("Unexpected signing identity")
        challenge = b"iPhone Desk backup check\x00" + os.urandom(32)
        public.verify(self.private.sign(challenge), challenge)


def prompt(label, *, new=False):
    if not sys.stdin.isatty():
        raise RuntimeError("Run the publisher tool in an interactive console.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        value = getpass.getpass(label + " passphrase: ").encode("utf-8")
        if new:
            if len(value.decode("utf-8").strip()) < 14:
                raise ValueError("Use at least 14 characters. Prefer a long, unique random passphrase.")
            if not hmac.compare_digest(value, getpass.getpass("Confirm passphrase: ").encode("utf-8")):
                raise ValueError("Passphrases do not match")
        return value


def cipher(secret, salt):
    key = Scrypt(salt=salt, length=32, n=SCRYPT_N, r=8, p=1).derive(secret)
    return AESGCM(key)


def seal(identity, secret):
    salt, nonce = os.urandom(16), os.urandom(12)
    payload = json.dumps(
        [identity.private.private_bytes_raw().hex(), identity.generation, identity.certificate]
    ).encode("ascii")
    return MAGIC + salt + nonce + cipher(secret, salt).encrypt(nonce, payload, MAGIC)


def unseal(blob, secret, initial_pin=None):
    if not blob.startswith(MAGIC) or not len(MAGIC) + 44 < len(blob) <= MAX_BACKUP:
        raise ValueError("Expected a protected key. For an original DPAPI key, run --protect first.")
    data = blob[len(MAGIC) :]
    try:
        payload = cipher(secret, data[:16]).decrypt(data[16:28], data[28:], MAGIC)
    except InvalidTag:
        raise ValueError("Incorrect passphrase or damaged backup") from None
    seed, generation, certificate = json.loads(payload)
    identity = Identity(Ed25519PrivateKey.from_private_bytes(bytes.fromhex(seed)), generation, certificate)
    identity.check(initial_pin)
    return identity


def backup_path(path):
    path = path.absolute()
    if (
        path.suffix.lower() != ".idkey"
        or path.resolve() != path
        or not path.parent.is_dir()
        or not path.drive
        or path.drive.startswith("\\")
        or win32file.GetDriveType(path.anchor) not in (win32file.DRIVE_FIXED, win32file.DRIVE_REMOVABLE)
        or os.path.isreserved(path)
        or path.is_relative_to(ROOT)
        or path.is_relative_to(KEY_FILE.parent)
        or any((parent / ".git").exists() for parent in path.parents)
    ):
        raise ValueError(
            "Choose a separate local offline backup path outside Git and the key directory (*.idkey)"
        )
    return path


def read_backup(path):
    path = backup_path(path)
    if not path.is_file() or path.stat().st_size > MAX_BACKUP:
        raise ValueError("Invalid encrypted backup")
    return path.read_bytes()


def write_new(path, data):
    with path.open("xb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())


def unwrap(protected):
    description, raw = win32crypt.CryptUnprotectData(protected, None, None, None, 1)
    if description != LABEL:
        raise ValueError("Wrong local signing identity")
    return raw


def install(identity, blob, previous=None):
    """Only an explicit migration or rotation may replace the exact local file we read."""
    target = identity.path
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.resolve() != target:
        raise ValueError("Unexpected publisher key path")
    protected = win32crypt.CryptProtectData(blob, LABEL, None, None, None, 1)
    temp = target.with_name(uuid4().hex + ".dpapi")
    write_new(temp, protected)
    try:
        if unwrap(temp.read_bytes()) != blob:
            raise ValueError("Local key failed verification")
        if previous is None:
            # On Windows rename refuses to replace an existing file.
            temp.rename(target)
        else:
            if target.read_bytes() != previous:
                raise RuntimeError("Local key changed while it was being verified")
            os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def provision(identity, path, previous=None, *, initial_pin=None, backup_copy=None):
    identity.check(initial_pin)
    path = backup_path(path)
    if backup_copy is not None:
        backup_copy = backup_path(backup_copy)
        if backup_copy == path:
            raise ValueError("Choose two distinct backup destinations")
    if path.exists() or (backup_copy is not None and backup_copy.exists()):
        raise FileExistsError("Refusing to overwrite an existing backup")
    secret = prompt("New backup and signing", new=True)
    blob = seal(identity, secret)
    write_new(path, blob)
    # Re-read the actual backup and prove possession before changing the local key.
    saved = read_backup(path)
    recovered = unseal(saved, secret, initial_pin)
    if saved != blob or (recovered.public, recovered.generation) != (identity.public, identity.generation):
        raise ValueError("Backup failed verification")
    if backup_copy is not None:
        # Both files must match the verified encrypted backup before replacing a local key.
        write_new(backup_copy, saved)
        if read_backup(backup_copy) != saved:
            raise ValueError("Second backup failed verification")
    install(recovered, saved, previous)


def init(path):
    pin = ROOT / "app" / "iphonedesk" / "update_key.py"
    if KEY_FILE.exists() or pin.exists():
        raise RuntimeError("A signing identity already exists. Never replace it as part of a build.")
    identity = Identity(Ed25519PrivateKey.generate())
    provision(identity, path, initial_pin=identity.public)
    with pin.open("x", encoding="ascii", newline="\n") as out:
        out.write('"""Ed25519 public verification key. Never put signing material in this checkout."""\n\n')
        out.write(f'PUBLIC_KEY = "{identity.public}"\n')


def protect(path, *, backup_copy=None):
    original = KEY_FILE.read_bytes()
    raw = unwrap(original)
    if len(raw) != 32:
        raise ValueError("Expected the original DPAPI signing key. It may already be protected.")
    provision(Identity(Ed25519PrivateKey.from_private_bytes(raw)), path, original, backup_copy=backup_copy)


def recover(path, *, restore=False):
    blob = read_backup(path)
    identity = unseal(blob, prompt("Offline backup"))
    if restore:
        if identity.path.exists():
            raise FileExistsError("Restore requires an empty destination. Existing keys are never replaced.")
        if identity.generation and not KEY_FILE.is_file():
            raise ValueError("Restore the pinned key first")
        install(identity, blob)
    print("Verified signing key generation", identity.generation, "public key", identity.public)
    return identity


def read_local(path, protected=None, *, secret=None):
    raw = unwrap(path.read_bytes() if protected is None else protected)
    if not raw.startswith(MAGIC):
        raise ValueError("Run --protect with an offline backup destination before signing.")
    if secret is None:
        secret = prompt("Pinned key" if path == KEY_FILE else "Release key")
    identity = unseal(raw, secret)
    if identity.path != path:
        raise ValueError("Wrong signing key for this slot")
    return identity


def credential_target(slot):
    from iphonedesk.updates import PUBLIC_KEY

    pin = hashlib.sha256(PUBLIC_KEY.encode("ascii")).hexdigest()[:16]
    return f"iPhone Desk Publisher:{pin}:{slot}"


def saved_passphrase(slot):
    try:
        record = win32cred.CredRead(credential_target(slot), win32cred.CRED_TYPE_GENERIC)
    except pywintypes.error as exc:
        if exc.winerror == winerror.ERROR_NOT_FOUND:
            return None
        raise
    if record["Persist"] != win32cred.CRED_PERSIST_LOCAL_MACHINE or not record["CredentialBlob"]:
        raise ValueError("Unexpected saved credential. Register the signing passphrase again.")
    # pywin32 writes a Unicode string and returns its UTF-16LE bytes.
    try:
        return record["CredentialBlob"].decode("utf-16-le").encode("utf-8")
    except UnicodeError:
        raise ValueError("Invalid saved credential. Register the signing passphrase again.") from None


def remember_passphrase(slot, secret=None):
    path = KEY_FILE if slot == "pinned" else KEY_FILE.with_name("release-key.dpapi")
    if secret is None:
        secret = prompt("Pinned key" if slot == "pinned" else "Release key")
    # Verify the passphrase and the pinned identity before replacing a saved credential.
    read_local(path, secret=secret)
    win32cred.CredWrite(
        {
            "Type": win32cred.CRED_TYPE_GENERIC,
            "TargetName": credential_target(slot),
            "UserName": f"iPhone Desk {slot} key",
            "CredentialBlob": secret.decode("utf-8"),
            "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
        }
    )
    if not hmac.compare_digest(saved_passphrase(slot) or b"", secret):
        raise RuntimeError("Could not verify the saved signing credential.")


def forget_passphrase(slot):
    try:
        win32cred.CredDelete(credential_target(slot), win32cred.CRED_TYPE_GENERIC)
    except pywintypes.error as exc:
        if exc.winerror != winerror.ERROR_NOT_FOUND:
            raise


def rotate(path):
    from iphonedesk.updates import delegation, encode

    root = read_local(KEY_FILE)
    active = KEY_FILE.with_name("release-key.dpapi")
    previous = active.read_bytes() if active.exists() else None
    generation = 1 if previous is None else read_local(active, previous).generation + 1
    private = Ed25519PrivateKey.generate()
    public = encode(private.public_key().public_bytes_raw())
    grant = root.private.sign(delegation(generation, public))
    provision(Identity(private, generation, encode(grant)), path, previous)
    print("Verified release key generation", generation, "public key", public)


def release_proof(data, identity):
    from iphonedesk.updates import PROOF_DOMAIN, PROOF_LIFETIME, canonical, encode, verify_proof

    issued = int(time.time())
    fields = {
        "generation": identity.generation,
        "key": identity.public,
        "certificate": identity.certificate,
        "manifest": hashlib.sha256(data).hexdigest(),
        "issued": issued,
        "expires": issued + PROOF_LIFETIME,
    }
    fields["signature"] = encode(identity.private.sign(PROOF_DOMAIN + canonical(fields)))
    proof = canonical(fields)
    verify_proof(proof, data)
    return proof


def _release_file(path, limit):
    from iphonedesk.updates import regular

    if not regular(path) or not path.is_file() or not 0 < path.stat().st_size <= limit:
        raise ValueError("Missing or invalid " + path.name)
    with path.open("rb") as source:
        return source.read(limit + 1)


def verify_installer(setup):
    """Verify a download locally with only the public key. Never execute the installer."""
    from iphonedesk.updates import (
        LAST_LEGACY,
        PROOF_FILE,
        check_binary,
        installer_name,
        locked_update,
        order,
        verify,
        verify_proof,
    )

    version = setup.name.removeprefix("iPhoneDesk-").removesuffix("-Setup-x64.exe")
    if installer_name(version) != setup.name:
        raise ValueError("Select the installer with its original release filename")

    def read(name, limit):
        return _release_file(setup.parent / name, limit)

    data = read("update.json", 4096)
    record = verify(data, read("update.sig", 64), version)
    proof = None
    if order(version) > order(LAST_LEGACY) or (setup.parent / PROOF_FILE).exists():
        proof = verify_proof(read(PROOF_FILE, 2048), data)
    checksum = f"{record.sha256}  {setup.name}\n".encode("ascii")
    if read("SHA256SUMS.txt", 512) != checksum:
        raise ValueError("Checksum file does not match the signed manifest")
    with locked_update(setup):
        check_binary(read(setup.name, record.size), record)
    _verified(setup, record, proof)
    return record


def _verified(path, record, proof):
    print(path.name, record.size, record.sha256, "verified")
    if proof:
        expires = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(proof["expires"]))
        print("Release key generation", proof["generation"], "proof expires", expires)


def _signing_keys():
    root = read_local(KEY_FILE, secret=saved_passphrase("pinned"))
    active = KEY_FILE.with_name("release-key.dpapi")
    signer = read_local(active, secret=saved_passphrase("release")) if active.exists() else root
    return root, signer


def _archive_record(archive, version, *, signing=False):
    """Hash a locked ZIP in place. Never extract or launch its contents."""
    from iphonedesk.updates import MAX_PORTABLE_SIZE, Download, asset, locked_update, portable_name

    if archive.name != portable_name(version):
        raise ValueError("Select the portable ZIP with its original release filename")
    with locked_update(archive):
        size = archive.stat().st_size
        if not 0 < size <= MAX_PORTABLE_SIZE or not is_zipfile(archive):
            raise ValueError("Invalid portable ZIP")
        with archive.open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
    checksum = archive.with_name(archive.name + ".sha256")
    if signing or checksum.exists():
        line = f"{digest}  {archive.name}".encode("ascii")
        if _release_file(checksum, 512) not in (line + b"\n", line + b"\r\n"):
            raise ValueError("Checksum file does not match the portable ZIP")
    return Download(version, asset(version, archive.name), size, digest)


def verify_archive(archive):
    """Verify the signed portable download with only the public key."""
    from iphonedesk.updates import PORTABLE_FILE, PORTABLE_LIMIT, verify_portable

    version = archive.name.removeprefix("iPhoneDesk-").removesuffix("-Portable-x64.zip")
    raw = _release_file(archive.with_name(PORTABLE_FILE), PORTABLE_LIMIT)
    record, proof = verify_portable(raw, version)
    if _archive_record(archive, version) != record:
        raise ValueError("ZIP does not match its signed record")
    _verified(archive, record, proof)
    return record


def sign_portable(archive):
    """Sign only an explicitly approved release archive. Local builds never require a key."""
    from iphonedesk.updates import PORTABLE_DOMAIN, PORTABLE_FILE, canonical, encode, verify_portable

    path = archive.with_name(PORTABLE_FILE)
    if path.exists():
        raise FileExistsError("Existing portable release files are never replaced.")
    record = _archive_record(archive, VERSION, signing=True)
    data = PORTABLE_DOMAIN + canonical(vars(record))
    root, signer = _signing_keys()
    raw = canonical(
        {
            "archive": vars(record),
            "signature": encode(root.private.sign(data)),
            "proof": json.loads(release_proof(data, signer)),
        }
    )
    if verify_portable(raw, VERSION)[0] != record:
        raise ValueError("Portable release does not match the embedded public key")
    write_new(path, raw)
    if verify_archive(archive) != record:
        raise ValueError("Signed portable ZIP changed")


def sign(folder):
    from iphonedesk.updates import (
        MAX_SIZE,
        PROOF_FILE,
        Download,
        asset,
        canonical,
        check_binary,
        installer_name,
        locked_update,
        verify,
    )

    name = installer_name(VERSION)
    setup = folder / name
    outputs = ("update.json", "update.sig", PROOF_FILE, "SHA256SUMS.txt")
    if any((folder / filename).exists() for filename in outputs):
        raise FileExistsError("Use a fresh output directory. Existing release files are never replaced.")
    with locked_update(setup):
        if not 0 < setup.stat().st_size <= MAX_SIZE:
            raise ValueError("Unexpected installer size")
        executable = setup.read_bytes()
        digest = hashlib.sha256(executable).hexdigest()
        record = Download(VERSION, asset(VERSION, name), len(executable), digest)
        check_binary(executable, record)
        data = canonical(vars(record))
        root, signer = _signing_keys()
        # All shipped clients pin the original key and can skip intermediate releases.
        signature = root.private.sign(data)
        if verify(data, signature, VERSION) != record:
            raise RuntimeError("Manifest does not match the embedded public key")
        proof = release_proof(data, signer)
        hashes = f"{digest}  {name}\n".encode("ascii")
        for filename, content in zip(outputs, (data, signature, proof, hashes), strict=True):
            write_new(folder / filename, content)
    if verify_installer(setup) != record:
        raise ValueError("Signed installer changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--init", type=Path, metavar="BACKUP", help="New projects only, before publishing")
    action.add_argument(
        "--protect", type=Path, metavar="BACKUP", help="Protect the original key after backup"
    )
    parser.add_argument(
        "--backup-copy",
        type=Path,
        metavar="SECOND_BACKUP",
        help="With --protect, write and verify a second encrypted copy before changing the local key",
    )
    action.add_argument("--check-backup", type=Path, help="Verify a backup without changing the local key")
    action.add_argument("--restore", type=Path, help="Recover an absent local key from a verified backup")
    action.add_argument(
        "--rotate", type=Path, metavar="BACKUP", help="Delegate a new release key and back it up"
    )
    action.add_argument("--sign", type=Path, help="Directory containing the approved installer")
    action.add_argument(
        "--sign-portable", type=Path, metavar="ZIP", help="Sign an approved portable release ZIP"
    )
    action.add_argument(
        "--remember-passphrase",
        choices=("pinned", "release"),
        help="Save a verified signing passphrase in Windows Credential Manager on this PC",
    )
    action.add_argument(
        "--forget-passphrase",
        choices=("pinned", "release"),
        help="Remove the saved signing passphrase without changing the key or backup",
    )
    action.add_argument(
        "--verify",
        type=Path,
        metavar="FILE",
        help="Check an installer or portable ZIP and its release files offline",
    )
    args = parser.parse_args()
    if args.backup_copy and not args.protect:
        parser.error("--backup-copy requires --protect")
    if args.verify:
        verify = verify_archive if args.verify.suffix.lower() == ".zip" else verify_installer
        # Collapse ".." in a CLI path without following links before the regular-file checks.
        verify(Path(os.path.abspath(args.verify)))
    elif args.sign_portable:
        sign_portable(Path(os.path.abspath(args.sign_portable)))
    elif args.remember_passphrase:
        remember_passphrase(args.remember_passphrase)
        print("Saved and verified the signing passphrase for this Windows account on this PC.")
    elif args.forget_passphrase:
        forget_passphrase(args.forget_passphrase)
        print("The signing passphrase is no longer saved for this Windows account.")
    elif args.sign:
        sign(args.sign.resolve())
    elif args.check_backup or args.restore:
        recover(args.check_backup or args.restore, restore=bool(args.restore))
    elif args.protect:
        destinations = [KEY_FILE, args.protect]
        if args.backup_copy:
            destinations.append(args.backup_copy)
        if len({p.absolute().drive.casefold() for p in destinations}) < len(destinations):
            print(
                "Warning: some copies share a drive. Keep a verified copy on separate media.", file=sys.stderr
            )
        protect(args.protect, backup_copy=args.backup_copy)
        print("Verified backup. The pinned key now requires both DPAPI and a passphrase.")
    elif args.rotate:
        rotate(args.rotate)
    else:
        init(args.init)
        print("New signing identity created and backed up. Only iphonedesk/update_key.py belongs in Git.")


if __name__ == "__main__":
    try:
        main()
    except (
        EOFError,
        getpass.GetPassWarning,
        InvalidSignature,
        OSError,
        RuntimeError,
        ValueError,
        pywintypes.error,
    ) as exc:
        sys.exit(f"Publisher operation failed. {exc or 'Check the signing identity.'}")
