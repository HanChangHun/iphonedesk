"""Show an AI reply as formatted text. The reply is untrusted, so nothing is ever loaded and only web links open.

Markdown is parsed to tokens and written with QTextCursor. No HTML, CSS or image reaches Qt.
"""

import re
import unicodedata
from functools import cache
from math import ceil

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextFormat,
    QTextFrameFormat,
    QTextLength,
    QTextListFormat,
    QTextTableCellFormat,
    QTextTableFormat,
)

from iphonedesk.ui.style import ACCENT

DIM, LINE = "#b5abc9", "#4a405b"
CODE_BACK, CHIP_BACK, HEAD_BACK = "#17141f", "#3a3150", "#30273e"
MONO = ["Consolas", "Malgun Gothic"]
HEADINGS = {"h1": 17, "h2": 16}  # Smaller headings are bold body text.
INDENT = 18
WORD = 84  # A table cell may break inside a word longer than this.
HELPER = QTextFormat.Property.UserProperty + 1  # An empty block Qt needs beside a table.
RULE = QTextFormat.Property.BlockTrailingHorizontalRulerWidth
PIXELS = QTextFormat.Property.FontPixelSize

# Characters Qt reserves inside a document, other line separators and marks that reverse the text after them
RESERVED = str.maketrans({0xFFFC: "\ufffd", 0xFDD0: "\ufffd", 0xFDD1: "\ufffd", 0x2028: "\n", 0x2029: "\n"})
RESERVED |= dict.fromkeys([*range(0x202A, 0x202F), *range(0x2066, 0x206A)])
CJK = "\u1100-\u11ff\u3040-\u30ff\u3130-\u318f\u3400-\u9fff\uac00-\ud7a3"
WIDE = re.compile(f"[{CJK}]")
DUNDER = re.compile(r"__\w+__", re.ASCII)  # __init__
GLOB = re.compile(r"\*+/(?:\*(?!\*)|[^\s*]+/\*)")  # **/*.py and **/node_modules/**, not **ON**/**OFF**
# A bare address ends at a space, quote, bracket, asterisk or invisible character.
ADDRESS = re.compile(
    r"https?://[^\s<>\"“”‘’`*|\\^{}\[\]、。，）」』】》〉…\x00-\x1f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]+",
    re.IGNORECASE,
)
PARTICLE = re.compile(
    r"(?<=[/=&?#._-])(?:에서는?|에게|에|으로|로|을|를|은|는|이|가|과|와|의|도|이며|이고|이라고|라고|입니다|이다)$"
)
# The same in the middle, where a Korean page name such as 2024년_하계_올림픽 goes on
TAIL = re.compile(
    r"(?<=[A-Za-z0-9)])(?:(?:에(?!너지|코)|으?로|을|를|은|는|이(?!노)|가(?!요)|과|와|의|도|만|랑|라[고는]|입니|인데"
    r"|예요|까지|부터|처럼|보다|하고)[가-힣]*(?![\w/])|[ぁ-ん]).*"
)
# A site name ends before a bracket or CJK letter, except in a name such as lg전자.com
HOST = re.compile(rf"(https?://[\w.-]*[A-Za-z0-9](?::\d+)?)(?=[({CJK}])(?![\w-]*\.\w).*", re.IGNORECASE)
# What follows a masked name or a drawn-out ending: 김**, 이**·박**, "최**", 네~~!
ENDED = re.compile(r"[\"']?(?:[,;:!?)\]}·/…”’]|\.(?![A-Za-z]))|[\"'](?=\s|$)")
NAME = re.compile(r"\W*((?:[\w-]+\.)+[^\W\d_][\w-]*|\d+(?:\.\d+){3})")
DATE = re.compile(r"\d{4,}[.)]|\d{1,2}\. ?\d{1,2}\.")  # "2026. 12. 31." is no numbered list.
PATH = re.compile(
    r"(?:(?<=\b[A-Za-z]):\\(?!\\)|(?<=[A-Za-z]):\\(?=[^\W_])|(?<![\\\w:])\\\\(?=\w))(?:(?!~~)[^\s*`<>\"|\[\]])*"
)  # C:\a\.b and \\NAS\a
MATH = {"\\(": "\\)", "\\[": "\\]", "$$": "$$"}
# A list, heading, rule or table marker with nothing after it yet
BEGUN = re.compile(r"[-*+>#|`~_: \t]*(?:\[[ xX]?\]?|\d{1,3}[.)]?)?")
FENCE = re.compile(r"[ \t>]*(?:(?:[-*+]|\d+[.)])[ \t]+)?(`{3,}|~{3,})([^`]*)$")


# ---- Links ----


def target(href):
    """The address to open, or "" for anything but a plain http or https link. Check again on a click."""
    if not re.fullmatch(r"https?://[!#-;=?-\[\]-~]+", href, re.IGNORECASE):
        return ""
    url = QUrl(href, QUrl.ParsingMode.StrictMode)
    # A name before @ only makes a link look like another site.
    if not url.isValid() or not url.host() or url.userInfo() or "@" in url.authority():
        return ""
    return url.toString(QUrl.ComponentFormattingOption.FullyEncoded)


def host(href):
    return QUrl(href).host(QUrl.ComponentFormattingOption.FullyEncoded).lower()


def disguised(label, href):
    """Whether the visible text names another site than the one that opens."""
    label = unicodedata.normalize("NFKC", label.replace("。", ".").replace("｡", "."))
    # Nothing shows that these are there.
    label = "".join(c for c in label if unicodedata.category(c) not in ("Cf", "Mn", "Me")).lower()
    label = re.sub(r"(https?://[^\s/?#]+)[!-~]*", r"\1 ", label)  # …?id=com.kakao.talk is no site.
    real = host(href)
    for word in re.split(r"[^\w./-]+", label):
        if found := NAME.match(word):
            name = found[1].removeprefix("www.")
            if real != name and not real.endswith("." + name):
                return True
    return False


def address(text):
    """The web address at the start of the text, without a Korean particle or closing punctuation."""
    if not (found := ADDRESS.match(text)):
        return ""
    url = PARTICLE.sub("", TAIL.sub("", HOST.sub(r"\1", found[0])).rstrip(".,;:!?"))
    while url[-1] in ".,;:!?'_~" or url[-1] == ")" and url.count(")") > url.count("("):
        url = url[:-1]
    return url


# ---- Parser ----


def _marks(state, silent):
    """Read *, _ and ~~ the way Korean uses them, where **"인용"**이라고 and **Fast(빠름)**을 are bold.

    CommonMark leaves those as asterisks. Maths, masked names and file globs keep theirs.
    """
    src, pos = state.src, state.pos
    mark = src[pos]
    if silent or mark not in "*_~":
        return False
    end = pos
    while end < state.posMax and src[end] == mark:
        end += 1
    count = end - pos
    before = src[pos - 1] if pos else " "
    after = src[end] if end < state.posMax else " "
    word = before.isascii() and before.isalnum(), after.isascii() and after.isalnum()
    opens = not after.isspace() and (after.isalnum() or not before.isalnum() or bool(WIDE.match(before)))
    closes = not before.isspace() and (before.isalnum() or not after.isalnum() or bool(WIDE.match(after)))
    if (before.isalnum() or before == "/") and ENDED.match(src, end):
        opens = False
    if mark == "~":
        valid = count == 2  # 10~20
    else:
        valid = count < 4  # 010-****-1234
        opens = opens and not word[0]  # x**2
        if count == 1 and before.isalnum() and after.isalnum():  # 홍*동, 보고서_최종
            singles = (d.open for d in reversed(state.delimiters) if d.marker == ord(mark) and d.length == 1)
            started = next(singles, False)
            closes = closes and mark == "*" and started
        if count == 1 or mark == "_":
            opens = opens and not before.isalnum() and before not in ")]}/\\.%" and after != "."
            closes = closes and not word[1]
        if mark == "_" and DUNDER.match(src, pos):
            valid = False
        if not before.isalnum() and GLOB.match(src, pos) or before == after == "/":
            valid = False
        if before in "([{" and after in ")]}":  # 이름(*)
            valid = False
    if not valid or not (opens or closes):
        state.append_pending(src[pos:end])
    else:
        from markdown_it.rules_inline.state_inline import Delimiter

        step = 2 if mark == "~" else 1
        for _ in range(0, count, step):
            state.push("text", "", 0).content = mark * step
            length = 0 if mark == "~" else count
            state.delimiters.append(Delimiter(ord(mark), length, len(state.tokens) - 1, -1, opens, closes))
    state.pos = end
    return True


def _bare(state, silent):
    """Link https://example.com/a in https://example.com/a에서."""
    if state.linkLevel or not state.src.startswith("://", state.pos):
        return False
    scheme = re.search(r"(?<![A-Za-z0-9])https?$", state.pending[-6:], re.IGNORECASE)
    if not scheme:
        return False
    url = address(state.src[state.pos - len(scheme[0]) : state.posMax])
    href = url and state.md.normalizeLink(url)
    if not target(href):
        return False
    if not silent:
        state.pending = state.pending[: -len(scheme[0])]
        state.push("link_open", "a", 1).attrs = {"href": href}
        state.push("text", "", 0).content = url
        state.push("link_close", "a", -1)
    state.pos += len(url) - len(scheme[0])
    return True


def _path(state, silent):
    """Keep each backslash of a Windows path. Markdown drops the one in \\.ssh."""
    if not (found := PATH.match(state.src, state.pos, state.posMax)):
        return False
    if not silent:
        state.append_pending(found[0])
    state.pos = found.end()
    return True


def _formula(state, silent):
    """Keep LaTeX as it was written."""
    src, pos = state.src, state.pos
    close = MATH.get(src[pos : pos + 2])
    end = src.find(close, pos + 2, state.posMax) if close else -1
    if end < 0 or close == "\\]" and not re.search(r"\\[A-Za-z]|[\^_=]", src[pos + 2 : end]):
        return False  # \[ alone is an escaped bracket.
    if not silent:
        state.append_pending(src[pos : end + 2])
    state.pos = end + 2
    return True


def _list(state, start, end, silent):
    from markdown_it.rules_block import list_block

    line = state.src[state.bMarks[start] + state.tShift[start] : state.eMarks[start]]
    return not DATE.match(line) and list_block(state, start, end, silent)


@cache
def parser():
    from markdown_it import MarkdownIt  # Loaded with the first reply

    md = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])
    # Without these, "text\n-" is no heading while a list streams in and "[1]: https://…" stays visible.
    md.disable(["lheading", "reference", "html_block", "html_inline"])
    md.validateLink = lambda url: True  # target() decides, and a refused link shows where it led.
    md.block.ruler.at("list", _list, {"alt": ["paragraph", "reference", "blockquote"]})
    md.inline.ruler.at("emphasis", _marks)
    md.inline.ruler.at("strikethrough", _marks)
    md.inline.ruler.before("escape", "path", _path)
    md.inline.ruler.before("escape", "formula", _formula)
    md.inline.ruler.before("linkify", "bare", _bare)
    return md


# ---- Streaming ----


def _open_fence(text):
    fence = ""
    for line in text.split("\n"):
        if fence:
            rest = line.strip(" \t>")
            if len(rest) >= len(fence) and not rest.strip(fence[0]):
                fence = ""
        elif found := FENCE.match(line):
            fence = found[1]
    return fence


def mend(text):
    """Finish what an incoming reply has only begun, so that half-written Markdown never flashes."""
    head, _, last = text.rpartition("\n")
    if fence := _open_fence(text):
        half = last.strip()
        return head if half and not half.strip(fence[0]) else text  # A fence still being typed
    text = text.rstrip()
    head, _, last = text.rpartition("\n")
    if BEGUN.fullmatch(last) and (head or not last.strip().isdigit()):
        text = head
        head, _, last = text.rpartition("\n")
    rest = re.sub(r"(?<!`)(`+)(?!`).+?(?<!`)\1(?!`)", "", last)
    if found := re.search(r"`+", rest):
        return text + found[0] if rest[found.end() :] else text.rstrip("`")
    last = re.sub(r"!?\[([^\[\]]+)\]\([^()\s]*$", r"\1", last)
    for mark in ("**", "~~"):
        sign = re.escape(mark[0])
        left = re.sub(rf"{sign}{{4,}}", "", rest)  # 010-****-1234
        left = re.sub(rf"{sign * 2}(?=\S).*?\S{sign * 2}", "", left)
        # As in _marks, 김**, opens nothing.
        begun = rf"(?!(?<=[\w/]{sign * 2})(?:{ENDED.pattern}))[^\s{sign}/]"
        if found := re.search(rf"(?<![A-Za-z0-9{sign}])({sign * 2}{sign}?){begun}", left):
            last = last.rstrip(" \t" + mark[0]) + found[1]
        elif left.endswith(mark[0]):
            last = last.rstrip(mark[0])
    if last.startswith("|") and not head.rpartition("\n")[2].startswith("|"):  # A table from its first cell
        last = last.rstrip().removesuffix("|") + "|"
        last += "\n|" + "---|" * (last.count("|") - 1)
    return f"{head}\n{last}" if head else last


# ---- Document ----


class _Writer:
    def __init__(self, doc, source, width):
        self.doc, self.width = doc, width
        self.lines = source.split("\n")
        self.cursor = QTextCursor(doc)
        self.fresh = True  # The cursor is in an empty block that the next text can use.
        self.lists = []  # [QTextList or None, its format, left margin]
        self.marker = None  # The list item that the next block starts
        self.quotes = 0
        self.last = None  # The table that the reply may end with
        self.formats, self.metrics = {}, {}
        self.wide = self.line = 0.0

    # Text

    def style(self, *, size=0, bold=False, italic=False, strike=False, code=False, color="", href=""):
        key = size, bold, italic, strike, code, color, href
        if key not in self.formats:
            f = QTextCharFormat()
            if bold:
                f.setFontWeight(QFont.Weight.Bold)
            if italic:
                f.setFontItalic(True)
            if strike:
                f.setFontStrikeOut(True)
            if code:
                f.setFontFamilies(MONO)
                size = size or 13
                if code == "chip":
                    f.setBackground(QColor(CHIP_BACK))
            if size:
                f.setProperty(PIXELS, size)
            if href:
                f.setAnchor(True)
                f.setAnchorHref(href)
                f.setToolTip(href if len(href) < 200 else href[:200] + "…")
                f.setFontUnderline(True)
                color = ACCENT
            if color:
                f.setForeground(QColor(color))
            self.formats[key] = f
        return self.formats[key]

    def measure(self, text, size=0, bold=False, code=False):
        key = size, bool(bold), bool(code)
        if key not in self.metrics:
            font = QFont(self.doc.defaultFont())
            if code:
                font.setFamilies(MONO)
            if size or code:
                font.setPixelSize(size or 13)
            font.setBold(bool(bold))
            self.metrics[key] = QFontMetricsF(font)
        return self.metrics[key].horizontalAdvance(text)

    def text(self, text, **style):
        self.cursor.insertText(text, self.style(**style))
        if self.wide < self.width:
            for i, part in enumerate(text.split("\u2028")):
                if i:
                    self.line = self.edge
                self.line += self.measure(part, style.get("size", 0), style.get("bold"), style.get("code"))
                self.wide = max(self.wide, self.line)

    @property
    def edge(self):
        return len(self.lists) * INDENT + (self.lists[-1][2] if self.lists else 0) + self.quotes * 13

    # Blocks

    def block(self, line=None, *, fmt=None, gap=False):
        """Start a paragraph. A blank line before it in the source becomes a low empty line."""
        fmt = fmt or QTextBlockFormat()
        if self.marker is None:
            fmt.setIndent(len(self.lists))
        if self.lists:
            fmt.setLeftMargin(self.lists[-1][2])
        if self.marker:
            fmt.setMarker(self.marker)
        plain = self.style()
        if self.fresh:
            # The first block of a cell also holds the cell's own format. Leave that alone.
            if self.cursor.blockFormat().hasProperty(HELPER):
                self.cursor.setBlockCharFormat(plain)
            self.cursor.setBlockFormat(fmt)
        else:
            if gap or line and not self.lines[line - 1].strip(" \t>"):
                self.cursor.insertBlock(QTextBlockFormat(), self.style(size=6))
            self.cursor.insertBlock(fmt, plain)
        self.fresh = False
        if self.marker is not None:
            self.marker, entry = None, self.lists[-1]
            if entry[0] is None:
                entry[0] = self.cursor.createList(entry[1])
            else:
                entry[0].add(self.cursor.block())
        self.line = self.edge

    def empty(self, line=None, fmt=None):
        """A paragraph with only a rule or a list marker. Qt doesn't draw those right beside a table."""
        if self.fresh:
            self.helper()
            self.fresh = False
        self.block(line, fmt=fmt)

    def table(self, rows, columns, shares=(), margin=7):
        if self.marker is not None:
            self.empty()  # An item that starts with code or a table still needs its marker.
        if self.fresh:
            self.helper()
        f = QTextTableFormat()
        f.setBorder(0)
        f.setCellSpacing(0)
        f.setTopMargin(0 if self.fresh else margin)
        f.setBottomMargin(margin)
        f.setLeftMargin(self.edge - self.quotes * 13)
        if shares:
            percent = QTextLength.Type.PercentageLength
            f.setWidth(QTextLength(percent, 100))
            f.setColumnWidthConstraints([QTextLength(percent, share) for share in shares])
            self.wide = self.width
        return self.cursor.insertTable(rows, columns, f)

    def cell(self, table, row, column, *, pad=(5, 4), back="", bar=False, line=False):
        f = QTextTableCellFormat()
        f.setLeftPadding(pad[0])
        f.setRightPadding(0 if bar else pad[0])
        f.setTopPadding(pad[1])
        f.setBottomPadding(pad[1])
        if back:
            f.setBackground(QColor(back))
        solid = QTextFrameFormat.BorderStyle.BorderStyle_Solid
        if bar:
            f.setLeftBorder(3)
            f.setLeftBorderStyle(solid)
            f.setLeftBorderBrush(QColor("#8761c5"))
        if line:
            f.setBottomBorder(1)
            f.setBottomBorderStyle(solid)
            f.setBottomBorderBrush(QColor(LINE))
        cell = table.cellAt(row, column)
        cell.setFormat(f)
        self.cursor = cell.firstCursorPosition()
        self.fresh = True

    def helper(self):
        f = QTextBlockFormat()
        f.setProperty(HELPER, True)
        self.cursor.setBlockFormat(f)
        self.cursor.mergeBlockCharFormat(self.style(size=1))

    def leave(self, table):
        self.cursor = QTextCursor(self.doc)
        self.cursor.setPosition(table.lastPosition() + 1)
        self.last = table
        self.helper()
        self.fresh = True

    def code(self, text):
        table = self.table(1, 1, (100,))
        self.cell(table, 0, 0, pad=(9, 7), back=CODE_BACK)
        self.text(text.rstrip("\n").expandtabs(4), code=True, color="#e6dcf9")
        self.leave(table)

    def plain(self, text):
        for line in text.split("\n"):
            self.block()
            if line.strip():
                self.text(line)
            else:
                self.cursor.setBlockCharFormat(self.style(size=6))
                self.cursor.insertText(line, self.style(size=6))

    # Tokens

    def inline(self, tokens, **base):
        style, link, label = dict(base), None, ""
        for t in tokens:
            kind = t.type
            if kind == "text":
                self.text(t.content.replace("\n", "\u2028"), **style)  # A formula can have several lines.
                label += t.content
            elif kind in ("softbreak", "hardbreak"):
                self.text("\u2028", **style)
                label += " "
            elif kind == "code_inline":
                self.text(t.content, **{**style, "code": "chip"})
                label += t.content
            elif kind in ("strong_open", "em_open", "s_open"):
                style[{"strong_open": "bold", "em_open": "italic", "s_open": "strike"}[kind]] = True
            elif kind in ("strong_close", "em_close", "s_close"):
                name = {"strong_close": "bold", "em_close": "italic", "s_close": "strike"}[kind]
                style[name] = base.get(name, False)
            elif kind == "link_open":
                link, label = t.attrs["href"], ""
                style["href"] = target(link)
            elif kind == "link_close":
                style["href"] = ""
                self.reveal(label, link, style)
                link = None
            elif kind == "image":  # Never loaded. It is a link to the picture, or its description.
                alt = t.content or "🖼"
                source = t.attrs["src"]
                self.text(alt, **style if link else {**style, "href": target(source)})
                label += alt
                if not link:
                    self.reveal(alt, source, style)

    def reveal(self, label, link, style):
        """Say where a link leads when it can't be opened or its text names another site."""
        href = target(link)
        if href:
            note = host(href) if disguised(label, href) or not label.strip() else ""
        else:
            note = "" if link.startswith("#") else parser().normalizeLinkText(link)
            note = "" if note == label else note
        if note:
            note = note if len(note) <= 80 else note[:80] + "…"
            self.text(f" ({note})", **{**style, "color": DIM})

    def write(self, tokens):
        i = 0
        while i < len(tokens):
            t = tokens[i]
            kind, line = t.type, t.map and t.map[0]
            if kind == "paragraph_open":
                self.block(line)
                self.inline(tokens[i + 1].children)
                i += 2
            elif kind == "heading_open":
                f = QTextBlockFormat()
                f.setBottomMargin(3)
                f.setHeadingLevel(int(t.tag[1]))
                self.block(line, fmt=f, gap=True)
                self.inline(tokens[i + 1].children, bold=True, size=HEADINGS.get(t.tag, 0))
                i += 2
            elif kind in ("fence", "code_block"):
                self.code(t.content)
            elif kind == "hr":
                f = QTextBlockFormat()
                f.setProperty(RULE, QTextLength(QTextLength.Type.PercentageLength, 100))
                f.setBackground(QColor(LINE))
                self.empty(line, f)
                self.cursor.setBlockCharFormat(self.style(size=6))
            elif kind in ("bullet_list_open", "ordered_list_open"):
                self.open_list(tokens, i)
            elif kind in ("bullet_list_close", "ordered_list_close"):
                self.lists.pop()
                self.marker = None
            elif kind == "list_item_open":
                self.marker = _task(tokens[i + 1 : i + 3])
            elif kind == "list_item_close" and self.marker is not None:
                self.empty()
            elif kind == "blockquote_open":
                i = self.quote(tokens, i)
            elif kind == "table_open":
                i = self.grid(tokens, i)
            i += 1

    def open_list(self, tokens, i):
        if self.marker is not None:
            self.empty()
        t, f = tokens[i], QTextListFormat()
        depth = len(self.lists)
        f.setIndent(depth + 1)
        margin = self.lists[-1][2] if self.lists else 0
        if t.type == "ordered_list_open":
            start = int(t.attrs.get("start", 1))
            f.setStyle(QTextListFormat.Style.ListDecimal)
            f.setStart(start)
            items = 0
            for later in tokens[i + 1 :]:
                if later.level == t.level:
                    break
                items += later.type == "list_item_open" and later.level == t.level + 1
            margin += 8 * (len(str(start + items - 1)) - 1)  # Room for 10.
        else:
            styles = QTextListFormat.Style.ListDisc, QTextListFormat.Style.ListCircle
            f.setStyle(styles[min(depth, 1)])
        self.lists.append([None, f, margin])

    def quote(self, tokens, i):
        end = _closing(tokens, i)
        nested = self.quotes < 3  # Qt lays out nested tables several times per level.
        # A quote is as wide as its text, but code and tables inside need the whole width.
        full = any(t.type in ("fence", "code_block", "table_open") for t in tokens[i:end])
        table = self.table(1, 1, (100,) if full else ()) if nested else None
        if not nested and self.marker is not None:
            self.empty()  # The list item that holds the quote
        lists, self.lists = self.lists, []
        if nested:
            self.cell(table, 0, 0, pad=(10, 1), bar=True)
            self.quotes += 1
        self.write(tokens[i + 1 : end])
        self.lists = lists
        if nested:
            self.quotes -= 1
            self.leave(table)
        return end

    def grid(self, tokens, i):
        """Draw a table, or list each row when its columns would be too narrow to read."""
        end = _closing(tokens, i)
        rows = []
        for j in range(i, end):
            if tokens[j].type == "tr_open":
                rows.append([])
            elif tokens[j].type in ("th_open", "td_open"):
                rows[-1].append((tokens[j + 1].children, str(tokens[j].attrs.get("style", ""))))
        columns = len(rows[0])
        need, full = [1.0] * columns, [1.0] * columns
        for r, row in enumerate(rows):
            for c, (children, _) in enumerate(row):
                text = "".join(t.content or " " for t in children)
                widths = [self.measure(word, 13, not r) for word in text.split()] or [0]
                need[c] = max(need[c], min(WORD, max(widths) + 2))
                full[c] = max(full[c], sum(widths) + 4 * len(widths))
        room = self.width - self.edge - columns * 10
        if sum(need) > room:
            self.rows(rows)
            return end
        spare = [max(0, b - a) for a, b in zip(need, full, strict=True)]
        rest = room - sum(need)
        extra = [rest * s / sum(spare) if sum(spare) else rest / columns for s in spare]
        table = self.table(
            len(rows),
            columns,
            [99.5 * (n + x + 10) / (room + columns * 10) for n, x in zip(need, extra, strict=True)],
        )
        for r, row in enumerate(rows):
            for c, (children, align) in enumerate(row):
                self.cell(table, r, c, back="" if r else HEAD_BACK, line=True)
                f = QTextBlockFormat()
                if "right" in align or "center" in align:
                    side = Qt.AlignmentFlag.AlignRight if "right" in align else Qt.AlignmentFlag.AlignHCenter
                    f.setAlignment(side)
                self.cursor.setBlockFormat(f)
                self.inline(_breaks(children), size=13, bold=not r)
        self.leave(table)
        return end

    def rows(self, rows):
        head, *body = rows
        for r, row in enumerate(body or [head]):
            self.block(gap=bool(r))
            self.inline(_breaks(row[0][0]), bold=True)
            for (name, _), (value, _) in zip(head[1:], row[1:], strict=True):
                if value and body:
                    self.block()
                    self.inline(name, color=DIM)
                    if name:
                        self.text(": ", color=DIM)
                    self.inline(_breaks(value))


def _closing(tokens, i):
    level = tokens[i].level
    return next(j for j in range(i + 1, len(tokens)) if tokens[j].level == level and tokens[j].nesting < 0)


def _task(tokens):
    """The box for an item that starts with [ ] or [x]."""
    marker = QTextBlockFormat.MarkerType
    if len(tokens) == 2 and tokens[1].type == "inline" and tokens[1].children:
        first = tokens[1].children[0]
        if first.type == "text" and (found := re.match(r"\[([ xX])\] +", first.content)):
            first.content = first.content[found.end() :]
            return marker.Unchecked if found[1] == " " else marker.Checked
    return marker.NoMarker


def _breaks(children):
    """The one HTML tag AI writes in tables is a line break."""
    for t in children:
        if t.type == "text":
            t.content = re.sub(r"<br\s*/?>", "\u2028", t.content, flags=re.IGNORECASE)
    return children


def _plain(tokens, source):
    """Whether Markdown changes nothing. Such a reply keeps every space and line as it was written."""
    shown = ""
    for t in tokens:
        if t.type == "inline":
            if any(c.type not in ("text", "softbreak") for c in t.children):
                return False
            shown += "".join(c.content for c in t.children)
        elif t.type not in ("paragraph_open", "paragraph_close"):
            return False
    return "".join(shown.split()) == "".join(source.split())


def fill(doc, text, width, *, final=True):
    """Write a reply into the document. Return the width that it needs, up to the given one."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").translate(RESERVED)
    if not final:
        text = mend(text)
    tokens = parser().parse(text)
    doc.clear()
    doc.setIndentWidth(INDENT)
    edit = QTextCursor(doc)
    edit.beginEditBlock()  # One layout for the whole reply
    try:
        writer = _Writer(doc, text, width)
        if _plain(tokens, text):
            writer.plain(text)
        else:
            writer.write(tokens)
            if writer.fresh and writer.last:
                f = writer.last.format()
                f.setBottomMargin(0)
                writer.last.setFormat(f)
    finally:
        edit.endEditBlock()
    return min(width, ceil(writer.wide) + 1)


def has_links(doc):
    return any(style.hasProperty(QTextFormat.Property.IsAnchor) for style in doc.allFormats())


def selected(cursor):
    """The selected text for the clipboard: tabs between table cells, list markers, no helper lines."""
    start, end = cursor.selectionStart(), cursor.selectionEnd()
    first, height, left, breadth = cursor.selectedTableCells()
    area = cursor.currentTable() if height > 0 else None  # A block of cells. Qt keeps only two corners.
    if area:
        start = area.cellAt(first, left).firstPosition()
        end = area.cellAt(first + height - 1, left + breadth - 1).lastPosition()
    block = cursor.document().findBlock(start)
    many = not block.contains(end)
    out, before, row = None, None, None
    while block.isValid() and block.position() <= end:
        here = QTextCursor(block)
        table = here.currentTable()
        cell = table.cellAt(here) if table and table.columns() > 1 else None
        skip = cell and area and table == area and not left <= cell.column() < left + breadth
        if not skip and not block.blockFormat().hasProperty(HELPER):
            a, b = max(start - block.position(), 0), min(end - block.position(), block.length() - 1)
            text = block.text()[a:b].replace("\u2028", " " if cell else "\n")
            if many and not a and (b or block.length() == 1) and (items := block.textList()):
                ordered = items.format().style() == QTextListFormat.Style.ListDecimal
                box = {1: " [ ]", 2: " [x]"}.get(block.blockFormat().marker().value, "")
                text = f"{items.itemText(block) if ordered else '-'}{box} {text}"
                text = "  " * (items.format().indent() - 1) + text
            if out is None:
                out = text
            elif table != before:
                out += ("\n" if out.endswith("\n") else "\n\n") + text
            else:
                out += ("\t" if cell and cell.row() == row else "\n") + text
            before, row = table, cell and cell.row()
        block = block.next()
    return (out or "").replace("\xa0", " ")
