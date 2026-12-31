"""Formatted replies: Korean emphasis, links, safety, streaming and what a selection copies."""

import random
import re
import unittest
from urllib.parse import unquote

from PySide6.QtGui import QFont, QImage, QPainter, QTextCursor, QTextDocument, QTextFormat

from iphonedesk.ui.chat_text import fill, has_links, selected, target
from tests.fixtures import desktop_app

WIDTH = 268


class Document(QTextDocument):
    def __init__(self):
        super().__init__()
        self.asked = []
        font = QFont("Segoe UI")
        font.setPixelSize(14)
        self.setDefaultFont(font)
        self.setDocumentMargin(0)

    def loadResource(self, kind, url):
        self.asked.append(url.toString())


class ChatTextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = desktop_app()

    def write(self, text, *, final=True):
        doc = Document()
        self.width = fill(doc, text, WIDTH, final=final)
        return doc

    def fragments(self, text, *, final=True):
        self.doc = self.write(text, final=final)  # Its blocks are gone as soon as it is.
        block = self.doc.begin()
        found = []
        while block.isValid():
            part = block.begin()
            while not part.atEnd():
                found.append((part.fragment().text(), part.fragment().charFormat()))
                part += 1
            block = block.next()
        return found

    def bold(self, text, *, final=True):
        return [part for part, style in self.fragments(text, final=final) if style.fontWeight() >= 600]

    def links(self, text):
        return [(part, style.anchorHref()) for part, style in self.fragments(text) if style.isAnchor()]

    def copied(self, doc, start=None, end=None):
        cursor = QTextCursor(doc)
        if start is None:
            cursor.select(QTextCursor.SelectionType.Document)
        else:
            cursor.setPosition(doc.find(start).selectionStart())
            cursor.setPosition(doc.find(end).selectionEnd(), QTextCursor.MoveMode.KeepAnchor)
        return selected(cursor)

    def test_korean_emphasis_works_beside_particles_and_punctuation(self):
        for text, bold in (
            ('**"인용"**이라고', ['"인용"']),
            ("**Fast(빠름)**을", ["Fast(빠름)"]),
            ("**3.1.3**에서", ["3.1.3"]),
            ("**'확인'**을 누르고 **[취소]**는", ["'확인'", "[취소]"]),
            ("**80%**입니다", ["80%"]),
            ("**₩1,000**을", ["₩1,000"]),
            ("**끝.**다음", ["끝."]),
            ("(**괄호**)", ["괄호"]),
            ("**.env** 파일", [".env"]),
            ("**가** **나**", ["가", "나"]),
            ("**`a`**를", ["a"]),
            ("__굵게__은", ["굵게"]),
            ("**日本語（かな）**は", ["日本語（かな）"]),
            ("**ON**/**OFF**", ["ON", "OFF"]),
            ('**"예"**/**"아니요"**', ['"예"', '"아니요"']),
            ("**홍*동**님", ["홍*동"]),
            ("**가로*세로**는 10", ["가로*세로"]),
            ("*받는 사람*: **홍*동**님", ["홍*동"]),
            ("**왼쪽**/가운데/**오른쪽**", ["왼쪽", "오른쪽"]),
            ("파일은**.env**", [".env"]),
            ('그는**"예"**라고', ['"예"']),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.bold(text), bold)

    def test_asterisks_that_mean_something_else_stay(self):
        for text in (
            "2 * 3 * 4",
            "2*3*4",
            "2**3**4",
            "x**2 + y**2",
            "폭*높이*깊이",
            "*.py 와 *.txt",
            "src/**/*.py, tests/**/*.py",
            "010-****-1234, 1234-****-****-5678",
            "김** 님, 이** 님",
            "김**, 이**, 박**",
            "- 김**: 완료",
            '"김**", "이**"',
            "김**·이**·박**",
            "예약자: 김**/성인 2명, 이**/성인 1명",
            "고마워~~! 내일 봐~~",
            "이름(*), 전화(*)",
            "_보고서_최종.docx",
            '"**/*.py"와 **/node_modules/**',
            "__init__.py 와 snake_case_name",
            "**열린 채로",
        ):
            with self.subTest(text=text):
                shown = text.removeprefix("- ")
                self.assertEqual(self.write(text).toPlainText(), shown)
                if text != "**열린 채로":  # Marks at the very end stay hidden while more can follow.
                    early = self.write(text, final=False).toPlainText()
                    self.assertEqual(early.rstrip("*"), shown.rstrip("*"))
                self.assertEqual(self.bold(text), [])
        self.assertEqual(self.bold("`**a**`"), [])

    def test_only_web_addresses_become_links(self):
        page = "https://example.com/a"
        for text, links in (
            ("[문서](https://example.com/a)", [("문서", page)]),
            ("https://example.com/a에서", [(page, page)]),
            ("(https://example.com/a)를", [(page, page)]),
            ("**https://example.com/a**에서", [(page, page)]),
            ("<https://example.com/a>", [(page, page)]),
            ("https://e.com/?q=1&b=2#c.", [("https://e.com/?q=1&b=2#c",) * 2]),
            *(
                (page + tail, [(page, page)])
                for tail in ("입니다.", "에서도", "예요.", "까지", "에서(또는", "인데,", "하고", "を開く")
            ),
            ("https://e.com하고", [("https://e.com",) * 2]),
            ("https://e.com(예시)", [("https://e.com",) * 2]),
            ("https://e.com入口", [("https://e.com",) * 2]),
            ("https://e.com/kr/입니다.", [("https://e.com/kr/",) * 2]),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.links(text), links)
        for name in (
            "2024년_하계_올림픽",
            "iPhone16프로",
            "서울_지하철_2호선",
            "아이폰_(1세대)",
            "이순신",
            "LG에너지솔루션",
        ):
            url = "https://ko.wikipedia.org/wiki/" + name
            with self.subTest(url=url):
                ((shown, href),) = self.links(url + " 참고")
                self.assertEqual(shown, url)
                self.assertEqual(unquote(href), url)
        for text in (
            "`https://e.com`",
            "```\nhttps://e.com\n```",
            "ftp://e.com/x",
            "https:///x",
            "https://google.com@evil.example/",
            "[a](https://google.com@evil.example/)",
            "[a](https://evil.example\\@google.com/)",
            "[a](file:///c:/x)",
            "[a](//srv/x)",
            "[a](\\\\srv\\x)",
            "[a](C:/x/y.md)",
            "[a](JaVaScRiPt:x)",
            "[a](&#x6A;avascript:x)",
            "[a](data:text/html,x)",
            "[a](ms-settings:x)",
            "[a](search-ms:query=x)",
            "[a](mailto:a@b.c)",
            "<javascript:alert(1)>",
            "<file:///c:/x>",
            "[a](https:evil.example)",
            "[a](https://e.com:99999/)",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.links(text), [])
                self.assertFalse(has_links(self.write(text)))
        self.assertTrue(has_links(self.write("[문서](https://example.com/a)")))
        self.assertEqual(target("https://example.com/a"), page)
        for href in ("", "file:///c:/x", "https://a@b.com/", "https://e.com/<b>", "javascript:x"):
            self.assertEqual(target(href), "")

    def test_a_link_that_names_another_site_shows_the_real_one(self):
        for text, shown in (
            ("[google.com](https://evil.example/)", "google.com (evil.example)"),
            ("[ｇｏｏｇｌｅ．ｃｏｍ](https://evil.example/)", "ｇｏｏｇｌｅ．ｃｏｍ (evil.example)"),
            ("[goo\u200bgle.com](https://evil.example/)", "goo\u200bgle.com (evil.example)"),
            ("[`google.com`](https://evil.example/)", "google.com (evil.example)"),
            ("[192.168.0.1](https://evil.example/)", "192.168.0.1 (evil.example)"),
            *(
                (f"[{name}](https://evil.example/)", f"{name} (evil.example)")
                for name in (
                    "Google|google.com",
                    "구글 계정→google.com",
                    "support@google.com",
                    "login=google.com",
                    "google\ufe0f.com",
                    "goo\u034fgle.com",
                )
            ),
            ("[\u202emoc.elgoog](https://evil.example/)", "moc.elgoog (evil.example)"),
            ("[docs/README.md](https://github.com/x)", "docs/README.md"),
            ("https://e.com/a?id=com.kakao.talk#c.d",) * 2,
            ("https://\u0430pple.com/", "https://\u0430pple.com/ (xn--pple-43d.com)"),
            ("[파일](file:///C:/x)", "파일 (file:///C:/x)"),
            ("[www.google.com](https://google.com/)", "www.google.com"),
            ("[google.com](https://mail.google.com/)", "google.com"),
            ("[공식 문서 3.1.3](https://github.com/x)", "공식 문서 3.1.3"),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.write(text).toPlainText(), shown)

    def test_nothing_is_ever_loaded(self):
        hostile = [
            "![a](http://127.0.0.1:9/1.png)",
            "![](http://127.0.0.1:9/2.png)",
            "![a](file:///C:/Windows/win.ini)",
            "![a](//server/share/x.png)",
            r"![a](\\server\share\x.png)",
            "[![b](http://127.0.0.1:9/3.png)](https://e.com)",
            '<img src="http://127.0.0.1:9/4.png">',
            '<div style="background:url(http://127.0.0.1:9/5)">x</div>',
            "<style>@import url(http://127.0.0.1:9/6);</style>",
            "![a](data:image/png;base64,iVBORw0KGgo=)",
            "| a |\n|---|\n| ![t](http://127.0.0.1:9/7.png) |",
        ]
        for text in (*hostile, "\n\n".join(hostile)):
            for final in (True, False):
                doc = self.write(text, final=final)
                doc.setTextWidth(WIDTH)
                picture = QImage(300, 300, QImage.Format.Format_ARGB32)
                painter = QPainter(picture)
                doc.drawContents(painter)
                painter.end()
                self.assertEqual(doc.asked, [])
                self.assertNotIn("\ufffc", doc.toPlainText())
                for style in doc.allFormats():
                    self.assertFalse(style.isImageFormat())
                    self.assertFalse(style.hasProperty(QTextFormat.Property.BackgroundImageUrl))
        # The same check does notice Qt's own importer.
        doc = Document()
        doc.setMarkdown(hostile[0])
        doc.size()
        painter = QPainter(picture)
        doc.drawContents(painter)
        painter.end()
        self.assertTrue(doc.asked)

    def test_a_reply_without_markdown_keeps_every_space_and_line(self):
        for text in (
            "네",
            "가\n나\n\n다",
            "가\n\n\n나  다\n   들여쓴 줄",
            "AT&T 1 < 2 > 0 [참고] (a) #태그 $5 ~ $10",
            "<b>태그</b>",
            "2026. 12. 31. 기준",
            "C:\\Users\\me 폴더",
            "",
        ):
            with self.subTest(text=text):
                doc = self.write(text)
                self.assertEqual(doc.toPlainText(), text)
                self.assertEqual(self.copied(doc), text)

    def test_blocks_and_what_a_selection_copies(self):
        doc = self.write(
            "앞 문단\n둘째 줄\n\n- 하나 **둘**\n- 셋\n  1. 안쪽\n\n| 가 | 나 |\n|---|---|\n| 1 | 2 |\n| 3 | 4 |\n\n"
            "```py\nx = 1\n\ny = 2\n```\n\n> 인용\n\n5. 다섯\n6. 여섯"
        )
        whole = self.copied(doc)
        for part in (
            "앞 문단\n둘째 줄",
            "- 하나 둘\n- 셋\n  1. 안쪽",
            "가\t나\n1\t2\n3\t4",
            "x = 1\n\ny = 2",
            "인용",
            "5. 다섯\n6. 여섯",
        ):
            self.assertIn(part, whole)
        self.assertFalse(re.search("[\u2028\u2029\ufdd0\ufdd1\ufffc\xa0]", whole))
        self.assertEqual(self.copied(doc, "하나", "하나"), "하나")

    def test_a_selection_copies_only_the_markers_of_its_own_lines(self):
        doc = self.write("- 하나\n- 둘\n\n10. 열")
        cursor = QTextCursor(doc.findBlockByNumber(0))
        cursor.setPosition(doc.findBlockByNumber(1).position(), QTextCursor.MoveMode.KeepAnchor)
        self.assertEqual(selected(cursor), "- 하나\n")

    def test_windows_paths_keep_their_backslashes(self):
        for text, shown in (
            (r"**설정**: C:\Users\me\.ssh\config", r"설정: C:\Users\me\.ssh\config"),
            (r"**폴더** \\NAS\사진\_백업", r"폴더 \\NAS\사진\_백업"),
            (r"**이름** snake\_case", "이름 snake_case"),
            (r"PIN:\*\*\*\*1234", "PIN:****1234"),
            (r"~~C:\old\dir~~ → C:\new", r"C:\old\dir → C:\new"),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.write(text).toPlainText(), shown)

    def test_a_list_in_a_deep_quote_keeps_the_format(self):
        for text in ("> > > - > a", "> > > 1. > a", "> > > - > - a"):
            with self.subTest(text=text):
                self.assertEqual(self.links(text + "\n\n[b](https://e.com/)"), [("b", "https://e.com/")])

    def test_a_table_too_wide_for_the_chat_becomes_rows(self):
        head = "| " + " | ".join(f"긴머리글자{n}" for n in range(6)) + " |\n" + "|---" * 6 + "|\n"
        doc = self.write(head + "| " + " | ".join(f"값{n}" for n in range(6)) + " |")
        text = doc.toPlainText()
        self.assertIn("값0", text)
        self.assertIn("긴머리글자5: 값5", text)

    def test_half_written_markdown_never_flashes_and_ends_the_same(self):
        reply = (
            '**배터리 확인** 결과입니다. 현재 **"82%"**이고 `저전력 모드`는 꺼짐.\n\n- **설정 > 배터리**를 여세요\n'
            "- [공식 안내](https://support.apple.com/ko-kr/108055)를 참고\n\n## 비교\n\n"
            "| 모델 | 용량 |\n|---|--:|\n| 16 Pro | 3582 |\n\n```powershell\nGet-Process | Select Name\n```\n\n끝"
        )
        for size in range(1, len(reply) + 1):
            shown = self.write(reply[:size], final=False).toPlainText()
            self.assertIsNone(re.search(r"\*\*|\]\(|\|-|```", shown), (reply[:size][-12:], shown[-20:]))
        self.assertEqual(self.write(reply, final=False).toPlainText(), self.write(reply).toPlainText())
        for text in ("**열린", "***열린", "ON/**열린"):
            self.assertEqual(self.bold(text, final=False), ["열린"])
            self.assertNotIn("*", self.write(text, final=False).toPlainText())

    def test_random_markup_never_raises(self):
        rng = random.Random(3)
        pieces = [
            "**",
            "*",
            "_",
            "`",
            "```\n",
            "\n",
            "\n\n",
            "- ",
            "1. ",
            "> ",
            "|",
            "|---|",
            "# ",
            "[",
            "](",
            ")",
        ]
        pieces += [
            "https://e.com/a",
            "가나",
            "text ",
            "<b>",
            "&amp;",
            "\\",
            "$$",
            "~~",
            "![",
            "\t",
            "    ",
            "\u2028",
            "\ufdd0",
        ]
        for _ in range(250):
            text = "".join(rng.choice(pieces) for _ in range(rng.randint(1, 40)))
            for final in (True, False):
                doc = self.write(text, final=final)
                self.assertLessEqual(self.width, WIDTH)
                self.copied(doc)


if __name__ == "__main__":
    unittest.main()
