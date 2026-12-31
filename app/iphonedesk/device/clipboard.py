"""Explicit paste, screenshots and copies from the iPhone. No history, content logs or background reads of PC data."""

import asyncio
import contextlib
import plistlib
import re
import time
from collections.abc import Callable
from dataclasses import dataclass

import win32clipboard as winclip
from pymobiledevice3.remote.core_device.pasteboard_service import (
    GENERAL_PASTEBOARD,
    PASTEBOARD_CHANGED_NOTIFICATION,
    POLICY_ALL_PROMISED,
    POLICY_ALL_RESOLVED,
    POLICY_PROMISE_SECONDARY,
    PULL_COMMAND,
    PasteboardService,
)
from pymobiledevice3.remote.xpc_message import (
    XpcMessageType,
    XpcWrapper,
    XpcWrapperHeader,
    decode_xpc_object,
)
from pymobiledevice3.services.notification_proxy import NotificationProxyService
from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QImage, QImageReader, QPixmap

from iphonedesk.device.link import MAX_IMAGE, MAX_TEXT, clip_revision, protected_clipboard

TEXT_TYPES = ("public.utf8-plain-text", "public.plain-text", "public.text", "public.url")
IMAGE_TYPES = {
    "public.png": b"png",
    "public.jpeg": b"jpeg",
    "public.heic": b"heic",
    "public.avif": b"avif",
    "org.webmproject.webp": b"webp",
    "com.compuserve.gif": b"gif",
}
SIGNATURES = {b"png": b"\x89PNG\r\n\x1a\n", b"jpeg": b"\xff\xd8\xff", b"webp": b"RIFF", b"gif": b"GIF8"}
MAX_PIXELS = 25_000_000  # Just above the 24 MP photos of an iPhone.
MAX_REPLY = 32 * 1024 * 1024
READ_SECONDS = 5
WHOLE_SECONDS = 8  # For a formatted copy, which arrives with everything it holds.
STUCK_SECONDS = 60
FREE_SECONDS = 4  # Text from the PC has six seconds in all.
LOOK_SECONDS = 3
QUIET_SECONDS = 0.5


def pc_content(mime):
    """Return text or PNG bytes only on an explicit paste or copy command."""
    if mime is None:
        return None
    if mime.hasText() and mime.text():
        return mime.text().replace("\r\n", "\n").replace("\r", "\n")
    if mime.hasImage():
        img = mime.imageData()
        if isinstance(img, QPixmap):
            img = img.toImage()
        if not isinstance(img, QImage) or img.isNull():
            raise ValueError("이미지를 읽을 수 없습니다.")
        if img.width() * img.height() > MAX_PIXELS:
            raise ValueError("이미지가 너무 큽니다. 화면 일부를 복사해 주세요.")
        data = QByteArray()
        buf = QBuffer(data)
        if not buf.open(QIODevice.OpenModeFlag.WriteOnly) or not img.save(buf, "PNG"):
            raise ValueError("PNG로 변환할 수 없습니다.")
        buf.close()
        if len(data) > MAX_IMAGE:
            raise ValueError("PNG 이미지가 8 MB를 넘습니다.")
        return bytes(data)
    return None


@dataclass(frozen=True, repr=False)
class Copy:
    scope: tuple
    sequence: int
    started: float
    text: str = ""
    dib: bytes = b""
    png: bytes = b""


class Unreadable(Exception):
    """A copy that stays on the iPhone. Holds a reason and a type name, never content."""

    def __init__(self, reason, kind=""):
        super().__init__(reason)
        self.reason = reason
        self.kind = re.sub(r"[^\w. -]", "", kind, flags=re.ASCII)[:60]  # Any app can invent a type.


async def pull(pb, policy):
    """Ask for content like pb.get(), but put the reply together once.

    The library joins and parses all of it again for every 16 KB, on the loop that also carries the
    picture and the touches. A web page with many pictures kept it busy for seconds.
    """
    xpc, start = pb.service, XpcWrapperHeader.SIZE
    await xpc.send_request(
        {"command": PULL_COMMAND, "pasteboardName": GENERAL_PASTEBOARD, "dataPolicy": policy},
        wanting_reply=True,
    )
    while True:
        reply, end = bytearray(), start
        while len(reply) < end:
            reply += (await xpc._receive_next_data_frame()).data
            if len(reply) >= start:
                end = start + int.from_bytes(reply[8:16], "little")
                if end > MAX_REPLY:
                    raise Unreadable("size")
        payload = XpcWrapper.parse(bytes(reply)).payload
        if payload is not None and payload.data:
            if payload.type != XpcMessageType.DICTIONARY:
                raise ConnectionError("Unexpected clipboard reply")
            return decode_xpc_object(payload)


def _entry(item, uti):
    entry = item.get("data", {}).get(uti)
    return entry if isinstance(entry, dict) else {}


def choose(header):
    """Pick the text or picture to read from the header alone, as (item, type) pairs.

    Only the first type of an item can be read on its own. Text copied from a web page starts with a
    marker of iOS and has its plain text last, so that needs the whole copy.
    """
    if protected_clipboard(header):
        raise Unreadable("protected")
    items = header["pasteboard"]["items"]
    picks = []
    for at, item in enumerate(items):
        types = item["types"]
        for uti in (*types[:1], *TEXT_TYPES, *IMAGE_TYPES):
            if uti in types and (uti in TEXT_TYPES or uti in IMAGE_TYPES):
                picks.append((at, uti))
                break
    if not picks:
        raise Unreadable("format", next((uti for item in items for uti in item["types"]), ""))
    if len(items) > 1:
        picks = [(at, uti) for at, uti in picks if uti in TEXT_TYPES]
        if not picks:
            raise Unreadable("several")
    for at, uti in picks:
        size = _entry(items[at], uti).get("size")
        if isinstance(size, int) and size > (MAX_TEXT if uti in TEXT_TYPES else MAX_IMAGE):
            raise Unreadable("size")
    return picks


def _text(uti, data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    if not isinstance(data, bytes):
        raise Unreadable("format", uti)
    if len(data) > MAX_TEXT:
        raise Unreadable("size")
    try:
        if uti == "public.url" and data.startswith(b"bplist"):
            parts = plistlib.loads(data)  # Some apps store a link as a list that starts with the address.
            text = parts[0] if isinstance(parts, list) and parts else parts
        else:
            text = data.decode("utf-8")
    except (ValueError, plistlib.InvalidFileException):
        raise Unreadable("format", uti) from None
    if (
        not isinstance(text, str)
        or "\x00" in text
        or (uti == "public.url" and text.lower().startswith("file:"))
    ):
        raise Unreadable("format", uti)
    if "\ufffc" in text:  # Stands for a picture in the text.
        text = text.replace("\ufffc", "")
        if not text.strip():
            raise Unreadable("format")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def decoded_image(raw, fmt):
    """Validate dimensions before decoding. Only give Windows freshly encoded pixels."""
    if fmt in (b"heic", b"avif"):
        from iphonedesk.attachments import LARGE_PICTURE, Unusable, heif

        try:
            image = heif(raw)
        except Unusable as failed:
            if LARGE_PICTURE in failed.args:
                raise Unreadable("size") from None
            return None
    else:
        if not raw.startswith(SIGNATURES[fmt]):
            return None
        buf = QBuffer()
        buf.setData(raw)
        if not buf.open(QIODevice.OpenModeFlag.ReadOnly):
            return None
        reader = QImageReader(buf, fmt)
        reader.setAutoDetectImageFormat(False)
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isEmpty():
            return None
        if size.width() * size.height() > MAX_PIXELS:
            raise Unreadable("size")
        image = reader.read()
    if image.isNull():
        return None
    if image.width() * image.height() > MAX_PIXELS:
        raise Unreadable("size")
    # A BMP file starts with a 14-byte BITMAPFILEHEADER. CF_DIB starts after it.
    bmp = QByteArray()
    out = QBuffer(bmp)
    if not out.open(QIODevice.OpenModeFlag.WriteOnly) or not image.save(out, "BMP"):
        return None
    dib = bytes(bmp)[14:]
    if not dib:
        return None
    png = b""
    if image.hasAlphaChannel():
        encoded = QByteArray()
        dest = QBuffer(encoded)
        if (
            dest.open(QIODevice.OpenModeFlag.WriteOnly)
            and image.save(dest, "PNG")
            and len(encoded) <= MAX_IMAGE
        ):
            png = bytes(encoded)
    return dib, png


async def make_copy(snapshot, scope, sequence):
    picks = choose(snapshot)
    items = snapshot["pasteboard"]["items"]
    if picks[0][1] in TEXT_TYPES:
        found = [_text(uti, _entry(items[at], uti).get("data")) for at, uti in picks]
        text = "\n".join(filter(None, dict.fromkeys(found)))
        if len(text.encode("utf-8")) > MAX_TEXT:
            raise Unreadable("size")
        return Copy(scope, sequence, time.monotonic(), text=text.replace("\n", "\r\n"))
    ((at, uti),) = picks
    data = _entry(items[at], uti).get("data")
    if not isinstance(data, bytes) or not data:
        raise Unreadable("format", uti)
    if len(data) > MAX_IMAGE:
        raise Unreadable("size")
    image = await asyncio.to_thread(decoded_image, data, IMAGE_TYPES[uti])
    if not image:
        raise Unreadable("format", uti)
    return Copy(scope, sequence, time.monotonic(), dib=image[0], png=image[1])


# The clipboard's sequence numbers around the last copy that this app brought from the iPhone.
_ours = (0, 0)


def publish(copy, hwnd):
    """A more recent Windows copy wins, including changes during decoding or a busy clipboard."""
    global _ours
    exclude = winclip.RegisterClipboardFormat("ExcludeClipboardContentFromMonitorProcessing")
    png = winclip.RegisterClipboardFormat("PNG") if copy.png else None
    if not exclude or not (copy.text or copy.dib):
        return False
    winclip.OpenClipboard(hwnd)
    try:
        now = winclip.GetClipboardSequenceNumber()
        # An earlier copy from the iPhone also raises the number. Only a copy made on the PC counts.
        oldest = _ours[0] if now == _ours[1] else now
        if not copy.sequence or not oldest <= copy.sequence <= now:
            return False
        winclip.EmptyClipboard()
        winclip.SetClipboardData(exclude, b"\x00" * 4)
        if copy.text:
            winclip.SetClipboardText(copy.text, winclip.CF_UNICODETEXT)
        else:
            winclip.SetClipboardData(winclip.CF_DIB, copy.dib)
            if png:
                winclip.SetClipboardData(png, copy.png)
    finally:
        winclip.CloseClipboard()
    if copy.scope:
        _ours = oldest, winclip.GetClipboardSequenceNumber()  # Closing raises the number as well.
    return True


def publish_screenshot(data: bytes, hwnd: int, sequence: int, valid: Callable[[], bool]) -> bool:
    """Decode once on the save worker and keep the clipboard sequence from the capture request."""
    if not sequence:
        return False
    try:
        image = decoded_image(data, b"png")
    except Unreadable:
        return False
    if not image:
        return False
    item = Copy((), sequence, time.monotonic(), dib=image[0], png=image[1])
    for delay in (0, 0.045, 0.045, 0.045):
        if delay:
            time.sleep(delay)
        if not valid():
            return False
        try:
            return publish(item, hwnd)
        except winclip.error as exc:
            # Retry only a busy clipboard, never a partially completed write.
            if exc.funcname != "OpenClipboard":
                raise
    return False


class Receiver:
    """A session-scoped listener. Entering a new scope takes a metadata-only baseline."""

    def __init__(self, rsd, cover, token, deliver, refuse, warn):
        self.rsd = rsd
        self.cover = cover
        self.token = token
        self.deliver = deliver
        self.refuse = refuse
        self.warn = warn
        self.changed = asyncio.Event()
        self.ready = asyncio.Event()
        self.ready.set()
        self.news = asyncio.Event()
        self.heard = False
        self.failures = 0
        self.writes = 0
        self.written = float("-inf")
        self.sequence = 0
        self.last = None
        self.reading = None  # What last was, while the content of a new copy is on its way
        self.unread = None
        self.failed = None
        self.latest = None
        # Kinds of formatted copies, by their types, that the iPhone could not send. Such a read blocks
        # its clipboard service for a minute, typing from the PC included, so this share skips them.
        self.stalled = set()
        self.idle = asyncio.Event()  # Not set while a formatted copy keeps that service busy.
        self.idle.set()
        self.blocked = False
        self.check = None

    def scope(self):
        token = self.token()
        if token is not None and self.cover.visible is False and self.cover.awake and not self.cover.standby:
            return token, self.cover.revision
        return None

    async def write(self, request):
        # The input worker serializes all writes, including temporary IME values and restoration.
        # Never delay typing behind an incoming image. An overlapping read is discarded instead.
        self.writes += 1
        self.ready.clear()
        self.last = None
        try:
            reply = await request
            self.last = clip_revision(reply)
            return reply
        finally:
            self.written = time.monotonic()
            self.ready.set()
            if self.last is None:
                self.news.set()  # Take a new baseline now, not from the next copy on the iPhone.

    async def free(self):
        """Wait for a formatted copy to arrive. False if the iPhone cannot take text from the PC now."""
        if not self.blocked:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.idle.wait(), FREE_SECONDS)
        return self.idle.is_set()

    def borrow(self, revision):
        """Typing replaces the iPhone clipboard for a moment. Remember a copy that was not read yet."""
        seen = self.last if self.reading is None else self.reading
        self.unread = seen if seen not in (None, revision) else None

    def give_back(self):
        """That copy is back under a new version. Read it once typing is quiet."""
        if self.unread is not None:
            self.last, self.unread = self.unread, None
            self.news.set()

    def _answered(self):
        if self.check is not None:
            self.check.cancel()
            self.check = None
        self.blocked = False
        self.idle.set()

    async def _look(self, whole):
        """A formatted copy did not arrive. Tell a blocked clipboard service from a slow connection."""
        with contextlib.suppress(Exception):  # Only a silent service is blocked.
            try:
                async with asyncio.timeout(LOOK_SECONDS), PasteboardService(self.rsd) as pb:
                    await pb.get(data_policy=POLICY_ALL_PROMISED)
            except TimeoutError:
                self.stalled.add(whole)
                self.blocked = True
                await asyncio.sleep(STUCK_SECONDS)
        self.check = None
        self._answered()

    def _typing(self):
        return not self.ready.is_set() or time.monotonic() < self.written + QUIET_SECONDS

    async def _quiet(self):
        """Typing borrows the iPhone clipboard for every word. Look once at the end, not after each one."""
        while self._typing():
            await self.ready.wait()
            await asyncio.sleep(max(0, self.written + QUIET_SECONDS - time.monotonic()))

    def notice(self):
        """Remember the newest PC copy at the time of a change. A later one wins over the iPhone."""
        if not (self.news.is_set() and self._typing()):
            self.sequence = winclip.GetClipboardSequenceNumber()
        self.news.set()

    async def read(self, scope):
        if scope is None or self.scope() != scope:
            return
        await self.ready.wait()
        writes, sequence, previous = self.writes, self.sequence, self.last

        def current():
            return self.scope() == scope and self.writes == writes

        if not current():
            return
        whole = None
        try:
            async with asyncio.timeout(READ_SECONDS) as limit, PasteboardService(self.rsd) as pb:
                if not current():
                    return
                header = await pb.get(data_policy=POLICY_ALL_PROMISED)
                self._answered()
                if not current():
                    return
                self.last = clip_revision(header)
                if self.last is None or previous is None or previous == self.last or not sequence:
                    return
                self.reading = previous
                if header["pasteboard"].get("items") == []:
                    return
                picks = choose(header)
                items = [tuple(item["types"]) for item in header["pasteboard"]["items"]]
                if any(items[at][0] != uti for at, uti in picks):
                    whole = tuple(items)
                    if whole in self.stalled:
                        raise Unreadable("format")
                    self.idle.clear()
                    limit.reschedule(asyncio.get_running_loop().time() + WHOLE_SECONDS)
                snapshot = await pull(pb, POLICY_ALL_RESOLVED if whole else POLICY_PROMISE_SECONDARY)
                self.idle.set()
                if not current() or clip_revision(snapshot) != self.last:
                    return
            item = await make_copy(snapshot, scope, sequence)
        except Unreadable as refused:
            if current():
                self.unread = None
                self.refuse(scope, refused.reason, refused.kind)
            return
        except asyncio.CancelledError:
            if current():  # The notifications ended meanwhile. Read this copy after reconnecting.
                self.last = previous
            raise
        except Exception as exc:
            if whole and isinstance(exc, TimeoutError):
                if current():
                    self.unread = None
                    self.refuse(scope, "slow", "")
                return
            if self.last in (None, previous) or not current():
                raise
            if self.failed != self.last:  # Try once more after reconnecting.
                self.failed, self.last = self.last, previous
                raise
            self.unread = None
            self.refuse(scope, "slow", "")
            return
        finally:
            self.reading = None
            if not self.idle.is_set() and self.check is None:
                self.check = asyncio.create_task(self._look(whole))
        if current():
            self.unread = None
            if item.text or item.dib:  # Some apps clear the clipboard with an empty text.
                self.latest = item.started
                self.deliver(item)

    async def watch(self, notifications):
        async for event in notifications.receive_notification():
            if event.get("Name") == PASTEBOARD_CHANGED_NOTIFICATION:
                self.heard = True
                self.notice()
        raise ConnectionError("Notifications ended")

    async def listen(self, scope):
        self.news.clear()
        async with contextlib.AsyncExitStack() as stack:
            async with asyncio.timeout(READ_SECONDS):
                notifications = await stack.enter_async_context(NotificationProxyService(self.rsd))
                await notifications.notify_register_dispatch(PASTEBOARD_CHANGED_NOTIFICATION)
            async with asyncio.TaskGroup() as tasks:
                watcher = tasks.create_task(self.watch(notifications))
                while self.scope() == scope:
                    await self._quiet()
                    self.news.clear()
                    await self.read(scope)
                    self.failures = 0
                    if not self.news.is_set():
                        self.sequence = winclip.GetClipboardSequenceNumber()
                    # Look now and then until a first notification proves that they arrive.
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(self.news.wait(), None if self.heard else LOOK_SECONDS)
                watcher.cancel()

    async def run(self):
        # Never make clipboard availability a condition for keeping the video stream alive.
        self.cover.on_change = self.changed.set
        entered, warned = None, False
        try:
            while True:
                self.changed.clear()
                scope = self.scope()
                if scope is None:
                    await self.changed.wait()
                    continue
                if scope != entered:
                    # Copies made before or during a lock, a pause or AI input stay on the iPhone.
                    entered, self.failures, self.last, self.unread = scope, 0, None, None
                listener = asyncio.create_task(self.listen(scope))
                changed = None
                try:
                    # Many wake-ups change nothing. A restart would lose a copy made at that moment.
                    while self.scope() == scope and not listener.done():
                        changed = asyncio.create_task(self.changed.wait())
                        await asyncio.wait((listener, changed), return_when=asyncio.FIRST_COMPLETED)
                        changed.cancel()
                        self.changed.clear()
                finally:
                    listener.cancel()
                    if changed is not None:
                        changed.cancel()
                    await asyncio.gather(listener, return_exceptions=True)
                if self.scope() == scope:
                    self.failures += 1
                    if self.failures == 2 and not warned:
                        self.warn(scope)
                        warned = True
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(self.changed.wait(), min(self.failures, 10))
        finally:
            self.cover.on_change = None
            if self.check is not None:
                self.check.cancel()
