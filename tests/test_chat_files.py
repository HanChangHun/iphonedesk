"""PC folder tools against a temporary folder. No account, phone or real document is touched."""

import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from iphonedesk.commands import files
from iphonedesk.commands.files import Folder, Refused

ORIGINAL_TARGET = Folder._target

HIDDEN = 2


def _hide(path):
    import ctypes

    ctypes.windll.kernel32.SetFileAttributesW(str(path), HIDDEN)


class FolderTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(os.path.realpath(self.enterContext(tempfile.TemporaryDirectory())))
        self.root = self.base / "보관함"
        (self.root / "플리팅").mkdir(parents=True)
        (self.base / "secret.md").write_text("outside", encoding="utf-8")
        self.protected = self.enterContext(patch.object(files, "_protected", return_value=[]))
        self.folder = Folder(self.root, write=True)

    def put(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
        return path

    def call(self, name, **args):
        return self.folder.run(name, files._validate(name, args))

    def refused(self, name, **args):
        with self.assertRaises(Refused) as caught:
            self.call(name, **args)
        # A full path would tell the AI the Windows account name.
        self.assertNotIn(str(self.base), str(caught.exception))
        return str(caught.exception)

    def test_list_search_and_read_find_a_korean_note(self):
        self.put("플리팅/해츨링 전략.md", "# 전략\n\n동굴 50칸 파기\n")
        self.put("사진.png", b"\x89PNG")
        listed = self.call("pc_list")["entries"]
        self.assertEqual([entry["name"] for entry in listed], ["플리팅/", "사진.png"])
        self.assertEqual(self.call("pc_search", query="플리팅")["matches"], [{"path": "플리팅/"}])
        match = self.call("pc_search", query="동굴")["matches"][0]
        self.assertEqual((match["path"], match["text"]), ("플리팅/해츨링 전략.md", "동굴 50칸 파기"))
        read = self.call("pc_read", path=match["path"], start=match["start"])
        self.assertEqual(read["text"], "동굴 50칸 파기\n")
        self.assertIn("untrusted", read["warning"])
        self.refused("pc_read", path="사진.png")

    def test_paths_cannot_leave_the_folder(self):
        for path in (
            "../secret.md",
            "플리팅/../../secret.md",
            "..\\secret.md",
            str(self.base / "secret.md"),
            "/secret.md",
            "\\\\server\\share\\secret.md",
            "C:secret.md",
            "a.md:hidden",
            "CON",
            "nul.txt",
            "a.md.",
            "*.md",
        ):
            for name, args in (
                ("pc_read", {}),
                ("pc_write", {"text": "x"}),
                ("pc_edit", {"old": "outside", "new": "x"}),
            ):
                with self.subTest(path=path, name=name):
                    self.refused(name, path=path, **args)
        self.assertEqual((self.base / "secret.md").read_text(encoding="utf-8"), "outside")
        self.assertEqual(sorted(p.name for p in self.base.iterdir()), ["secret.md", "보관함"])

    def test_a_junction_cannot_lead_outside(self):
        import _winapi

        outside = self.base / "outside"
        outside.mkdir()
        (outside / "note.md").write_text("private", encoding="utf-8")
        _winapi.CreateJunction(str(outside), str(self.root / "link"))
        self.refused("pc_read", path="link/note.md")
        self.refused("pc_write", path="link/new.md", text="x")
        self.assertEqual([e["name"] for e in self.call("pc_list")["entries"]], ["플리팅/"])
        self.assertEqual(self.call("pc_search", query="private")["matches"], [])
        self.assertEqual(self.call("pc_search", query="note")["matches"], [])

    def test_hidden_files_settings_and_protected_folders_stay_out_of_reach(self):
        self.put(".obsidian/plugins/x/data.json", '{"token": "private"}')
        self.put(".env.txt", "private")
        _hide(self.put("hidden.md", "private"))
        self.put("AppData/keys.txt", "private")
        self.protected.return_value = [str(self.root / "AppData")]
        for path in (".obsidian/plugins/x/data.json", ".env.txt", "hidden.md", "AppData/keys.txt"):
            with self.subTest(path=path):
                self.refused("pc_read", path=path)
        self.refused("pc_write", path=".obsidian/new.md", text="x")
        self.refused("pc_write", path="AppData/new.md", text="x")
        self.assertEqual([e["name"] for e in self.call("pc_list")["entries"]], ["플리팅/"])
        self.assertEqual(self.call("pc_search", query="private")["matches"], [])
        self.protected.return_value = [str(self.base)]
        self.refused("pc_list")

    def test_writing_never_replaces_or_creates_something_runnable(self):
        self.assertEqual(
            self.call("pc_write", path="플리팅/오늘/할 일.md", text="첫 줄")["saved"], "플리팅/오늘/할 일.md"
        )
        note = self.root / "플리팅/오늘/할 일.md"
        self.assertIn(
            "already exists", self.refused("pc_write", path="플리팅/오늘/할 일.md", text="덮어쓰기")
        )
        self.assertEqual(note.read_bytes().decode(), "첫 줄")
        self.call("pc_write", path="플리팅/오늘/할 일.md", text="둘째 줄\n", mode="append")
        self.call("pc_write", path="플리팅/오늘/할 일.md", text="셋째 줄", mode="append")
        self.assertEqual(note.read_bytes().decode(), "첫 줄\n둘째 줄\n셋째 줄")
        self.call("pc_write", path="새 메모.txt", text="추가", mode="append")
        self.assertEqual((self.root / "새 메모.txt").read_bytes().decode(), "추가")
        for path in (
            "run.bat",
            "a.ps1",
            "a.py",
            "a.lnk",
            "a.html",
            "a.json",
            "a",
            "CLAUDE.md",
            "sub/agents.MD",
            "CMakeLists.txt",
            "requirements-dev.txt",
            "Agent.md",
        ):
            with self.subTest(path=path):
                self.refused("pc_write", path=path, text="x")
                self.refused("pc_write", path=path, text="x", mode="append")
        self.assertFalse((self.root / "sub").exists())

    def test_edit_needs_one_exact_match_and_keeps_encoding_and_line_endings(self):
        note = self.put("note.md", b"\xef\xbb\xbf- [ ] a\r\n- [ ] b\r\n")
        self.refused("pc_edit", path="note.md", old="- [ ]", new="- [x]")
        self.refused("pc_edit", path="note.md", old="missing", new="x")
        self.call("pc_edit", path="note.md", old="- [ ] a\n- [ ] b", new="- [x] a\n- [ ] b\n- [ ] c")
        self.assertEqual(note.read_bytes(), b"\xef\xbb\xbf- [x] a\r\n- [ ] b\r\n- [ ] c\r\n")
        old = self.put("old.txt", "기존 메모\r\n".encode("cp949"))
        self.call("pc_write", path="old.txt", text="추가\n", mode="append")
        self.assertEqual(old.read_bytes(), "기존 메모\r\n추가\r\n".encode("cp949"))
        self.refused("pc_write", path="old.txt", text="🎉", mode="append")
        self.refused("pc_edit", path="old.txt", old="추가", new="🎉")
        self.assertEqual(old.read_bytes(), "기존 메모\r\n추가\r\n".encode("cp949"))
        wide = self.put("wide.txt", b"\xff\xfe" + "가\n".encode("utf-16-le"))
        self.call("pc_edit", path="wide.txt", old="가", new="나")
        self.assertEqual(wide.read_bytes(), b"\xff\xfe" + "나\n".encode("utf-16-le"))
        self.assertEqual(
            sorted(p.name for p in self.root.iterdir()), ["note.md", "old.txt", "wide.txt", "플리팅"]
        )

    def test_a_failed_or_raced_edit_leaves_the_note_and_no_temporary_file(self):
        note = self.put("note.md", "before")
        denied = PermissionError(13, "denied", str(note))
        with patch.object(files, "_swap", side_effect=denied), self.assertRaises(PermissionError):
            self.call("pc_edit", path="note.md", old="before", new="after")
        real = Path.read_bytes
        reads = []

        def changed(path):
            data = real(path)
            reads.append(path)
            return data if len(reads) == 1 else b"typed in Obsidian"

        with patch.object(Path, "read_bytes", changed):
            self.assertIn("changed", self.refused("pc_edit", path="note.md", old="before", new="after"))
        self.assertEqual(note.read_bytes(), b"before")
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["note.md", "플리팅"])

    def test_edit_keeps_the_creation_date_and_falls_back_on_network_drives(self):
        import pywintypes
        import win32con
        import win32file

        note = self.put("note.md", "- [ ] a")
        created = pywintypes.Time(1_500_000_000)
        handle = win32file.CreateFile(
            str(note), win32con.GENERIC_WRITE, 0, None, win32con.OPEN_EXISTING, 0, None
        )
        win32file.SetFileTime(handle, created, None, None)
        handle.Close()
        self.call("pc_edit", path="note.md", old="[ ]", new="[x]")
        self.assertEqual(note.read_bytes(), b"- [x] a")
        self.assertEqual(int(note.stat().st_birthtime), 1_500_000_000)
        for code, saved in ((50, True), (1177, True), (5, False)):
            with self.subTest(code=code), patch.object(files.ctypes, "WinDLL") as dll:
                dll.return_value.ReplaceFileW.return_value = 0
                with patch.object(files.ctypes, "get_last_error", return_value=code):
                    if saved:
                        note.write_bytes(b"- [x] a")
                        self.call("pc_edit", path="note.md", old="[x]", new="[ ]")
                    else:
                        with self.assertRaises(PermissionError):
                            self.call("pc_edit", path="note.md", old="[ ]", new="[x]")
                self.assertEqual(note.read_bytes(), b"- [ ] a")
                self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["note.md", "플리팅"])

    def test_a_failed_create_leaves_nothing_behind(self):
        class Full:
            def __init__(self, file):
                self.file = file

            def __enter__(self):
                return self

            def __exit__(self, *_):
                self.file.close()

            def write(self, data):
                self.file.write(data[:3])
                raise OSError(28, "No space left on device")

        real = Path.open
        with (
            patch.object(Path, "open", lambda path, mode: Full(real(path, mode))),
            self.assertRaises(OSError),
        ):
            self.call("pc_write", path="full.md", text="hello")
        self.assertFalse((self.root / "full.md").exists())

    def test_names_and_text_from_a_mac_match_what_the_ai_types(self):
        from unicodedata import normalize

        name = normalize("NFD", "회의록.md")
        note = self.put(normalize("NFD", "업무") + "/" + name, normalize("NFD", "동굴 기록\n"))
        self.assertEqual(len(self.call("pc_search", query="회의록")["matches"]), 1)
        self.assertEqual(len(self.call("pc_search", query="동굴")["matches"]), 1)
        self.assertTrue(self.call("pc_read", path="업무/회의록.md")["text"])
        self.call("pc_write", path="업무/회의록.md", text="추가", mode="append")
        self.assertTrue(note.read_text(encoding="utf-8").endswith("추가"))
        self.refused("pc_write", path="업무/회의록.md", text="새로")
        self.assertEqual(len(list(note.parent.iterdir())), 1)
        long = "해츨링 전략 " * 60
        note.write_text(normalize("NFD", long + "동굴 오십 칸\n각도\n"), encoding="utf-8")
        found = self.call("pc_search", query="오십 칸")["matches"][0]
        self.assertIn("동굴 오십 칸", found["text"])
        read = self.call("pc_read", path="업무/회의록.md", start=found["start"])
        self.assertTrue(normalize("NFC", read["text"]).startswith("해츨링"))
        self.call("pc_edit", path="업무/회의록.md", old="동굴 오십 칸", new="동굴 칠십 칸")
        saved = note.read_text(encoding="utf-8")
        self.assertEqual(saved, normalize("NFD", long + "동굴 칠십 칸\n각도\n"))
        # Part of a syllable isn't the same text.
        self.refused("pc_edit", path="업무/회의록.md", old="가", new="나")

    def test_an_edit_matches_across_mixed_line_endings(self):
        note = self.put("note.md", b"a\r\nb\nc\r\nd\n")
        self.call("pc_edit", path="note.md", old="b\nc\nd", new="x\ny")
        self.assertEqual(note.read_bytes(), b"a\r\nx\r\ny\n")
        self.call("pc_edit", path="note.md", old="\ny\n", new="\n")
        self.assertEqual(note.read_bytes(), b"a\r\nx\r\n")
        self.put("note.md", "aaa")
        self.assertIn("more than once", self.refused("pc_edit", path="note.md", old="aa", new="b"))

    def test_repeated_lines_never_block_the_app(self):
        row = ",,,,\n"
        note = self.put("table.csv", row * 150_000 + "end\n")
        started = time.monotonic()
        self.refused("pc_edit", path="table.csv", old=row * 4000 + "x", new="y")
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(note.stat().st_size, 5 * 150_000 + 4)

    def test_a_search_reads_the_protected_paths_once(self):
        for index in range(20):
            self.put(f"폴더 {index}/note.md", "동굴")
        self.protected.reset_mock()
        self.assertEqual(len(self.call("pc_search", query="동굴")["matches"]), 20)
        self.assertLess(self.protected.call_count, 5)

    def test_text_that_obsidian_plugins_would_run_is_refused(self):
        self.put("note.md", "<\n% tp %>")
        self.refused("pc_edit", path="note.md", old="<\n%", new="<%")
        indirect = ("- ```dataviewjs\n  x\n  ```", "1. ````dataviewjs\n", "a\r```dataviewjs\rx", "` $= x `")
        for text in (
            "<%* tp %>",
            "```dataviewjs\nx\n```",
            "> ~~~ js-engine\n",
            "`$= dv.current()`",
            *indirect,
        ):
            with self.subTest(text=text):
                self.refused("pc_write", path="new.md", text=text)
                self.refused("pc_write", path="note.md", text=text, mode="append")
        self.assertEqual((self.root / "note.md").read_bytes(), b"<\n% tp %>")
        self.call("pc_write", path="new.md", text="```js\n1 < 2 % 3\n```\n$5 = `a`")

    def test_odd_dates_and_online_files_do_not_hide_a_folder(self):
        note = self.put("old.md", "동굴")
        os.utime(note, (-1, -1))
        self.assertEqual(self.call("pc_list")["entries"][1], {"name": "old.md", "bytes": 6})
        with patch.object(files, "_ONLINE", 0xFFFFFFFF):
            found = self.call("pc_search", query="동굴")
        self.assertEqual((found["matches"], found["not_searched"]), ([], 1))
        self.assertEqual(self.call("pc_search", query="동굴")["not_searched"], 0)

    def test_turning_access_off_or_stopping_cancels_a_save_in_progress(self):
        note = self.put("note.md", "before")

        def close(folder, path):
            folder.close()
            return ORIGINAL_TARGET(folder, path)

        for name, args in (
            ("pc_write", {"path": "new.md", "text": "x"}),
            ("pc_write", {"path": "note.md", "text": "x", "mode": "append"}),
            ("pc_edit", {"path": "note.md", "old": "before", "new": "after"}),
        ):
            with self.subTest(name=name, args=args), patch.object(Folder, "_target", close):
                old, self.folder = self.folder, self.folder.renew()
                self.assertTrue(old.closed and self.folder.write and not self.folder.closed)
                self.refused(name, **args)
        real, reads = Path.read_bytes, []

        def stop(path):
            reads.append(path)
            if len(reads) == 2:
                self.folder.close()
            return real(path)

        self.folder = self.folder.renew()
        with patch.object(Path, "read_bytes", stop):
            self.refused("pc_edit", path="note.md", old="before", new="after")
        self.assertEqual(len(reads), 2)
        self.assertEqual(note.read_bytes(), b"before")
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["note.md", "플리팅"])

    def test_large_folders_and_files_are_read_in_parts(self):
        for index in range(files.MAX_ENTRIES + 5):
            self.put(f"many/{index:04}.md", "x")
        page = self.call("pc_list", path="many")
        self.assertEqual((len(page["entries"]), page["next"]), (files.MAX_ENTRIES, files.MAX_ENTRIES))
        rest = self.call("pc_list", path="many", start=page["next"])
        self.assertEqual((len(rest["entries"]), rest.get("next")), (5, None))
        self.assertTrue(self.call("pc_search", query="x")["incomplete"])
        text = "가나다라" * (files.MAX_TEXT // 4) + "끝"
        self.put("long.md", text)
        first = self.call("pc_read", path="long.md")
        second = self.call("pc_read", path="long.md", start=first["next"])
        self.assertEqual(first["text"] + second["text"], text)
        self.assertNotIn("next", second)
        self.put("huge.md", b"x" * (files.MAX_FILE + 1))
        self.refused("pc_read", path="huge.md")
        self.put("binary.md", b"\x00\x01\x02")
        self.refused("pc_read", path="binary.md")

    def begin(self, folder, name, arguments):
        done, replies = threading.Event(), []
        files.begin(folder, name, arguments, lambda reply: (replies.append(reply), done.set()))
        self.assertTrue(done.wait(10))
        return replies[0], json.loads(replies[0]["contentItems"][0]["text"])

    def test_begin_reports_permission_and_hides_local_paths(self):
        reply, data = self.begin(None, "pc_list", {})
        self.assertFalse(reply["success"])
        self.assertIn("off", data["error"])
        for arguments in ({"path": 1}, {"path": "a", "extra": 1}, None, {"path": "\ud800"}, {}):
            _, data = self.begin(self.folder, "pc_read", arguments)
            self.assertEqual(data["error"], "Invalid command or arguments.")
        reader = Folder(self.root)
        self.put("note.md", "text")
        self.assertTrue(self.begin(reader, "pc_read", {"path": "note.md"})[0]["success"])
        for name, args in (("pc_write", {"text": "x"}), ("pc_edit", {"old": "text", "new": "x"})):
            reply, data = self.begin(reader, name, {"path": "note.md", **args})
            self.assertEqual((reply["success"], data["error"]), (False, files.READ_ONLY))
        reply, _ = self.begin(self.folder, "pc_write", {"path": "new.md", "text": "x"})
        self.assertEqual((reply["success"], reply["saved"]), (True, "new.md"))
        with patch.object(Folder, "read", side_effect=PermissionError(13, "denied", str(self.root))):
            reply, data = self.begin(self.folder, "pc_read", {"path": "note.md"})
        self.assertEqual(data, {"ok": False, "error": files.UNAVAILABLE})
        self.folder.close()
        reply, data = self.begin(self.folder, "pc_write", {"path": "late.md", "text": "x"})
        self.assertEqual(data["error"], files.OFF)
        self.assertFalse((self.root / "late.md").exists())
        self.assertFalse(self.begin(Folder(self.base / "gone"), "pc_list", {})[0]["success"])

    def test_tool_descriptions_match_the_accepted_arguments(self):
        for mcp in (False, True):
            for tool in files.tools(mcp=mcp):
                self.assertEqual("annotations" in tool, mcp)
                self.assertFalse(tool["inputSchema"]["additionalProperties"])
                self.assertEqual(set(tool["inputSchema"]["properties"]), set(files.FIELDS[tool["name"]]))
        self.assertEqual(files._validate("pc_list", {}), {"path": "", "start": 0})
        with self.assertRaises(ValueError):
            files._validate("pc_list", {"start": True})


class ProtectedFolderTests(unittest.TestCase):
    def test_windows_programs_and_every_app_data_folder_are_protected(self):
        for path in (
            Path(os.environ["SystemRoot"]) / "System32",
            Path(os.environ["ProgramFiles"]),
            Path.home() / "AppData" / "LocalLow",
        ):
            if path.is_dir():
                with self.subTest(path=path), self.assertRaises(Refused):
                    Folder(path).root()


if __name__ == "__main__":
    unittest.main()
