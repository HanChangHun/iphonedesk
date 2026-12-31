"""The document helper with made-up files, in this process and as the separate process that the app runs."""

import io
import json
import random
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from iphonedesk import documents
from iphonedesk.chat_process import run_once
from iphonedesk.documents import Refused
from tests import office_files as make
from tests.fixtures import desktop_app

COMMAND = [sys.executable, "-I", "-B", "-X", "utf8", documents.__file__]


def run(raw):
    lines, late = run_once(COMMAND, raw, timeout=60, started=lambda stop: None)
    assert not late
    (reply,) = lines
    return reply


class ReadingTests(unittest.TestCase):
    def refused(self, raw, reason):
        with self.assertRaises(Refused) as caught:
            documents.extract(raw)
        self.assertEqual(str(caught.exception), reason)

    def test_word(self):
        found = documents.extract(make.docx())
        self.assertEqual(found["kind"], "docx")
        text = found["text"]
        for part in (
            "제목 Title\n",
            "나눠진 단어\t탭 뒤\n다음 줄",
            "이름\t\t금액\n",
            "안쪽1\t안쪽2",
            "E=mc²",
            "끝 & 😀",
            "[Footnotes]\n각주 내용",
        ):
            self.assertIn(part, text)
        self.assertEqual(text.count("글상자 안"), 1)
        phone = "<w:p><w:r><w:t>010</w:t><w:noBreakHyphen/><w:t>1234</w:t></w:r></w:p>"
        self.assertEqual(documents.extract(make.docx(phone))["text"].partition("\n")[0], "010-1234")
        for part in ("지운 글", "옮기기 전", "[Comments]"):
            self.assertNotIn(part, text)

    def test_presentation_order_and_notes(self):
        found = documents.extract(make.pptx())
        self.assertEqual((found["kind"], found["pages"]), ("pptx", 2))
        self.assertEqual(
            found["text"],
            "[Slide 1]\n첫 슬라이드 First\n부제목\n\n"
            "[Slide 2]\n둘째 슬라이드\n항목\t값\n속도\t20 ms\n\n[Notes]\n발표자 메모",
        )

    def test_workbook_values(self):
        lines = documents.extract(make.xlsx())["text"].split("\n")
        self.assertEqual(lines[0], "[Sheet: 매출]")
        self.assertEqual(lines[1], "이름\t서식 있는 글\t\t\t東京")
        self.assertEqual(lines[2], "\t2026-12-31\t2026-12-31 14:30\t12:00\t0.3")
        self.assertEqual(lines[3], "직접 넣은 글\t=SUM(A1:A2)\t2\tTRUE\t#N/A\t글 결과")
        self.assertEqual(lines[4], "\t" * documents.MAX_GAP + "두 줄")
        self.assertEqual(lines[6:], ["[Sheet: 계산, hidden]", "7"])
        hours = (("5", 36.5 / 24), ("5", 1), ("5", 8.5 / 24), ("5", -1.5 / 24), ("6", 125 / 86400))
        cells = "".join(
            f'<c r="{c}1" s="{s}"><v>{v!r}</v></c>' for c, (s, v) in zip("ABCDE", hours, strict=True)
        )
        lines = documents.extract(make.xlsx(f'<row r="1">{cells}</row>'))["text"].split("\n")
        self.assertEqual(lines[1], "36:30:00\t24:00:00\t8:30:00\t-1:30:00\t0:02:05")

    def test_hancom(self):
        expected = "한글 문서 제목 Title{}\n탭\t뒤\n다음 줄\n이름\t금액\n홍길동\t12,300원\n"
        spaces = "\n고정 폭 빈칸-1"
        self.assertTrue(documents.extract(make.hwpx())["text"].startswith(expected.format(spaces)))
        self.refused(make.hwpx(encrypted=True), "password")
        for flags in (1, 0):
            text = documents.extract(make.hwp(flags))["text"]
            self.assertTrue(text.startswith(expected.format(" 😀") + "표 다음 문단"))
            self.assertTrue(text.endswith("둘째 구역 끝"))
        self.refused(make.hwp(3), "password")
        self.refused(make.hwp(5), "protected")

    def test_limits(self):
        body = "<w:tbl><w:tr><w:tc>" + make.p("가나다 " * 50) * 5000 + "</w:tc></w:tr></w:tbl>"
        found = documents.extract(make.docx(body), limit=1000)
        self.assertTrue(found["truncated"])
        self.assertIn(len(found["text"]), (999, 1000))
        self.assertTrue(found["text"].startswith("가나다"))
        bomb = io.BytesIO()
        with (
            zipfile.ZipFile(io.BytesIO(make.xlsx())) as source,
            zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as out,
        ):
            for name in source.namelist():
                if name != "xl/sharedStrings.xml":
                    out.writestr(name, source.read(name))
            with out.open("xl/sharedStrings.xml", "w") as part:
                part.write(b'<sst xmlns="x"><si><t>')
                for _ in range(250):
                    part.write(b"a" * 1_000_000)
        self.assertLess(len(bomb.getvalue()), 2_000_000)
        self.refused(bomb.getvalue(), "too_large")

    def test_hostile_markup(self):
        entity = '<!DOCTYPE a [<!ENTITY x "xxxx"><!ENTITY f SYSTEM "file:///C:/Windows/win.ini">]>'
        raw = make.docx()
        with zipfile.ZipFile(io.BytesIO(raw)) as source:
            parts = {name: source.read(name) for name in source.namelist()}
        body = parts["word/document2.xml"].decode()
        parts["word/document2.xml"] = body.replace("<w:document", entity + "<w:document", 1).encode()
        self.refused(make.packed(parts), "damaged")
        parts["word/document2.xml"] = body[: len(body) // 2].encode()
        self.refused(make.packed(parts), "damaged")
        parts["_rels/.rels"] = make.rels(("rId1", "officeDocument", "../../../../Windows/win.ini")).encode()
        self.refused(make.packed(parts), "unsupported")
        self.refused(raw[: len(raw) // 2], "damaged")
        self.refused(make.packed({"a.txt": b"x"}), "unsupported")
        self.refused(b"plain text", "unsupported")
        self.refused(make.locked_office(), "password")

    def test_changed_bytes_only_ever_refuse(self):
        import pywintypes

        rng = random.Random(7)
        for raw in (make.docx(), make.xlsx(), make.pptx(), make.hwpx(), make.hwp()):
            for _ in range(60):
                data = bytearray(raw)
                for _ in range(rng.randint(1, 6)):
                    data[rng.randrange(len(data))] = rng.randrange(256)
                try:
                    documents.extract(bytes(data))
                except (Refused, pywintypes.com_error):  # main turns the second into the first.
                    pass


class HelperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = desktop_app()  # Fonts for the PDF

    def test_windows_filters(self):
        found = run(make.pdf("첫 쪽 제목 First\n읽었다, 밀가루", None, "셋째 쪽 third"))
        self.assertEqual((found["ok"], found["kind"]), (True, "pdf"))
        self.assertEqual((found["pages"], found["blank_pages"]), (3, 1))
        self.assertIn("[Page 1]\n첫 쪽 제목 First 읽었다, 밀가루", found["text"])
        self.assertIn("[Page 3]\n셋째 쪽 third", found["text"])
        self.assertNotIn("gaps", found)
        found = run(make.rtf())
        self.assertEqual(
            (found["kind"], found["text"]), ("rtf", "한글 서식 문서 Title\n둘째 문단\t탭 뒤\n가나 end")
        )

    def test_refusals_come_back_as_one_line(self):
        for raw, reason in (
            (make.pdf(None), "no_text"),
            (make.pdf("text")[:600], "damaged"),
            (b"%PDF-1.7\n" + bytes(range(256)) * 20, "damaged"),
            (make.locked_office(), "password"),
            (b"", "unsupported"),
        ):
            with self.subTest(reason=reason, size=len(raw)):
                self.assertEqual(run(raw), {"ok": False, "error": reason})

    def test_the_helper_gives_up_memory_programs_and_files(self):
        code = (
            "import sys, subprocess, json; sys.path.insert(0, sys.argv[1]); import documents; documents._confine()\n"
            "def tried(work):\n"
            "    try: work(); return 'allowed'\n"
            "    except (MemoryError, OSError) as error: return type(error).__name__\n"
            "print(json.dumps([tried(lambda: bytearray(1100 * 1024 * 1024)),"
            " tried(lambda: subprocess.run(['whoami'])), tried(lambda: open(sys.argv[2], 'w'))]))"
        )
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.run(
                [sys.executable, "-I", "-B", "-c", code, str(Path(documents.__file__).parent), folder + "/x"],
                capture_output=True,
                check=False,
                timeout=60,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        self.assertEqual(json.loads(done.stdout), ["MemoryError", "OSError", "PermissionError"], done.stderr)


if __name__ == "__main__":
    unittest.main()
