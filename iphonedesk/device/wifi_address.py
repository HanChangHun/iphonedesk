"""Optional IPv4 hints for the paired phone. A saved address is never an authenticated route."""

import asyncio
import ipaddress
import re
import secrets
import socket
import struct

from pymobiledevice3 import bonjour
from pymobiledevice3.remote.siphash import validate_auth_tag
from PySide6.QtCore import QSettings

from support import STATE

PROFILE = STATE / "wifi-addresses.ini"
PRIVATE_LANS = tuple(ipaddress.ip_network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
SERVICE = bonjour.REMOTEPAIRING_SERVICE_NAME
TIMEOUT = 0.85


def private_address(value):
    if not isinstance(value, str):
        return None
    try:
        host = ipaddress.IPv4Address(value)
    except ValueError:
        return None
    return host if any(host in lan for lan in PRIVATE_LANS) else None


def read(digest):
    if not re.fullmatch("[0-9a-f]{64}", digest) or not PROFILE.is_file():
        return ""
    settings = QSettings(str(PROFILE), QSettings.Format.IniFormat)
    value = settings.value("hosts/" + digest)
    return value if settings.status() == QSettings.Status.NoError and private_address(value) else ""


def save(digest, host):
    """Call only after verifying a user-specified address or an authenticated connection."""
    if not re.fullmatch("[0-9a-f]{64}", digest) or (host != "" and not private_address(host)):
        raise ValueError("Invalid Wi-Fi preference")
    if not host and not PROFILE.is_file():
        return
    settings = QSettings(str(PROFILE), QSettings.Format.IniFormat)
    if host:
        settings.setValue("hosts/" + digest, host)
    else:
        settings.remove("hosts/" + digest)
    settings.sync()
    if settings.status() != QSettings.Status.NoError:
        raise OSError("Could not update the Wi-Fi address")


def local_source(host, routes):
    """Choose the actual outbound interface without sending a packet or resolving names."""
    peer = private_address(host)
    if not peer or peer in routes:
        return None
    sources = {
        source
        for source, net in routes.items()
        if peer in net and peer not in (net.network_address, net.broadcast_address)
    }
    if not sources:
        return None
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
            route.connect((host, bonjour.MDNS_PORT))
            source = ipaddress.ip_address(route.getsockname()[0])
    except (OSError, ValueError):
        return None
    return str(source) if source in sources else None


def verified_port(packet, txid, host, key):
    """Require one fresh DNS-SD answer linking the service, signed identity, target and source IPv4."""
    if not 12 <= len(packet) <= 9000 or len(txid) != 2 or packet[:2] != txid:
        return None
    flags, questions, answers, authority, extra = struct.unpack_from("!5H", packet, 2)
    if flags & 0xFA0F != 0x8000 or questions > 1 or not answers or answers + authority + extra > 128:
        return None
    try:
        records = [
            r
            for r in bonjour.parse_mdns_message(packet)
            if r.get("class") == bonjour.CLASS_IN and r.get("ttl", 0) > 0
        ]
        instances = {
            r["ptrdname"].lower()
            for r in records
            if r["type"] == bonjour.QTYPE_PTR
            and r["name"].lower() == SERVICE
            and r["ptrdname"].lower().endswith("." + SERVICE)
        }
        names = {
            r["name"].lower() for r in records if r["type"] == bonjour.QTYPE_A and r.get("address") == host
        }
        signed = set()
        for record in records:
            name = record["name"].lower()
            if record["type"] != bonjour.QTYPE_TXT or name not in instances:
                continue
            txt = record.get("txt", {})
            identity, tag = txt.get("identifier"), txt.get("authTag")
            if identity and tag and validate_auth_tag(key, identity, tag):
                signed.add(name)
        ports = {
            r["port"]
            for r in records
            if r["type"] == bonjour.QTYPE_SRV
            and r["name"].lower() in signed
            and r["target"].lower() in names
            and 0 < r["port"] <= 65535
        }
    except (KeyError, IndexError, AttributeError, TypeError, ValueError, struct.error, OverflowError):
        return None
    return next(iter(ports)) if len(ports) == 1 else None


async def resolve(digest, host, key, routes):
    source = local_source(host, routes)
    if not source:
        return None
    # A connected, ephemeral UDP socket receives only replies from this host and service port.
    # The query contains the service type, never the device identifier or pairing material.
    txid = (secrets.randbelow(65535) + 1).to_bytes(2, "big")
    query = txid + bonjour.build_query(SERVICE, bonjour.QTYPE_PTR)[2:]
    loop = asyncio.get_running_loop()
    try:
        async with asyncio.timeout(TIMEOUT):
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.setblocking(False)
                sock.bind((source, 0))
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, 1)
                await loop.sock_connect(sock, (host, bonjour.MDNS_PORT))
                await loop.sock_sendall(sock, query)
                for _ in range(4):
                    reply = await loop.sock_recv(sock, 9001)
                    port = verified_port(reply, txid, host, key)
                    if port is not None:
                        return digest, host, port
    except OSError:
        pass
    return None
