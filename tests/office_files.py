"""Made-up Office, Hancom, RTF and PDF documents with the awkward cases in them. No real document is needed."""

import io
import struct
import zipfile
import zlib

from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import QFont, QImage, QPageSize, QPainter, QPdfWriter

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PR = "http://schemas.openxmlformats.org/package/2006/relationships"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'


def packed(parts):
    memory = io.BytesIO()
    with zipfile.ZipFile(memory, "w", zipfile.ZIP_DEFLATED) as bundle:
        for name, value in parts.items():
            bundle.writestr(name, value if isinstance(value, bytes) else XML + value)
    return memory.getvalue()


def rels(*items):
    rows = "".join(f'<Relationship Id="{i}" Type="{R}/{k}" Target="{t}"/>' for i, k, t in items)
    return f'<Relationships xmlns="{PR}">{rows}</Relationships>'


def types(*items):
    rows = "".join(
        f'<Override PartName="{n}" ContentType="application/vnd.openxmlformats-officedocument.{t}+xml"/>'
        for n, t in items
    )
    return (
        f'<Types xmlns="{CT}"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
        f'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>{rows}</Types>'
    )


def p(text, extra=""):
    return f'<w:p>{extra}<w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>'


def docx(body=None, main="word/document2.xml"):
    box = f"<w:txbxContent>{p('글상자 안')}</w:txbxContent>"
    body = body or (
        p("제목 Title", '<w:pPr><w:tabs><w:tab w:val="left" w:pos="720"/></w:tabs></w:pPr>')
        + "<w:p><w:r><w:t>나눠진 </w:t></w:r><w:r><w:t>단어</w:t><w:tab/><w:t>탭 뒤</w:t><w:br/><w:t>다음 줄</w:t></w:r></w:p>"
        + '<w:p><w:del w:id="1" w:author="a"><w:r><w:delText>지운 글</w:delText></w:r></w:del>'
        '<w:ins w:id="2" w:author="a"><w:r><w:t>넣은 글</w:t></w:r></w:ins>'
        '<w:moveFrom w:id="3" w:author="a"><w:r><w:t>옮기기 전</w:t></w:r></w:moveFrom></w:p>'
        + "<w:tbl><w:tr><w:tc>"
        + p("이름")
        + "</w:tc><w:tc><w:p/></w:tc><w:tc>"
        + p("금액")
        + "</w:tc></w:tr><w:tr><w:tc>"
        + p("홍길동")
        + p("둘째 줄")
        + "</w:tc><w:tc><w:tbl><w:tr><w:tc>"
        + p("안쪽1")
        + "</w:tc><w:tc>"
        + p("안쪽2")
        + "</w:tc></w:tr></w:tbl><w:p/></w:tc><w:tc>"
        + p("12,300원")
        + "</w:tc></w:tr></w:tbl>"
        + f'<w:p><w:r><mc:AlternateContent><mc:Choice Requires="wps">{box}</mc:Choice>'
        f"<mc:Fallback>{box}</mc:Fallback></mc:AlternateContent></w:r></w:p>"
        + "<w:p><m:oMath><m:r><m:t>E=mc²</m:t></m:r></m:oMath></w:p>"
        + "<w:p><w:r><w:t>끝 &amp; 😀</w:t></w:r></w:p>"
    )
    space = (
        f'xmlns:w="{W}" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
        'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"'
    )
    folder, _, file = main.rpartition("/")
    kind = "wordprocessingml."
    return packed(
        {
            "[Content_Types].xml": types(
                (f"/{main}", kind + "document.main"),
                ("/word/footnotes.xml", kind + "footnotes"),
                ("/word/comments.xml", kind + "comments"),
            ),
            "_rels/.rels": rels(("rId1", "officeDocument", main)),
            main: f"<w:document {space}><w:body>{body}<w:sectPr/></w:body></w:document>",
            f"{folder}/_rels/{file}.rels": rels(
                ("rId1", "footnotes", "footnotes.xml"), ("rId2", "comments", "/word/comments.xml")
            ),
            "word/footnotes.xml": f'<w:footnotes {space}><w:footnote w:id="1">{p("각주 내용")}</w:footnote></w:footnotes>',
            "word/comments.xml": f"<w:comments {space}/>",
        }
    )


def pptx():
    def slide(*texts, extra=""):
        shapes = "".join(
            f"<p:sp><p:txBody><a:p><a:pPr><a:tabLst><a:tab pos='1'/></a:tabLst></a:pPr><a:r><a:t>{t}</a:t></a:r></a:p></p:txBody></p:sp>"
            for t in texts
        )
        return f'<p:sld xmlns:p="{P}" xmlns:a="{A}" xmlns:r="{R}"><p:cSld><p:spTree>{shapes}{extra}</p:spTree></p:cSld></p:sld>'

    cell = "<a:tc><a:txBody><a:p><a:r><a:t>{}</a:t></a:r></a:p></a:txBody></a:tc>".format
    table = (
        "<p:graphicFrame><a:graphic><a:graphicData><a:tbl>"
        f"<a:tr>{cell('항목')}{cell('값')}</a:tr><a:tr>{cell('속도')}{cell('20 ms')}</a:tr>"
        "</a:tbl></a:graphicData></a:graphic></p:graphicFrame>"
    )
    number = (
        '<p:sp><p:txBody><a:p><a:fld id="{1}" type="slidenum"><a:t>2</a:t></a:fld></a:p></p:txBody></p:sp>'
    )
    notes = (
        f'<p:notes xmlns:p="{P}" xmlns:a="{A}"><a:p><a:r><a:t>발표자 메모</a:t></a:r></a:p>{number}</p:notes>'
    )
    return packed(
        {
            "[Content_Types].xml": types(("/ppt/presentation.xml", "presentationml.presentation.main")),
            "_rels/.rels": rels(("rId1", "officeDocument", "ppt/presentation.xml")),
            "ppt/presentation.xml": f'<p:presentation xmlns:p="{P}" xmlns:r="{R}"><p:sldIdLst>'
            '<p:sldId r:id="rId9" id="256"/><p:sldId id="257" r:id="rId3"/></p:sldIdLst>'
            '<p:extLst><p:ext uri="{1}"><p14:sectionLst '
            'xmlns:p14="http://schemas.microsoft.com/office/powerpoint/2010/main"><p14:section name="구역" id="{2}">'
            '<p14:sldIdLst><p14:sldId id="256"/><p14:sldId id="257"/></p14:sldIdLst></p14:section></p14:sectionLst>'
            "</p:ext></p:extLst></p:presentation>",
            "ppt/_rels/presentation.xml.rels": rels(
                ("rId3", "slide", "slides/slide1.xml"), ("rId9", "slide", "slides/slide10.xml")
            ),
            "ppt/slides/slide10.xml": slide("첫 슬라이드 First", "부제목"),
            "ppt/slides/slide1.xml": slide("둘째 슬라이드", extra=table + number),
            "ppt/slides/_rels/slide1.xml.rels": rels(
                ("rId1", "notesSlide", "../notesSlides/notesSlide1.xml")
            ),
            "ppt/notesSlides/notesSlide1.xml": notes,
        }
    )


def xlsx(sheet=None, shared=None):
    shared = shared or (
        "<si><t>이름</t></si><si><r><t>서식 </t></r><r><rPr><b/></rPr><t>있는 글</t></r></si>"
        "<si><t>東京</t><rPh sb='0' eb='2'><t>トウキョウ</t></rPh></si><si><t>두\n줄</t></si>"
    )
    sheet = sheet or (
        '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c><c r="E1" t="s"><v>2</v></c></row>'
        '<row r="2"><c r="B2" s="1"><v>46387</v></c><c r="C2" s="2"><v>46387.604166666664</v></c>'
        '<c r="D2" s="3"><v>0.5</v></c><c r="E2" s="4"><v>0.30000000000000004</v></c></row>'
        '<row r="3"><c r="A3" t="inlineStr"><is><t>직접 넣은 글</t></is></c><c r="B3"><f>SUM(A1:A2)</f></c>'
        '<c r="C3"><f>1+1</f><v>2</v></c><c r="D3" t="b"><v>1</v></c><c r="E3" t="e"><v>#N/A</v></c>'
        '<c r="F3" t="str"><f>A1</f><v>글 결과</v></c></row>'
        '<row r="4"><c r="A4" s="1"/><c r="XFD4" t="s"><v>3</v></c></row>'
    )
    return packed(
        {
            "[Content_Types].xml": types(
                ("/xl/workbook.xml", "spreadsheetml.sheet.main"),
                ("/xl/worksheets/sheet1.xml", "spreadsheetml.worksheet"),
                ("/xl/worksheets/sheet2.xml", "spreadsheetml.worksheet"),
                ("/xl/sharedStrings.xml", "spreadsheetml.sharedStrings"),
                ("/xl/styles.xml", "spreadsheetml.styles"),
            ),
            "_rels/.rels": rels(("rId1", "officeDocument", "xl/workbook.xml")),
            "xl/workbook.xml": f'<workbook xmlns="{S}" xmlns:r="{R}"><sheets><sheet name="매출" sheetId="1" r:id="rId1"/>'
            '<sheet name="계산" sheetId="2" state="hidden" r:id="rId2"/></sheets></workbook>',
            "xl/_rels/workbook.xml.rels": rels(
                ("rId1", "worksheet", "worksheets/sheet1.xml"),
                ("rId2", "worksheet", "/xl/worksheets/sheet2.xml"),
                ("rId3", "sharedStrings", "sharedStrings.xml"),
                ("rId4", "styles", "styles.xml"),
            ),
            "xl/sharedStrings.xml": f'<sst xmlns="{S}">{shared}</sst>',
            "xl/styles.xml": f'<styleSheet xmlns="{S}"><numFmts count="3">'
            '<numFmt numFmtId="176" formatCode="yyyy&quot;년&quot;\\ m&quot;월&quot;\\ hh:mm"/>'
            '<numFmt numFmtId="177" formatCode="[Red]#,##0&quot;days&quot;"/>'
            '<numFmt numFmtId="178" formatCode="[h]:mm"/></numFmts>'
            '<fonts count="1"><font/></fonts><fills count="1"><fill/></fills><borders count="1"><border/></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="14"/></cellStyleXfs>'
            '<cellXfs count="7"><xf numFmtId="0"/><xf numFmtId="14"/><xf numFmtId="176"/><xf numFmtId="20"/>'
            '<xf numFmtId="177"/><xf numFmtId="178"/><xf numFmtId="46"/></cellXfs></styleSheet>',
            "xl/worksheets/sheet1.xml": f'<worksheet xmlns="{S}"><sheetData>{sheet}</sheetData></worksheet>',
            "xl/worksheets/sheet2.xml": f'<worksheet xmlns="{S}"><sheetData><row r="1"><c r="A1"><v>7</v></c></row></sheetData></worksheet>',
        }
    )


HP = "http://www.hancom.co.kr/hwpml/2011/paragraph"
HS = "http://www.hancom.co.kr/hwpml/2011/section"
HH = "http://www.hancom.co.kr/hwpml/2011/head"
HC = "http://www.hancom.co.kr/hwpml/2011/core"


def hwpx(encrypted=False):
    def hp(text):
        return f'<hp:p id="0" paraPrIDRef="0" styleIDRef="0"><hp:run charPrIDRef="0"><hp:t>{text}</hp:t></hp:run></hp:p>'

    def cell(row, column, text):
        return (
            f'<hp:tc name="" header="0"><hp:subList id="" textDirection="HORIZONTAL">{hp(text)}</hp:subList>'
            f'<hp:cellAddr colAddr="{column}" rowAddr="{row}"/><hp:cellSpan colSpan="1" rowSpan="1"/>'
            '<hp:cellSz width="100" height="100"/></hp:tc>'
        )

    table = (
        '<hp:p id="1"><hp:run charPrIDRef="0"><hp:tbl id="1" rowCnt="2" colCnt="2">'
        f"<hp:tr>{cell(0, 0, '이름')}{cell(0, 1, '금액')}</hp:tr>"
        f"<hp:tr>{cell(1, 0, '홍길동')}{cell(1, 1, '12,300원')}</hp:tr></hp:tbl><hp:t/></hp:run></hp:p>"
    )
    space = f'xmlns:hp="{HP}" xmlns:hs="{HS}" xmlns:hh="{HH}" xmlns:hc="{HC}"'

    def section(body):
        return f"<hs:sec {space}>{body}</hs:sec>"

    parts = {
        "mimetype": b"application/hwp+zip",
        "version.xml": '<hv:HCFVersion xmlns:hv="http://www.hancom.co.kr/hwpml/2011/version" tagetApplication="WORDPROCESSOR" '
        'major="5" minor="1" micro="0" buildNumber="1" os="1" xmlVersion="1.4" application="Hancom Office Hangul"/>',
        "META-INF/container.xml": '<ocf:container xmlns:ocf="urn:oasis:names:tc:opendocument:xmlns:container"><ocf:rootfiles>'
        '<ocf:rootfile full-path="Contents/content.hpf" media-type="application/hwpml-package+xml"/></ocf:rootfiles></ocf:container>',
        "META-INF/manifest.xml": '<odf:manifest xmlns:odf="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0">'
        + (
            '<odf:file-entry odf:full-path="Contents/section0.xml"><odf:encryption-data/></odf:file-entry>'
            if encrypted
            else ""
        )
        + "</odf:manifest>",
        "Contents/content.hpf": '<opf:package xmlns:opf="http://www.idpf.org/2007/opf/"><opf:manifest>'
        '<opf:item id="header" href="Contents/header.xml" media-type="application/xml"/>'
        '<opf:item id="section0" href="Contents/section0.xml" media-type="application/xml"/>'
        '<opf:item id="section1" href="Contents/section1.xml" media-type="application/xml"/></opf:manifest>'
        '<opf:spine><opf:itemref idref="header"/><opf:itemref idref="section0"/><opf:itemref idref="section1"/></opf:spine></opf:package>',
        "Contents/header.xml": f'<hh:head {space} version="1.4" secCnt="2"/>',
        "Contents/section0.xml": section(
            hp("한글 문서 제목 Title")
            + hp("고정<hp:fwSpace/>폭<hp:nbSpace/>빈칸<hp:hyphen/>1")
            + hp('탭<hp:tab width="4000" leader="0" type="1"/>뒤<hp:lineBreak/>다음 줄')
            + table
            + "<hp:p><hp:run><hp:equation><hp:shapeComment>수식입니다.</hp:shapeComment><hp:script>x = {a} over {b}</hp:script></hp:equation></hp:run></hp:p>"
        ),
        "Contents/section1.xml": section(hp("둘째 구역 끝 &amp; 😀")),
    }
    return packed(parts)


def record(tag, level, body):
    size = len(body)
    head = struct.pack("<I", tag | level << 10 | min(size, 0xFFF) << 20)
    return head + (struct.pack("<I", size) if size >= 0xFFF else b"") + body


def _hwp_text(text):
    """Tab is an inline control of eight units. A line break and the paragraph end take one."""
    out = b""
    for part in text + "\r":
        out += struct.pack("<8H", 9, 0, 0, 0, 0, 0, 0, 9) if part == "\t" else part.encode("utf-16-le")
    return out


def _hwp_paragraph(level, text, before=b""):
    body = before + _hwp_text(text)
    head = struct.pack("<IIHBBHHHI", len(body) // 2, 0, 0, 0, 0, 1, 0, 1, 0)
    return record(66, level, head) + record(67, level + 1, body)


def compound(streams):
    """The file system in a file that HWP 5 and old Office documents use."""
    import pythoncom
    from win32com import storagecon

    mode = storagecon.STGM_CREATE | storagecon.STGM_READWRITE | storagecon.STGM_SHARE_EXCLUSIVE
    memory = pythoncom.CreateILockBytesOnHGlobal()
    root = pythoncom.StgCreateDocfileOnILockBytes(memory, mode, 0)
    folders = {"": root}
    for path, data in streams.items():
        folder, _, name = path.rpartition("/")
        if folder not in folders:
            folders[folder] = root.CreateStorage(folder, mode, 0, 0)
        folders[folder].CreateStream(name, mode, 0, 0).Write(data)
    root.Commit(0)
    return memory.ReadAt(0, memory.Stat(1)[2])


def locked_office():
    """The outer shape of a password-protected Office file."""
    return compound({"EncryptionInfo": bytes(5000), "EncryptedPackage": bytes(5000)})


def hwp(flags=1):
    """HWP 5 as Hancom documents it: deflated record streams."""

    control = struct.pack("<8H", 11, *struct.unpack("<2H", b" lbt"), 0, 0, 0, 0, 11)
    cells = b""
    for row, column, text in ((0, 0, "이름"), (0, 1, "금액"), (1, 0, "홍길동"), (1, 1, "12,300원")):
        cells += record(72, 2, struct.pack("<HHIHHHH", 1, 0, 0, column, row, 1, 1) + bytes(26))
        cells += _hwp_paragraph(2, text)
    first = (
        _hwp_paragraph(0, "한글 문서 제목 Title 😀")
        + _hwp_paragraph(0, "탭\t뒤\n다음 줄")
        + _hwp_paragraph(0, "", control)
        + record(71, 1, b" lbt" + bytes(40))
        + record(77, 2, struct.pack("<IHH", 0, 2, 2) + bytes(18))
        + cells
        + _hwp_paragraph(0, "표 다음 문단 " + "가나다라 " * 900)
    )
    sections = [first, _hwp_paragraph(0, "둘째 구역 끝")]

    def squeeze(data):
        packer = zlib.compressobj(wbits=-15)
        return packer.compress(data) + packer.flush() if flags & 1 else data

    header = b"HWP Document File".ljust(32, b"\0") + struct.pack("<II", 0x05000300, flags) + bytes(216)
    info = record(16, 0, struct.pack("<H", len(sections)) + bytes(24))
    body = {f"BodyText/Section{number}": squeeze(data) for number, data in enumerate(sections)}
    return compound({"FileHeader": header, "DocInfo": squeeze(info), **body})


def rtf():
    def quoted(text):
        return "".join(c if c.isascii() else "".join(f"\\'{b:02x}" for b in c.encode("cp949")) for c in text)

    return (
        r"{\rtf1\ansi\ansicpg949\deff0{\fonttbl{\f0\fnil\fcharset129 \'b8\'bc\'c0\'ba \'b0\'ed\'b5\'f1;}}\f0\fs20 "
        + quoted("한글 서식 문서 Title")
        + r"\par "
        + quoted("둘째 문단")
        + r"\tab "
        + quoted("탭 뒤")
        + r"\par \u44032?\u45208? end\par}"
    ).encode("ascii")


def pdf(*pages):
    """One page for each text. A page with None holds only a picture. Needs an application with fonts."""
    memory = QBuffer()
    memory.open(QIODevice.OpenModeFlag.WriteOnly)
    writer = QPdfWriter(memory)
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setResolution(96)
    painter = QPainter(writer)
    for number, text in enumerate(pages):
        if number:
            writer.newPage()
        area = QRectF(0, 0, writer.width(), writer.height())
        if text is None:
            scan = QImage(200, 200, QImage.Format.Format_RGB32)
            scan.fill(Qt.GlobalColor.gray)
            painter.drawImage(area, scan)
        else:
            painter.setFont(QFont("Malgun Gothic", 11))
            painter.drawText(area, Qt.TextFlag.TextWordWrap, text)
    painter.end()
    return bytes(memory.data())
