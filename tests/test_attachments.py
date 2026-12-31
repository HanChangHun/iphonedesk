"""What a paste, a drop or a chosen file turns into. Never touches the real clipboard or the user's files."""

import base64
import io
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from PySide6.QtCore import QMimeData, QUrl
from PySide6.QtGui import QImage

from iphonedesk import attachments
from iphonedesk.attachments import File, Unusable, attachable, fits, pick, prepare
from tests import office_files as make
from tests.fixtures import desktop_app

CORNERS = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)]


def picture(width=640, height=400):
    """Four colored quarters, so that a turned or mirrored picture shows."""
    image = Image.new("RGB", (width, height), CORNERS[3])
    half = width // 2, height // 2
    for color, spot in zip(CORNERS, ((0, 0), (half[0], 0), (0, half[1])), strict=False):
        image.paste(color, (*spot, spot[0] + half[0], spot[1] + half[1]))
    return image


def saved(image, kind, **options):
    memory = io.BytesIO()
    image.save(memory, kind, **options)
    return memory.getvalue()


def mime(text=None, html=None, image=None, urls=(), **extra):
    data = QMimeData()
    if urls:
        data.setUrls([QUrl(url) if "://" in url else QUrl.fromLocalFile(url) for url in urls])
    if html:
        data.setHtml(html)
    if text is not None:
        data.setText(text)
    if image:
        data.setImageData(image)
    for name, value in extra.items():
        kind, _, index = name.partition("__")
        data.setData(attachments.OFFER.format(kind) + (f";index={index}" if index else ""), value)
    return data


def qt_image(alpha=255):
    image = QImage(64, 32, QImage.Format.Format_ARGB32)
    image.fill(alpha << 24 | 0xC81E28)
    return image


class AttachmentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = desktop_app()

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def decoded(self, file):
        return Image.open(io.BytesIO(base64.b64decode(file.data))).convert("RGB")

    def corners(self, file):
        image = self.decoded(file)
        width, height = image.size
        x, y = width // 8, height // 8
        spots = ((x, y), (width - x - 1, y), (x, height - y - 1), (width - x - 1, height - y - 1))
        return [image.getpixel(spot) for spot in spots]

    def refused(self, source, reason):
        with self.assertRaises(Unusable) as caught:
            prepare(source)
        self.assertEqual(str(caught.exception), reason)

    def test_text_wins_over_the_picture_that_office_programs_add(self):
        shown = '<img src="https://example.com/a.png">'
        for name, data, attach in (
            ("screenshot", mime(image=qt_image()), True),
            ("browser picture", mime(html=shown, image=qt_image()), True),
            ("browser with address", mime("https://example.com/a.png", shown, qt_image()), True),
            ("Excel", mime("1\t2\r\n", "<table>", qt_image()), False),
            ("Word with a link", mime("see https://example.com", "<p>see" + shown, qt_image()), False),
            ("blank text", mime(" \r\n", shown, qt_image()), True),
            ("text", mime("hello"), False),
            ("web address", mime(urls=["https://example.com/a.png"]), False),
            ("files", mime(urls=["C:/Windows/win.ini", "C:/Windows"]), True),
            ("nothing", mime(), False),
        ):
            with self.subTest(name):
                self.assertEqual(bool(pick(data)), attach)
        self.assertTrue(attachable(mime(image=qt_image())))
        self.assertFalse(attachable(mime("1\t2", image=qt_image())))

    def test_a_file_dragged_out_of_a_browser_or_zip_has_no_path(self):
        def named(*names, size=0):
            """A name that ends with a backslash is a folder."""
            rows = b""
            for name in names:
                kind = 0x10 if name.endswith("\\") else 0x20
                rows += b"\0" * 36 + struct.pack("<I24xII", kind, size >> 32, size & 0xFFFFFFFF)
                rows += name.rstrip("\\").encode("utf-16-le").ljust(520, b"\0")
            return struct.pack("<I", len(names)) + rows

        raw = saved(picture(), "PNG")
        found = pick(mime(FileGroupDescriptorW=named("a.png"), FileContents__0=raw))
        self.assertEqual(found, [("a.png", raw)])
        link = mime("link", FileGroupDescriptorW=named("link.url"), FileContents__0=b"[InternetShortcut]")
        self.assertEqual(pick(link), [])
        self.assertEqual(pick(mime(FileGroupDescriptorW=b"\1\0\0\0junk")), [])
        mixed = mime(
            FileGroupDescriptorW=named("현장.png", "폴더\\계약서.docx", "clip.mov"),
            FileContents__0=raw,
            FileContents__1=b"PK",
            FileContents__2=b"film",
        )
        self.assertTrue(attachable(mixed))
        self.assertEqual(
            pick(mixed), [("현장.png", raw), ("계약서.docx", b"PK"), ("clip.mov", attachments.UNKNOWN)]
        )
        self.refused(("clip.mov", attachments.UNKNOWN), attachments.UNKNOWN)
        # Explorer lists a folder from a ZIP before its files.
        folder = mime(FileGroupDescriptorW=named("영수증\\", "영수증\\1.png"), FileContents__1=raw)
        self.assertEqual(pick(folder), [("1.png", raw)])
        small = mime(FileGroupDescriptorW=named("app.ini", size=3), FileContents__0=b"a=1")
        self.assertEqual(pick(small), [("app.ini", b"a=1")])
        self.assertEqual(
            len(pick(mime(FileGroupDescriptorW=named(*["a.png"] * 8)))), 8
        )  # Says it's too many.
        film = mime(FileGroupDescriptorW=named("a.pdf", size=5 << 32), FileContents__0=b"%PDF-")
        self.assertEqual(pick(film), [("a.pdf", attachments.LARGE)])
        mail = mime("From: a", FileGroupDescriptorW=named("Hello.msg"), FileContents__0=b"mail")
        self.assertEqual((attachable(mail), pick(mail)), (False, []))

    def test_a_temporary_file_is_read_before_its_program_deletes_it(self):
        path = self.folder / "from zip.png"
        path.write_bytes(saved(picture(), "PNG"))
        (source,) = pick(mime(urls=[str(path)]))
        path.unlink()
        self.assertEqual(prepare(source).name, "from zip.png")

    def test_pictures_stay_upright_and_lose_everything_but_the_picture(self):
        turned = {3: Image.Transpose.ROTATE_180, 6: Image.Transpose.ROTATE_90, 8: Image.Transpose.ROTATE_270}
        for orientation, transpose in turned.items():
            exif = Image.Exif()
            exif[0x112], exif[0x10E] = orientation, "Secret place"
            raw = saved(picture().transpose(transpose), "JPEG", exif=exif, quality=95)
            self.assertIn(b"Secret", raw)
            file = prepare(("IMG_1.jpg", raw))
            self.assertEqual(
                (file.name, file.mime, self.decoded(file).size), ("IMG_1.jpg", "image/jpeg", (640, 400))
            )
            for got, want in zip(self.corners(file), CORNERS, strict=True):
                self.assertLess(max(abs(a - b) for a, b in zip(got, want, strict=True)), 20)
            self.assertNotIn(b"Secret", base64.b64decode(file.data))
        for kind in ("PNG", "GIF", "WEBP", "BMP"):
            file = prepare(("wrong.txt", saved(picture(), kind)))  # Only the content counts.
            self.assertEqual(self.decoded(file).size, (640, 400), kind)
            self.assertEqual((file.thumb.width(), file.thumb.height()), (attachments.THUMB,) * 2)

    def test_avif_needs_no_windows_codec(self):
        file = prepare(("a.avif", saved(picture(), "AVIF", quality=90)))
        self.assertEqual(self.decoded(file).size, (640, 400))
        for got, want in zip(self.corners(file), CORNERS, strict=True):
            self.assertLess(max(abs(a - b) for a, b in zip(got, want, strict=True)), 30)

    def test_heic_that_cannot_be_placed_is_refused(self):
        box = b"\0\0\0\x18ftypheic\0\0\0\0mif1heic"
        size = b"\0\0\0\x14ispe\0\0\0\0" + struct.pack(">II", 640, 400)
        for raw in (box, box + size, box + size + b"imir", box + size + b"clap" + bytes(200)):
            self.refused(("a.heic", raw), attachments.HEIC)
        large = b"\0\0\0\x14ispe\0\0\0\0" + struct.pack(">II", 20000, 20000)
        self.refused(("a.heic", box + large), attachments.LARGE_PICTURE)
        self.refused(("a.mov", b"\0\0\0\x14ftypqt  \0\0\0\0qt  "), attachments.UNKNOWN)

    def test_size_and_transparency(self):
        file = prepare(("shot.png", saved(picture(1206, 2622), "PNG")))
        self.assertEqual((file.mime, self.decoded(file).size), ("image/png", (1206, 2622)))
        file = prepare(("large.png", saved(picture(6000, 4000), "PNG")))
        width, height = self.decoded(file).size
        self.assertLessEqual(max(width, height), attachments.MAX_EDGE)
        self.assertLessEqual(width * height, attachments.MAX_AREA * 1.01)
        noise = Image.effect_noise((2400, 1500), 120).convert("RGB")
        file = prepare(("noise.png", saved(noise, "PNG")))
        self.assertLessEqual(len(base64.b64decode(file.data)), attachments.MAX_PICTURE)
        self.assertEqual(file.mime, "image/jpeg")
        clear = Image.new("RGBA", (50, 50), (0, 0, 0, 0))
        self.assertEqual(self.corners(prepare(("clear.png", saved(clear, "PNG")))), [(255,) * 3] * 4)
        # Some programs leave the alpha of a copied picture at zero.
        self.assertEqual(self.corners(prepare(qt_image(0)))[0], (200, 30, 40))
        self.assertEqual(self.corners(prepare(qt_image(128)))[0], (227, 142, 147))

    def test_what_cannot_be_attached_says_why(self):
        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

        header = struct.pack(">II5B", 100000, 100000, 1, 0, 0, 0, 0)
        bomb = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(bytes(99)))
        empty = self.folder / "empty.txt"
        empty.touch()
        shortcut = self.folder / "damaged.lnk"
        shortcut.write_bytes(b"L\0\0\0" + bytes(100))
        large = self.folder / "large.bin"
        with large.open("wb") as file:
            file.truncate(attachments.MAX_FILE + 1)
        for source, reason in (
            (("bomb.png", bomb), attachments.LARGE_PICTURE),
            (("cut.png", saved(picture(), "PNG")[:300]), attachments.BROKEN),
            (("a.exe", b"MZ\x90\0\3\0\0\0" + bytes(100)), attachments.UNKNOWN),
            (("a.tiff", saved(picture(), "TIFF")), attachments.UNKNOWN),
            (
                ("a.csv", "AB-100,ワイヤレスイヤホン 黒,1,3980,在庫あり\n".encode("shift-jis") * 9),
                attachments.UNKNOWN,
            ),
            (("a.csv", "订单编号,无线蓝牙耳机,黑色,数量\n".encode("gb18030") * 9), attachments.UNKNOWN),
            (str(shortcut), attachments.UNKNOWN),
            (str(self.folder), attachments.FOLDER),
            (str(self.folder / "gone.png"), attachments.MISSING),
            ("//./pipe/x", attachments.MISSING),
            (str(empty), attachments.EMPTY),
            (str(large), attachments.LARGE),
            (("locked.docx", make.locked_office()), "암호가 걸린 문서는 첨부할 수 없습니다."),
            (("copy.hwp", make.hwp(5)), "보호된 문서라 내용을 읽을 수 없습니다."),
            (("broken.docx", make.docx()[:900]), attachments.DAMAGED),
        ):
            with self.subTest(source=str(source)[:40]):
                self.refused(source, reason)

    def test_text_files_and_documents_become_text(self):
        for raw in (
            "한글 메모\r\n둘째".encode(),
            "한글 메모\n둘째".encode("cp949"),
            "한글 메모\n둘째".encode("utf-16"),
        ):
            file = prepare(("a.txt", raw))
            self.assertEqual((file.data, file.mime, file.note, file.warning), ("한글 메모\n둘째", "", "", ""))
        # SVG could load other files, so its source goes in as text.
        self.assertEqual(prepare(("a.svg", b"<svg/>")).data, "<svg/>")
        self.assertEqual(prepare(("note.txt", b"GIF89a is a format")).data, "GIF89a is a format")
        self.assertEqual(prepare(("notes.md", b"# PDF\nIt starts with %PDF-1.7.")).mime, "")
        line = "2026-12-31 연결했습니다.\n"
        for raw in (line.encode() * 9 + "끝".encode()[:2], line.encode() * 40 + "한글".encode("cp949")):
            file = prepare(("a.log", raw))
            self.assertTrue(file.data.startswith(line * 9))
            self.assertEqual(file.warning, attachments.GAPS)
        path = self.folder / "보고서.hwp"
        path.write_bytes(make.hwp())
        file = prepare(str(path))
        self.assertEqual((file.name, file.mime), ("보고서.hwp", ""))
        self.assertTrue(file.data.startswith("한글 문서 제목 Title"))
        file = prepare(("a.pdf", b"\n\n" + make.pdf("첫 쪽", None)))
        self.assertIn("1 of 2 pages have no text", file.note)
        self.assertEqual(file.warning, attachments.BLANK)

    def test_a_long_text_is_cut_and_both_sides_are_told(self):
        with patch.object(attachments, "MAX_TEXT", 10):
            file = prepare(("long.txt", "가".encode() * 11))
        self.assertEqual((file.data, file.warning), ("가" * 10, attachments.CUT))
        self.assertIn("Only the beginning", file.note)

    def test_the_document_helper_can_hang_or_crash(self):
        for reply in (([], True), ([], False), ([{"ok": False, "error": "strange"}], False)):
            with patch.object(attachments, "run_once", return_value=reply):
                self.refused(("a.pdf", b"%PDF-1.7"), attachments.DAMAGED)

    def test_one_message_never_exceeds_a_line_of_either_cli(self):
        from iphonedesk.chat_process import MAX_LINE

        full = File("a", "A" * (4 * ((attachments.MAX_PICTURE + 2) // 3)), "image/png")
        text = File("b", "가" * attachments.MAX_TEXT)
        self.assertTrue(fits([full] * 4 + [text]))
        self.assertTrue(fits([full] * 5))
        self.assertFalse(fits([full] * 6))
        self.assertFalse(fits([text, File("c", "x")]))
        # Each letter can take six bytes when JSON escapes it. Leave room for the message and its history.
        self.assertLess(5 * len(full.data) + 6 * attachments.MAX_TEXT + 200_000, MAX_LINE)


if __name__ == "__main__":
    unittest.main()
