"""Bonjour search through the mDNS client built into Windows.

Windows already lets its own client receive mDNS. If this app opened UDP 5353 itself, the
firewall would ask again after every update, because each version runs from a new folder.
"""

import asyncio
import ctypes
import ipaddress
import itertools
from collections import defaultdict
from contextlib import suppress
from ctypes import wintypes

from pymobiledevice3.bonjour import (
    QTYPE_A,
    QTYPE_AAAA,
    QTYPE_PTR,
    QTYPE_SRV,
    QTYPE_TXT,
    Address,
    ServiceInstance,
)

BYPASS_CACHE = 0x8  # Windows keeps old answers for over an hour. Only ask who answers now.
# Far more than an iPhone sends, so a hostile reply stays cheap to read.
RECORD_LIMIT = 64
TEXT_LIMIT = 64
ADDRESS_LIMIT = 4


class _Service(ctypes.Structure):
    _fields_ = [
        ("target", ctypes.c_wchar_p),
        ("priority", wintypes.WORD),
        ("weight", wintypes.WORD),
        ("port", wintypes.WORD),
    ]


class _Text(ctypes.Structure):
    _fields_ = [("count", wintypes.DWORD), ("first", ctypes.c_wchar_p)]


class _Data(ctypes.Union):
    _fields_ = [
        ("address", ctypes.c_ubyte * 16),
        ("name", ctypes.c_wchar_p),
        ("service", _Service),
        ("text", _Text),
    ]


class _Record(ctypes.Structure):
    """DNS_RECORDW"""


_Record._fields_ = [
    ("next", ctypes.POINTER(_Record)),
    ("name", ctypes.c_wchar_p),
    ("type", wintypes.WORD),
    ("length", wintypes.WORD),
    ("flags", wintypes.DWORD),
    ("ttl", wintypes.DWORD),
    ("reserved", wintypes.DWORD),
    ("data", _Data),
]


class _Result(ctypes.Structure):
    """DNS_QUERY_RESULT"""

    _fields_ = [
        ("version", wintypes.ULONG),
        ("status", ctypes.c_long),
        ("options", ctypes.c_uint64),
        ("records", ctypes.POINTER(_Record)),
        ("reserved", ctypes.c_void_p),
    ]


_Callback = ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(_Result))


class _Request(ctypes.Structure):
    """MDNS_QUERY_REQUEST"""

    _fields_ = [
        ("version", wintypes.ULONG),
        ("references", wintypes.ULONG),
        ("query", ctypes.c_wchar_p),
        ("type", wintypes.WORD),
        ("options", ctypes.c_uint64),
        ("interface", wintypes.ULONG),
        ("callback", _Callback),
        ("context", ctypes.c_void_p),
        ("answered", wintypes.BOOL),
        ("resends", wintypes.ULONG),
    ]


class _Handle(ctypes.Structure):
    """MDNS_QUERY_HANDLE"""

    _fields_ = [
        ("name", ctypes.c_wchar * 256),
        ("type", wintypes.WORD),
        ("subscription", ctypes.c_void_p),
        ("parameters", ctypes.c_void_p),
        ("state", wintypes.ULONG * 2),
    ]


API = ctypes.WinDLL("dnsapi")
API.DnsStartMulticastQuery.argtypes = ctypes.POINTER(_Request), ctypes.POINTER(_Handle)
API.DnsStopMulticastQuery.argtypes = (ctypes.POINTER(_Handle),)
API.DnsFree.argtypes = ctypes.c_void_p, ctypes.c_int
API.DnsFree.restype = None
FREE_RECORDS = 1

_keys = itertools.count(1)
_searches = {}


def _value(record):
    """Copy the data of one record. Windows frees the original after the callback."""
    kind, data = record.type, record.data
    if kind == QTYPE_PTR:
        return data.name
    if kind == QTYPE_SRV:
        return data.service.target, data.service.port
    if kind == QTYPE_TXT:
        first = ctypes.addressof(data) + _Text.first.offset
        texts = (ctypes.c_wchar_p * min(data.text.count, TEXT_LIMIT)).from_address(first)
        return dict(text.partition("=")[::2] for text in texts if text)
    if kind == QTYPE_A:
        return str(ipaddress.IPv4Address(bytes(data.address[:4])))
    if kind == QTYPE_AAAA:
        return str(ipaddress.IPv6Address(bytes(data.address)))
    return None


def _records(pointer):
    for _ in range(RECORD_LIMIT):
        if not pointer:
            return
        record = pointer.contents
        # A zero lifetime announces that the service is going away.
        if record.name and record.ttl and (value := _value(record)):
            yield record.type, _plain(record.name), value
        pointer = record.next


def _plain(name):
    return (name or "").lower().rstrip(".")


@_Callback
def _answered(key, _handle, result):
    """Runs on a Windows thread, or inside DnsStopMulticastQuery without any records."""
    records = result.contents.records
    if not records:
        return
    try:
        reply = list(_records(records))
    finally:
        API.DnsFree(records, FREE_RECORDS)
    if deliver := _searches.get(key):
        with suppress(RuntimeError):  # The event loop has closed.
            deliver(reply)


def instances(reply, service):
    """Assemble the services in one reply. Never mix replies: another device could have sent the other one."""
    names, routes, texts, hosts = set(), defaultdict(list), {}, defaultdict(list)
    for kind, name, value in reply:
        if kind == QTYPE_PTR and name == service:
            names.add(_plain(value))
        elif kind == QTYPE_SRV:
            routes[name].append((_plain(value[0]), value[1]))
        elif kind == QTYPE_TXT:
            texts[name] = value
        elif kind in (QTYPE_A, QTYPE_AAAA):
            hosts[name].append((kind, value))
    for name in sorted(names):
        for host, port in routes[name]:
            # An IPv6 address is only an alternative for a phone without IPv4.
            known = hosts[host]
            usable = [ip for kind, ip in known if kind == QTYPE_A] or [ip for _, ip in known]
            addresses = [Address(ip, "") for ip in usable[:ADDRESS_LIMIT]]
            yield ServiceInstance(name, host, port, addresses, texts.get(name, {}))


async def browse(service, *, timeout, limit, enough=None):
    """Collect the services that answer within the timeout, or until enough(new services) is true.

    Raise OSError if Windows cannot search.
    """
    service = _plain(service)
    loop, queue, key = asyncio.get_running_loop(), asyncio.Queue(), next(_keys)
    request = _Request(
        version=1, query=service, type=QTYPE_PTR, options=BYPASS_CACHE, callback=_answered, context=key
    )
    handle = _Handle()
    found = []
    _searches[key] = lambda reply: loop.call_soon_threadsafe(queue.put_nowait, reply)
    try:
        if error := API.DnsStartMulticastQuery(ctypes.byref(request), ctypes.byref(handle)):
            raise OSError(error, "Windows could not start the mDNS search")
        try:
            with suppress(TimeoutError):
                async with asyncio.timeout(timeout):
                    for _ in range(limit):
                        services = list(instances(await queue.get(), service))
                        found += services
                        if enough and enough(services):
                            break
        finally:
            API.DnsStopMulticastQuery(ctypes.byref(handle))
    finally:
        del _searches[key]
    return found
