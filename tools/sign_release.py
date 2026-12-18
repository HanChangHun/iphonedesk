"""Sign the Windows update manifest with the publisher's own DPAPI-protected key."""

import argparse
import base64
import hashlib
import json
import os
import sys
from pathlib import Path

import win32crypt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from support import VERSION

KEY_FILE = Path(os.environ["LOCALAPPDATA"]) / "iPhoneDesk Publisher" / "update-key.dpapi"
LABEL = "iPhone Desk release signing key"


def init():
    if KEY_FILE.exists() or (ROOT / "update_key.py").exists():
        raise RuntimeError("A signing identity already exists. Never replace it as part of a build.")
    private = Ed25519PrivateKey.generate()
    protected = win32crypt.CryptProtectData(private.private_bytes_raw(), LABEL, None, None, None, 1)
    KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    with KEY_FILE.open("xb") as out:
        out.write(protected)
    public = base64.b64encode(private.public_key().public_bytes_raw()).decode("ascii")
    with (ROOT / "update_key.py").open("x", encoding="ascii", newline="\n") as out:
        out.write('"""Ed25519 public verification key. Never put signing material in this checkout."""\n\n')
        out.write(f'PUBLIC_KEY = "{public}"\n')
    print("New local signing identity created. Only update_key.py belongs in Git.")


def sign(folder):
    from updates import Download, asset, installer_name, verify

    description, raw = win32crypt.CryptUnprotectData(KEY_FILE.read_bytes(), None, None, None, 1)
    if description != LABEL:
        raise RuntimeError("Wrong local signing identity")
    private = Ed25519PrivateKey.from_private_bytes(raw)
    name = installer_name(VERSION)
    setup = folder / name
    digest = hashlib.sha256(setup.read_bytes()).hexdigest()
    record = Download(VERSION, asset(VERSION, name), setup.stat().st_size, digest)
    data = json.dumps(vars(record), sort_keys=True, separators=(",", ":")).encode("ascii")
    signature = private.sign(data)
    if verify(data, signature, VERSION) != record:
        raise RuntimeError("Manifest does not match the embedded public key")
    for filename, content in (
        ("update.json", data),
        ("update.sig", signature),
        ("SHA256SUMS.txt", f"{digest}  {name}\n".encode("ascii")),
    ):
        with (folder / filename).open("xb") as dst:
            dst.write(content)
    print(name, record.size, digest, "signature verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--init", action="store_true", help="New project only, once, before publishing")
    action.add_argument("--sign", type=Path, help="Directory containing the approved installer")
    args = parser.parse_args()
    if args.init:
        init()
    else:
        sign(args.sign.resolve())
