"""Pictures and files for a chat message, from a paste, a drop or the file dialog.

pick runs on the UI thread and only notes what is there. prepare does the reading on a worker thread. A
message gets a smaller copy of a picture without its metadata, or the text of a file, never a path.
"""

import base64
import io
import math
import os
import re
import struct
import sys
import tempfile
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QBuffer, QFileInfo, QIODevice, QRect, QSize, Qt
from PySide6.QtGui import QColorSpace, QImage, QImageReader, QPainter, QPixmap, QTransform

from iphonedesk.chat_process import run_once
from iphonedesk.commands.files import Refused, decode

MAX_COUNT = 5
MAX_FILE = 50 * 1024 * 1024
MAX_TEXT = 100_000  # For all files of one message
MAX_GUESS = 5 * 1024 * 1024  # A file of an unknown kind to look into while the user waits
MAX_PIXELS = 64_000_000  # Qt refuses a picture over 256 MB, which is this many pixels at 4 bytes.
# Claude shrinks anything larger than this itself: 2,576 px and 4,784 tiles of 28 x 28 px.
MAX_EDGE = 2576
MAX_AREA = 4784 * 28 * 28
# Five of these and the text fit one 8 MB line, and both CLIs send that line back.
MAX_PICTURE = 1_000_000
THUMB = 112
DOCUMENT_SECONDS = 30

QT_FORMATS = {"png", "jpeg", "gif", "webp", "bmp", "ico"}  # Never SVG, which can load other files.
LOSSY = {"jpeg", "webp"}
PICTURES = (
    ".png",
    ".jpg",
    ".jpeg",
    ".jfif",
    ".gif",
    ".webp",
    ".bmp",
    ".ico",
    ".heic",
    ".heif",
    ".avif",
)
DOCUMENTS = (".pdf", ".docx", ".xlsx", ".pptx", ".hwp", ".hwpx", ".rtf", ".doc", ".ppt")
TEXTS = (".txt", ".md", ".csv", ".tsv", ".json", ".log", ".xml", ".yaml", ".html", ".py", ".js")
KNOWN = PICTURES + DOCUMENTS + TEXTS
DOCUMENT_MARKS = (b"%PDF-", b"PK\x03\x04", b"{\\rtf", b"\xd0\xcf\x11\xe0")
OFFER = 'application/x-qt-windows-mime;value="{}"'

LARGE = "파일이 너무 큽니다. 50MB까지 첨부할 수 있습니다."
LARGE_PICTURE = "이미지가 너무 큽니다. 크기를 줄여서 첨부해 주세요."
FOLDER = "폴더는 첨부할 수 없습니다. PC 폴더 접근을 사용해 주세요."
EMPTY = "빈 파일입니다."
MISSING = "파일을 열 수 없습니다."
UNKNOWN = "이 형식은 첨부할 수 없습니다."
BROKEN = "이미지를 열 수 없습니다."
HEIC = "HEIC 사진을 열 수 없습니다. JPEG로 바꿔서 첨부해 주세요."
DAMAGED = "문서를 읽을 수 없습니다."
CUT = "문서가 길어서 앞부분만 첨부했습니다."
BLANK = "글자가 없는 쪽은 첨부하지 못했습니다."
GAPS = "일부 글자가 빠졌을 수 있습니다."
_REFUSALS = {
    "too_large": LARGE,
    "unsupported": UNKNOWN,
    "password": "암호가 걸린 문서는 첨부할 수 없습니다.",
    "protected": "보호된 문서라 내용을 읽을 수 없습니다.",
    "no_text": "문서에서 글자를 찾지 못했습니다. 이미지로 첨부해 주세요.",
}


class Unusable(Exception):
    """A reason to show the user."""


@dataclass(frozen=True, repr=False)
class File:
    """What a message sends: a picture in base64, or the text of a file."""

    name: str
    data: str
    mime: str = ""  # Only for a picture
    note: str = ""  # Tells the AI what is missing.
    warning: str = ""  # Tells the user the same.
    thumb: QImage | None = None


def fits(files):
    """Whether one message can carry these. A line that is too long would end the whole session."""
    return len(files) <= MAX_COUNT and sum(len(file.data) for file in files if not file.mime) <= MAX_TEXT


# What a paste or a drop holds. UI thread only, because Windows may fetch the data on demand.


def _paths(mime):
    return [url.toLocalFile() for url in mime.urls() if url.isLocalFile()] if mime.hasUrls() else []


def _offered(mime):
    """Files without a path as (index, name, size), such as a picture on a web page or a file inside a ZIP."""
    raw = bytes(mime.data(OFFER.format("FileGroupDescriptorW")))
    found = []
    # A count, then 592 bytes for each file with its size and name at the end.
    for i, at in enumerate(range(4, len(raw) - 591, 592)):
        name = raw[at + 72 : at + 592].decode("utf-16-le", "replace").partition("\0")[0].rpartition("\\")[2]
        folder = struct.unpack_from("<I", raw, at + 36)[0] & 0x10  # Its files have entries of their own.
        if name and not folder and not name.lower().endswith(".url"):  # A dragged link
            high, low = struct.unpack_from("<II", raw, at + 64)
            found.append((i, name, high << 32 | low))
    # A dragged mail is a file too, but its text is worth more.
    if mime.hasFormat("text/plain") and not any(name.lower().endswith(KNOWN) for _, name, _ in found):
        return []
    return found


def attachable(mime):
    """Whether a drag could be attached. Look at the kinds only. The data can be large."""
    return bool(_paths(mime) or _offered(mime)) or (mime.hasImage() and not mime.hasFormat("text/plain"))


def pick(mime):
    """What to attach: paths, (name, bytes or problem) pairs or a picture. Nothing means that the text goes in."""
    if paths := _paths(mime):
        return [_keep(path) for path in paths[:MAX_COUNT]] + paths[MAX_COUNT:]
    if offered := _offered(mime):
        return [
            (name, _contents(mime, i, name, size) if n < MAX_COUNT else "")
            for n, (i, name, size) in enumerate(offered)
        ]
    if not mime.hasImage():
        return []
    # Excel and Word offer a picture of the copied text too. hasText is also true for a web address alone.
    text = mime.text().strip() if mime.hasFormat("text/plain") else ""
    if text and not (re.fullmatch(r"https?://\S+", text) and "<img" in mime.html()):
        return []
    image = mime.imageData()
    image = image.toImage() if isinstance(image, QPixmap) else image
    return [image] if isinstance(image, QImage) and not image.isNull() else []


def _contents(mime, index, name, size):
    """This waits for the other program, so don't fetch a film only to refuse it."""
    if not name.lower().endswith(KNOWN) and not 0 < size <= MAX_GUESS:
        return UNKNOWN
    if size > MAX_FILE:
        return LARGE
    return bytes(mime.data(OFFER.format("FileContents") + f";index={index}"))


def _keep(path):
    """A zip program deletes its temporary file when the drop returns, so read that one now."""
    if not path.startswith("//"):
        with suppress(OSError, Unusable):  # prepare finds the same problem and reports it.
            real = Path(os.path.realpath(path))
            if real.is_relative_to(os.path.realpath(tempfile.gettempdir())):
                return real.name, _read(real)
    return path


# Reading and shrinking. Any thread but the UI thread.


def _read(path):
    if path.is_dir():
        raise Unusable(FOLDER)
    if not path.is_file():
        raise Unusable(MISSING)
    if path.stat().st_size > MAX_FILE:
        raise Unusable(LARGE)
    return path.read_bytes()  # Downloads a file that is only in OneDrive. The user chose it.


def load(source):
    """Read a path from pick or the file dialog. Everything else already holds its data."""
    if not isinstance(source, str):
        return source
    info = QFileInfo(source)
    path = Path((info.symLinkTarget() if info.isShortcut() else "") or source)
    try:
        return path.name, _read(path)
    except (OSError, ValueError):
        raise Unusable(MISSING) from None


def prepare(source, started=lambda stop: None):
    """Turn one item into what a message sends. started receives a function that ends a slow document early."""
    source = load(source)
    if isinstance(source, QImage):
        return _finish("", _visible(source), lossless=True)
    name, raw = source
    if isinstance(raw, str):
        raise Unusable(raw)
    if not raw:
        raise Unusable(EMPTY)
    if raw[:1024].lstrip().startswith(DOCUMENT_MARKS):
        return _document(name, raw, started)
    # Text first: a real picture always holds a zero byte, but a note can start with a picture's mark.
    if (text := _decoded(raw)) is not None:
        text = text.replace("\r\n", "\n")
        return _text(name, text[:MAX_TEXT], cut=len(text) > MAX_TEXT, gaps="\ufffd" in text)
    if b"%PDF-" in raw[:1024]:  # Some start with a few other bytes.
        return _document(name, raw, started)
    return _finish(name, *_picture(raw))


def _decoded(raw):
    """The text of a text file, or nothing. A log can be cut in a letter or hold a line in another encoding."""
    # Japanese and Chinese bytes give Korean letters too, but rare ones among Chinese characters.
    sample = raw[:100_000].decode("euc-kr", "replace")
    korean, other = (
        len(re.findall(kind, sample)) for kind in (r"[\uac00-\ud7a3]", r"[\u3131-\u318e\u4e00-\u9fff\ufffd]")
    )
    with suppress(Refused):
        _, codec, text = decode(raw)
        if codec != "cp949" or korean >= other:
            return text
    if b"\0" in raw:
        return None
    found = [raw.decode("utf-8", "replace")]
    if korean > 4 * other:
        found.append(raw.decode("cp949", "replace"))
    text = min(found, key=lambda text: text.count("\ufffd"))
    return text if text.count("\ufffd") * 10 <= len(text) else None


def _text(name, text, *, cut=False, blank=0, pages=0, gaps=False):
    facts = [
        (cut, "Only the beginning is included, because the file is long.", CUT),
        (blank, f"{blank} of {pages} pages have no text. They may be scans.", BLANK),
        (gaps, "Some letters may be missing or unreadable.", GAPS),
    ]
    found = [(note, warning) for true, note, warning in facts if true]
    return File(name, text, note=" ".join(note for note, _ in found), warning=found[0][1] if found else "")


def _document(name, raw, started):
    """Read it in a separate process that can't write files or start programs. See documents.py."""
    helper = str(Path(__file__).with_name("documents.py"))
    lines, _ = run_once(
        [sys.executable, "-I", "-B", "-X", "utf8", helper],
        raw,
        timeout=DOCUMENT_SECONDS,
        started=started,
    )
    reply = lines[-1] if lines else {}  # Nothing comes back from a crash or after the time limit.
    if not reply.get("ok"):
        raise Unusable(_REFUSALS.get(reply.get("error"), DAMAGED))
    return _text(
        name,
        reply["text"],
        cut=reply["truncated"],
        blank=reply.get("blank_pages", 0),
        pages=reply.get("pages", 0),
        gaps=reply.get("gaps", False),
    )


def _fit(width, height):
    """The size to send. Leave a picture that is slightly too large. A small change only blurs text."""
    if width < 1 or height < 1:
        raise Unusable(BROKEN)
    if width * height > MAX_PIXELS:
        raise Unusable(LARGE_PICTURE)
    scale = min(MAX_EDGE / max(width, height), math.sqrt(MAX_AREA / (width * height)))
    if scale > 0.95:
        return QSize(width, height)
    return QSize(max(1, round(width * scale)), max(1, round(height * scale)))


def _picture(raw):
    """Decode close to the final size. Return the picture and whether it had no JPEG noise yet."""
    buffer = QBuffer()
    buffer.setData(raw)
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)  # Without a file name, only the content decides the format.
    kind = bytes(reader.format()).decode()
    if kind not in QT_FORMATS:
        return _shrink(_heif(raw)), False
    reader.setAutoTransform(True)
    size = reader.size()
    if (fit := _fit(size.width(), size.height())) != size:
        reader.setScaledSize(fit)
    image = reader.read()
    if image.isNull():
        raise Unusable(BROKEN)
    return image, kind not in LOSSY


def _heif(raw):
    """HEIC from an iPhone, or AVIF. FFmpeg opens them, while Windows may need a codec from its store."""
    if raw[4:8] != b"ftyp" or raw[8:12] not in (b"heic", b"heix", b"mif1", b"msf1", b"avif"):
        raise Unusable(UNKNOWN)
    import av  # Slow to load, and only these pictures need it.

    head = raw[: 1 << 20]
    sizes = [
        (int.from_bytes(head[at : at + 4]), int.from_bytes(head[at + 4 : at + 8]))
        for at in (box.end() + 4 for box in re.finditer(rb"\0\0\0\x14ispe", head))
    ]
    failed = Unusable(BROKEN if raw[8:12] == b"avif" else HEIC)
    if not sizes:
        raise failed
    width, height = max(sizes, key=math.prod)
    _fit(width, height)
    if b"imir" in head or b"clap" in head:  # A mirrored or cropped picture would come out wrong.
        raise failed
    page = QImage(width, height, QImage.Format.Format_RGB32)
    if page.isNull():
        raise failed
    try:
        with av.open(io.BytesIO(raw)) as photo:
            order = _tiles(head)
            if not order and len(sizes) == len(photo.streams.video) == 1:
                order = [photo.streams.video[0].id]  # Not a grid
            tiles = [stream for stream in photo.streams.video if stream.id in order]
            across, down = tiles[0].codec_context.width, tiles[0].codec_context.height
            columns, rows = math.ceil(width / across), math.ceil(height / down)
            if not len(tiles) == len(order) == columns * rows:
                raise failed
            painter = QPainter(page)
            try:
                for tile in tiles:
                    tile.codec_context.thread_count = 1  # Otherwise every tile starts its own threads.
                for packet in photo.demux(tiles):
                    row, column = divmod(order.index(packet.stream.id), columns)
                    for frame in packet.decode():
                        _paint(painter, frame, column * across, row * down)
            finally:
                painter.end()
    except (av.FFmpegError, IndexError, ValueError, ZeroDivisionError):
        raise failed from None
    turn = re.search(rb"\0\0\0\x09irot(.)", head, re.DOTALL)
    return page.transformed(QTransform().rotate(-90 * (turn[1][0] & 3))) if turn else page


def _tiles(head):
    """An iPhone photo is a grid of small pictures. The file can hold them in any order, so read its list."""
    main = re.search(rb"\0\0\0\x0epitm\0\0\0\0(..)", head, re.DOTALL)
    grid = main and re.search(b"dimg" + re.escape(main[1]) + b"(..)", head, re.DOTALL)
    if not grid:
        return []
    end = grid.end() + 2 * int.from_bytes(grid[1])
    return [int.from_bytes(head[at : at + 2]) for at in range(grid.end(), end, 2)]


def _paint(painter, frame, x, y):
    from av.video.reformatter import ColorRange

    rgb = frame.reformat(format="bgra", dst_color_range=ColorRange.JPEG)
    plane = rgb.planes[0]
    view = QImage(memoryview(plane), rgb.width, rgb.height, plane.line_size, QImage.Format.Format_RGB32)
    painter.drawImage(x, y, view)


def _scaled(image, size, aspect=Qt.AspectRatioMode.IgnoreAspectRatio):
    return image.scaled(size, aspect, Qt.TransformationMode.SmoothTransformation)


def _shrink(image):
    fit = _fit(image.width(), image.height())
    return image if fit == image.size() else _scaled(image, fit)


def _visible(image):
    """A pasted picture. Some programs leave the alpha of every pixel at zero."""
    image = _shrink(image)
    if image.hasAlphaChannel():
        alpha = image.convertToFormat(QImage.Format.Format_Alpha8)
        if not bytes(alpha.constBits()).strip(b"\0"):
            return image.convertToFormat(QImage.Format.Format_RGB32)
    return image


def _finish(name, image, lossless):
    """Draw on a new white picture, so no location, comment, profile or transparency is left."""
    if image.colorSpace().isValid():
        image = image.convertedToColorSpace(QColorSpace(QColorSpace.NamedColorSpace.SRgb))
    page = QImage(image.size(), QImage.Format.Format_RGB32)
    page.fill(Qt.GlobalColor.white)
    painter = QPainter(page)
    painter.drawImage(0, 0, image)
    painter.end()
    mime, data = _encode(page, lossless)
    thumb = _scaled(page, QSize(THUMB, THUMB), Qt.AspectRatioMode.KeepAspectRatioByExpanding)
    corner = QRect((thumb.width() - THUMB) // 2, (thumb.height() - THUMB) // 2, THUMB, THUMB)
    return File(name, base64.b64encode(data).decode("ascii"), mime, thumb=thumb.copy(corner))


def _save(image, kind, quality):
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, kind, quality):
        raise Unusable(BROKEN)
    return bytes(buffer.data())


def _encode(image, lossless):
    # For PNG, 80 means less compression: 3 times faster and about 10% larger than the default.
    if lossless and len(data := _save(image, "PNG", 80)) <= MAX_PICTURE:
        return "image/png", data
    while True:
        # Above 90, Qt keeps full color detail, which colored text needs.
        for quality in (92, 85, 75, 60)[not lossless :]:
            if len(data := _save(image, "JPEG", quality)) <= MAX_PICTURE:
                return "image/jpeg", data
        image = _scaled(image, image.size() * 0.7)
