"""Text of one attached document: PDF, Word, Excel, PowerPoint, RTF, HWP or HWPX.

iphonedesk.attachments runs this file as a process of its own, so a broken or hostile document can't hurt
the app. The document comes on standard input, never as a path. One JSON line goes back:
{"ok": true, "kind": "pdf", "text": "...", "truncated": false, "pages": 3, "blank_pages": 0}
A PDF whose text may lack some Korean letters also has "gaps": true.
{"ok": false, "error": "password"}
"""

import io
import json
import posixpath
import re
import struct
import sys
import unicodedata
import zipfile
import zlib
from contextlib import suppress
from datetime import datetime, timedelta
from xml.parsers import expat

MAX_TEXT = 100_000
MAX_UNPACKED = 200 * 1024 * 1024  # For all parts read from one document. A zip bomb stops here.
MAX_ENTRIES = 20_000
MAX_MEMORY = 1024 * 1024 * 1024
MAX_CELL = 32767  # The most that Excel keeps in one cell.
MAX_GAP = 50  # Empty cells kept in a row, so columns stay aligned without writing 16,384 tabs.

# Filters that come with Windows 11. Name them directly: another PDF app can replace the registered one.
PDF = "{6C337B26-3E38-4F98-813B-FBA18BAB64F5}"  # Windows.Data.Pdf.dll
RTF = "{E2403E98-663B-4DF6-B234-687789DB8560}"  # rtffilt.dll
OFFICE = "{F07F3920-7B8C-11CF-9BE8-00AA004B9986}"  # OffFilt.dll. Good for .doc and .ppt, poor for .xls.
_CONTENTS = "{B725F130-47EF-101A-A5F1-02608C9EEBAC}", 19
_DAMAGE = (
    zipfile.BadZipFile,
    zlib.error,
    expat.ExpatError,
    struct.error,
    EOFError,
    LookupError,
    ValueError,
    RuntimeError,
)


class Refused(Exception):
    """One of: too_large, unsupported, password, protected, no_text, damaged."""


class _Full(Exception):
    """Enough text, or too much data. What was read so far is still useful."""


class _Text:
    """Collect text up to a limit."""

    def __init__(self, limit):
        self.parts = []
        self.room = limit

    def add(self, value):
        self.parts.append(value[: self.room])
        self.room -= len(value)
        if self.room < 0:
            raise _Full

    def __str__(self):
        return "".join(self.parts)


# Office Open XML and HWPX


class _Package:
    """Parts of a zip document, read as a stream. Nothing is written to disk."""

    def __init__(self, raw):
        self.zip = zipfile.ZipFile(io.BytesIO(raw))
        self.names = {name.lower(): name for name in self.zip.namelist()}
        if len(self.names) > MAX_ENTRIES:
            raise Refused("damaged")
        self.room = MAX_UNPACKED

    def __contains__(self, name):
        return name.lower() in self.names

    def read(self, name, start, end=lambda tag: None, data=None):
        """Call back with local names. A DTD is refused, so entities can't expand or point outside.

        A slide has two attributes with the local name id. The one for a relationship is called rel.
        """

        def short(name):
            return "rel" if name.endswith("/relationships id") else name.rpartition(" ")[2]

        def refuse(*_):
            raise Refused("damaged")

        parser = expat.ParserCreate(namespace_separator=" ")
        parser.buffer_text = True
        parser.StartDoctypeDeclHandler = refuse
        parser.StartElementHandler = lambda tag, attributes: start(
            short(tag), {short(key): value for key, value in attributes.items()}
        )
        parser.EndElementHandler = lambda tag: end(short(tag))
        if data:
            parser.CharacterDataHandler = data
        with self.zip.open(self.names[name.lower()]) as part:
            while chunk := part.read(1 << 16):
                self.room -= len(chunk)
                if self.room < 0:
                    raise _Full
                parser.Parse(chunk, False)
        parser.Parse(b"", True)

    def links(self, name):
        """Relationship ids of a part, as (type, target part)."""
        folder, _, file = name.rpartition("/")
        found = {}

        def start(tag, attributes):
            if tag == "Relationship" and attributes.get("TargetMode") != "External":
                target = posixpath.normpath(posixpath.join("/" + folder, attributes["Target"])).lstrip("/")
                found[attributes["Id"]] = attributes["Type"].rpartition("/")[2], target

        rels = f"{folder}/_rels/{file}.rels".lstrip("/")
        if rels in self:
            self.read(rels, start)
        return found


class _Flow:
    """Paragraphs and tables. Word, PowerPoint and HWPX share these local tag names."""

    TEXT = ("t", "script")  # script is a formula in HWPX.
    BREAKS = ("br", "cr", "lineBreak")
    # Settings that reuse names such as tab, older copies of the same text box, and slide numbers.
    SKIP = ("pPr", "rPr", "tblPr", "trPr", "tcPr", "sectPr", "secPr", "Fallback", "moveFrom", "fld")

    def __init__(self, text):
        self.text = text
        self.stack = [[]]  # Open rows and cells. A cell can hold another table.
        self.skipped = self.inside = 0

    def start(self, tag, _):
        if self.skipped or tag in self.SKIP:
            self.skipped += 1
        elif tag in ("tr", "tc"):
            self.stack.append([])
        elif tag in self.TEXT:
            self.inside += 1
        elif tag == "tab":
            self.add("\t")
        elif tag in self.BREAKS:
            self.add("\n")
        elif tag in ("nbSpace", "fwSpace"):
            self.add(" ")
        elif tag in ("hyphen", "noBreakHyphen"):
            self.add("-")

    def data(self, value):
        if self.inside and not self.skipped:
            self.add(value)

    def end(self, tag):
        if self.skipped:
            self.skipped -= 1
        elif tag == "tc":
            cell = "".join(self.stack.pop()).strip()
            self.stack[-1].append(cell)
        elif tag == "tr":
            row = "\t".join(self.stack.pop())
            self.stack[-1].append(row + "\n")
        elif tag in self.TEXT:
            self.inside -= 1
        elif tag == "p":
            self.add("\n")

    def add(self, value):
        self.stack[-1].append(value)
        self.text.room -= len(value)
        if self.text.room < 0:
            raise _Full

    def read(self, package, name):
        try:
            package.read(name, self.start, self.end, self.data)
        finally:  # Keep an unfinished table when the limit is reached.
            self.text.parts.extend("".join(level) for level in self.stack)


def _section(package, name, text, label):
    """Add a part under a label, unless it holds no text."""
    before = len(text.parts)
    _Flow(text).read(package, name)
    if "".join(text.parts[before:]).strip():
        text.parts.insert(before, f"\n[{label}]\n")


def _word(package, main, text, about):
    _Flow(text).read(package, main)
    for kind, target in package.links(main).values():
        if kind in ("footnotes", "endnotes", "comments") and target in package:
            _section(package, target, text, kind.capitalize())


def _slides(package, main, text, about):
    order = []
    links = package.links(main)

    def start(tag, attributes):
        if tag == "sldId" and "rel" in attributes:  # A list of sections repeats these without the link.
            order.append(links[attributes["rel"]][1])

    package.read(main, start)
    about["pages"] = len(order)
    for number, name in enumerate(order, start=1):
        text.add(f"\n[Slide {number}]\n")
        _Flow(text).read(package, name)
        for kind, target in package.links(name).values():
            if kind in ("notesSlide", "diagramData") and target in package:
                _section(package, target, text, "Notes" if kind == "notesSlide" else "Diagram")


def _date_styles(package, name):
    """Cell styles that show a number as a date or time, or as hours that go on past 24."""
    dates = {*range(14, 23), *range(27, 37), *range(45, 48), *range(50, 59)}
    spans = {45, 46, 47}
    styles, inside = [], False

    def start(tag, attributes):
        nonlocal inside
        if tag == "numFmt":
            code = re.sub(r'"[^"]*"|\\.', "", attributes["formatCode"])
            if re.search(r"\[(h+|m+|s+)\]", code, re.IGNORECASE):
                spans.add(int(attributes["numFmtId"]))
            code = re.sub(r"\[[^\]]*\]", "", code)
            if re.fullmatch("[^ydh]*s[^ydh]*", code, re.IGNORECASE) and "General" not in code:  # mm:ss
                spans.add(int(attributes["numFmtId"]))
            if re.search("[ymdhs]", code, re.IGNORECASE) and "General" not in code:
                dates.add(int(attributes["numFmtId"]))
        elif tag == "cellXfs":
            inside = True
        elif tag == "xf" and inside:
            number = int(attributes.get("numFmtId", 0))
            styles.append("span" if number in spans else number in dates)

    def end(tag):
        nonlocal inside
        inside = inside and tag != "cellXfs"

    package.read(name, start, end)
    return styles


def _shown(value, date, epoch):
    try:
        number = float(value)
        if not date:
            return format(number, ".15g") if "." in value else value
        if date == "span":
            total = round(abs(number) * 86400)  # With seconds, so that 25:00 can't mean two things.
            return "-" * (number < 0) + f"{total // 3600}:{total % 3600 // 60:02}:{total % 60:02}"
        moment = epoch + timedelta(seconds=round(number * 86400))
    except (ValueError, OverflowError):
        return value
    if 0 <= number < 1:
        return moment.strftime("%H:%M:%S").removesuffix(":00")
    return moment.strftime("%Y-%m-%d %H:%M:%S").removesuffix(":00").removesuffix(" 00:00")


def _column(reference):
    column = 0
    for letter in re.match("[A-Z]*", reference)[0]:
        column = column * 26 + ord(letter) - 64
    return column


class _Strings:
    """Shared cell texts of a workbook, without the reading aids above Chinese characters."""

    def __init__(self, package, name):
        self.found = []
        self.inside = self.aid = False
        if name:
            package.read(name, self.start, self.end, self.data)

    def start(self, tag, _):
        if tag == "si":
            self.found.append("")
        elif tag == "rPh":
            self.aid = True
        self.inside = tag == "t" and not self.aid

    def end(self, tag):
        self.inside = False
        if tag == "rPh":
            self.aid = False

    def data(self, value):
        if self.inside and len(self.found[-1]) < MAX_CELL:
            self.found[-1] += value


class _Sheet:
    """Rows of one worksheet as tab-separated text."""

    def __init__(self, text, strings, dates, epoch):
        self.text, self.strings, self.dates, self.epoch = text, strings, dates, epoch
        self.row, self.last = [], 0
        self.cell, self.values, self.part = {}, {}, None

    def start(self, tag, attributes):
        if tag == "row":
            self.row, self.last = [], 0
        elif tag == "c":
            self.cell, self.values = attributes, {}
        self.part = tag if tag in ("v", "t", "f") else None

    def data(self, value):
        if self.part and len(before := self.values.get(self.part, "")) < MAX_CELL:
            self.values[self.part] = before + value

    def end(self, tag):
        self.part = None
        if tag == "c" and (value := self.value()):
            column = _column(self.cell.get("r", "")) or self.last + 1
            self.row.append("\t" * min(column - self.last - (not self.row), MAX_GAP) + value)
            self.last = column
        elif tag == "row" and self.row:
            self.text.add("".join(self.row) + "\n")

    def value(self):
        kind, value = self.cell.get("t", "n"), self.values.get("v")
        if kind == "s" and value:
            return self.strings[int(value)].replace("\n", " ")
        if kind == "inlineStr":
            return self.values.get("t", "").replace("\n", " ")
        if value is None:  # Some tools save a formula without its result.
            return "=" + self.values["f"] if "f" in self.values else ""
        if kind == "b":
            return "TRUE" if value == "1" else "FALSE"
        style = int(self.cell.get("s", 0))
        date = style < len(self.dates) and self.dates[style]
        return _shown(value, date, self.epoch) if kind == "n" else value.replace("\n", " ")


def _workbook(package, main, text, about):
    sheets, epoch = [], datetime(1899, 12, 30)

    def start(tag, attributes):
        nonlocal epoch
        if tag == "sheet":
            sheets.append(attributes)
        elif tag == "workbookPr" and attributes.get("date1904") in ("1", "true"):
            epoch = datetime(1904, 1, 1)

    package.read(main, start)
    about["pages"] = len(sheets)
    links = package.links(main)
    parts = {kind: target for kind, target in links.values() if target in package}
    strings = _Strings(package, parts.get("sharedStrings")).found
    dates = _date_styles(package, parts["styles"]) if "styles" in parts else []
    for sheet in sheets:
        kind, target = links[sheet["rel"]]
        if kind == "worksheet":
            hidden = "" if sheet.get("state", "visible") == "visible" else ", hidden"
            text.add(f"\n[Sheet: {sheet['name']}{hidden}]\n")
            rows = _Sheet(text, strings, dates, epoch)
            package.read(target, rows.start, rows.end, rows.data)


def _zipped(raw, text, about):
    package = _Package(raw)
    if "contents/content.hpf" in package:
        if "meta-inf/manifest.xml" in package:
            tags = []
            package.read("meta-inf/manifest.xml", lambda tag, _: tags.append(tag))
            if "encryption-data" in tags:
                raise Refused("password")
        sections = [m for name in package.names if (m := re.fullmatch(r"contents/section(\d+)\.xml", name))]
        about["kind"] = "hwpx"
        for section in sorted(sections, key=lambda found: int(found[1])):
            _Flow(text).read(package, section[0])
        return
    readers = {
        b"document": ("docx", _word),
        b"workbook": ("xlsx", _workbook),
        b"presentation": ("pptx", _slides),
    }
    for kind, main in package.links("").values():
        if kind == "officeDocument" and main in package:
            with package.zip.open(package.names[main.lower()]) as part:
                root = re.search(rb"<(?:\w+:)?(document|workbook|presentation)[\s>]", part.read(4096))
            if root:
                about["kind"], read = readers[root[1]]
                return read(package, main, text, about)
    raise Refused("unsupported")


# HWP 5


def _records(data):
    at = 0
    while at + 4 <= len(data):
        (header,) = struct.unpack_from("<I", data, at)
        size, at = header >> 20, at + 4
        if size == 0xFFF:
            (size,) = struct.unpack_from("<I", data, at)
            at += 4
        yield header & 0x3FF, header >> 10 & 0x3FF, data[at : at + size]
        at += size


def _paragraph(data):
    """Paragraph text. Most control characters carry seven more words of settings."""
    units, out, at = memoryview(data[: len(data) & ~1]).cast("H"), [], 0
    while at < len(units):
        code = units[at]
        if code >= 32:
            end = at
            while end < len(units) and units[end] >= 32:
                end += 1
            out.append(data[at * 2 : end * 2].decode("utf-16-le", "replace"))
            at = end
            continue
        out.append({9: "\t", 10: "\n", 24: "-", 30: " ", 31: " "}.get(code, ""))
        at += 1 if code in (0, 10, 13) or code >= 24 else 8
    return "".join(out)


def _hwp_section(data, text):
    tables = []  # Record level of each open table and the row being written.
    joint = ""  # A tab or line break that waits for the next paragraph.
    for tag, level, body in _records(data):
        while tables and level <= tables[-1][0]:
            tables.pop()
            joint = "\n"
        if tag == 71 and body[:4] == b" lbt":
            tables.append([level, -1])
            joint = "\n"
        elif tag == 72 and tables and level == tables[-1][0] + 1 and len(body) >= 12:
            row = struct.unpack_from("<H", body, 10)[0]
            joint = joint.rstrip("\n") + "\t" if row == tables[-1][1] else "\n"
            tables[-1][1] = row
        elif tag == 67 and (line := _paragraph(body)):
            text.add(joint + line)
            joint = "\n"


def _hwp(storage, text):
    import pythoncom
    from win32com import storagecon

    mode = storagecon.STGM_READ | storagecon.STGM_SHARE_EXCLUSIVE

    def stream(folder, name):
        found = folder.OpenStream(name, None, mode)
        return found.Read(found.Stat()[2])

    flags = struct.unpack_from("<I", stream(storage, "FileHeader"), 36)[0]
    if flags & 2:
        raise Refused("password")
    if flags & 0x514:  # A distribution copy, or encrypted with a certificate or DRM.
        raise Refused("protected")
    body, number, room = storage.OpenStorage("BodyText", None, mode, None, 0), 0, MAX_UNPACKED
    while True:
        try:
            data = stream(body, f"Section{number}")
        except pythoncom.com_error:
            break
        if flags & 1:
            data = zlib.decompressobj(-15).decompress(data, room)
            room -= len(data)
            if room <= 0:
                raise _Full
        _hwp_section(data, text)
        text.add("\n")
        number += 1


# Windows filters


def _filter(raw, clsid, text, about):
    """Read with a Windows search filter. A PDF gives one piece of text for each page, even a blank one."""
    import pythoncom
    import pywintypes
    from win32com.ifilter import ifilter, ifiltercon

    stream = pythoncom.CreateStreamOnHGlobal()
    stream.Write(raw)
    stream.Seek(0, 0)
    item = pythoncom.CoCreateInstance(
        pywintypes.IID(clsid), None, pythoncom.CLSCTX_INPROC_SERVER, pythoncom.IID_IPersistStream
    )
    item.Load(stream)
    source = item.QueryInterface(ifilter.IID_IFilter)
    # Without the last flag, the RTF and Office filters return nothing.
    source.Init(
        ifiltercon.IFILTER_INIT_CANON_PARAGRAPHS
        | ifiltercon.IFILTER_INIT_HARD_LINE_BREAKS
        | ifiltercon.IFILTER_INIT_APPLY_INDEX_ATTRIBUTES
    )
    contents = pywintypes.IID(_CONTENTS[0]), _CONTENTS[1]
    failures = 0
    if clsid == PDF:
        about.update(pages=0, blank_pages=0)
    while failures < 100:
        try:
            _, joint, kind, _, attribute, *_ = source.GetChunk()
        except pythoncom.com_error as error:
            if error.hresult in (
                ifiltercon.FILTER_E_EMBEDDING_UNAVAILABLE,
                ifiltercon.FILTER_E_LINK_UNAVAILABLE,
            ):
                failures += 1
                continue
            if error.hresult == ifiltercon.FILTER_E_END_OF_CHUNKS:
                break
            raise
        if not kind & ifiltercon.CHUNK_TEXT or attribute != contents:
            continue
        found = ""
        with suppress(pythoncom.com_error):  # The end of this chunk is an error too.
            while len(found) <= text.room:
                found += source.GetText()
        if clsid == PDF:
            about["pages"] += 1
            about["blank_pages"] += not found.strip()
            # It writes a tab for a gap between words and a space for a line break.
            text.add(f"\n[Page {about['pages']}]\n" + re.sub("[\t ]+", " ", found).strip() + "\n")
        else:
            text.add(("\n" if joint >= ifiltercon.CHUNK_EOP else "") + found)


def _compound(raw, text, about):
    """The container of HWP 5, old Office files and password-protected new ones."""
    import pythoncom
    from win32com import storagecon

    memory = pythoncom.CreateILockBytesOnHGlobal()
    memory.WriteAt(0, raw)
    storage = pythoncom.StgOpenStorageOnILockBytes(
        memory, None, storagecon.STGM_READ | storagecon.STGM_SHARE_EXCLUSIVE, None, 0
    )
    names = {entry[0] for entry in storage.EnumElements(0, None, 0)}
    if "EncryptedPackage" in names:
        raise Refused("password")
    if {"FileHeader", "BodyText"} <= names:
        about["kind"] = "hwp"
        _hwp(storage, text)
    elif names & {"WordDocument", "PowerPoint Document"}:
        about["kind"] = "doc" if "WordDocument" in names else "ppt"
        _filter(raw, OFFICE, text, about)
    else:
        raise Refused("unsupported")


def _tidy(text):
    text = text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
    text = re.sub("\ufff9\r?|\ufffb", "", text)  # Table rows in RTF.
    text = re.sub(r"\r\n?|[\v\f\x1e\u2028\u2029]", "\n", text).replace("\a", "\t").replace("\uf0b7", "\u2022")
    text = re.sub(r"[\0-\x08\x0e-\x1f]", "", text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    return unicodedata.normalize("NFC", re.sub(r"\n{3,}", "\n\n", text)).strip()


def extract(raw, limit=MAX_TEXT):
    """Return kind, text and what is known about the pages. Judge by content, because names can be wrong."""
    text, about, truncated = _Text(limit), {}, False
    try:
        if b"%PDF-" in raw[:1024]:
            about["kind"] = "pdf"
            # Without a Unicode table in the file, Windows leaves out 210 syllables such as 글 and 였.
            if re.search(rb"/(KSC|UniKS)[\w-]*-[HV]\b", raw) and b"/ToUnicode" not in raw:
                about["gaps"] = True
            _filter(raw, PDF, text, about)
        elif raw.startswith(b"PK\x03\x04"):
            _zipped(raw, text, about)
        elif raw.startswith(b"{\\rtf"):
            about["kind"] = "rtf"
            _filter(raw, RTF, text, about)
        elif raw.startswith(b"\xd0\xcf\x11\xe0"):
            _compound(raw, text, about)
        else:
            raise Refused("unsupported")
    except _Full:
        truncated = True
    except _DAMAGE:
        raise Refused("damaged") from None
    value = _tidy(str(text))
    if not re.sub(r"\[(Page|Slide|Sheet)[^\n]*\]", "", value).strip():
        raise Refused("too_large" if truncated else "no_text")
    return {**about, "text": value[:limit], "truncated": truncated}


def _confine():
    """Give up what a document never needs: more memory, new processes and writing to the user's files."""
    import win32api
    import win32con
    import win32job
    import win32security

    win32api.SetErrorMode(win32con.SEM_FAILCRITICALERRORS | win32con.SEM_NOGPFAULTERRORBOX)
    job = win32job.CreateJobObject(None, "")
    level = win32job.JobObjectExtendedLimitInformation
    limits = win32job.QueryInformationJobObject(job, level)
    limits["ProcessMemoryLimit"] = MAX_MEMORY
    limits["BasicLimitInformation"]["ActiveProcessLimit"] = 1
    limits["BasicLimitInformation"]["LimitFlags"] = (
        win32job.JOB_OBJECT_LIMIT_PROCESS_MEMORY
        | win32job.JOB_OBJECT_LIMIT_ACTIVE_PROCESS
        | win32job.JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION
    )
    win32job.SetInformationJobObject(job, level, limits)
    win32job.AssignProcessToJobObject(job, win32api.GetCurrentProcess())
    token = win32security.OpenProcessToken(
        win32api.GetCurrentProcess(), win32con.TOKEN_QUERY | win32con.TOKEN_ADJUST_DEFAULT
    )
    low = win32security.ConvertStringSidToSid("S-1-16-4096")
    win32security.SetTokenInformation(token, win32security.TokenIntegrityLevel, (low, 0x20))


def main():
    try:
        raw = sys.stdin.buffer.read()
        _confine()
        import pywintypes

        try:
            reply = {"ok": True, **extract(raw)}
        except pywintypes.com_error as error:
            raise Refused("password" if error.hresult & 0xFFFFFFFF == 0x8004170B else "damaged") from None
        except MemoryError:
            raise Refused("damaged") from None
    except Refused as error:
        reply = {"ok": False, "error": str(error)}
    sys.stdout.buffer.write(json.dumps(reply, ensure_ascii=False).encode("utf-8", "replace") + b"\n")
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
