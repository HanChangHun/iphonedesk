"""Local conversation persistence using disposable databases and synthetic text."""

import sqlite3
import time
import unicodedata
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from iphonedesk.chat_history import History, Session
from iphonedesk.chat_options import Options


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())) / "chat"
        self.history = History(self.folder)
        self.addCleanup(self.history.close)

    def test_restart_preserves_selected_conversation_and_exact_transcript(self):
        self.assertIsNone(self.history.last())
        self.assertEqual(self.history.list_sessions(), [])
        key = self.history.create("새 대화")
        self.history.select(key)
        self.history.rename(key, "  화면 확인  ")
        self.history.pin(key, True)
        transcript = [("user", "  설정을 열어 줘\n"), ("assistant", "열었어요. 📱"), ("system", "중단됨")]
        with patch("iphonedesk.chat_history.time.time_ns", return_value=1_777_000_000_123_456_789):
            for role, text in transcript:
                self.history.append(key, role, text)
        other = self.history.create("새 대화")
        self.history.close()

        reopened = History(self.folder)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.last(), key)
        self.assertEqual(reopened.get(key), Session(key, "화면 확인", True, False, 1_777_000_000, named=True))
        self.assertEqual(reopened.messages(key), transcript)
        self.assertEqual(reopened.messages(other), [])

    def test_pins_then_recent_activity_even_within_one_second(self):
        def order():
            return [item.id for item in self.history.list_sessions()]

        with patch("iphonedesk.chat_history.time.time_ns", side_effect=[100, 200, 300, 400]):
            first, second, third = (self.history.create("새 대화") for _ in range(3))
            self.assertEqual(order(), [third, second, first])
            self.history.append(first, "user", "홈으로 이동해 줘")
        self.assertEqual(order(), [first, third, second])
        self.history.pin(second, True)
        self.assertEqual(order(), [second, first, third])
        self.history.pin(second, False)
        self.assertEqual(order(), [first, third, second])

    def test_migrate_codex_only_database_and_keep_choices_per_chat(self):
        old = self.folder / "previous"
        old.mkdir()
        db = sqlite3.connect(old / "history.sqlite3")
        db.executescript("""
            CREATE TABLE sessions(id TEXT PRIMARY KEY, title TEXT, pinned INTEGER, archived INTEGER,
                                  selected INTEGER, updated_ns INTEGER);
            INSERT INTO sessions VALUES ('old', 'Old', 0, 0, 1, 1);
            CREATE TABLE messages(seq INTEGER PRIMARY KEY, session_id TEXT, role TEXT, body TEXT);
            INSERT INTO messages VALUES (1, 'old', 'user', 'Keep this');
        """)
        db.close()
        previous = History(old)
        self.addCleanup(previous.close)
        self.assertEqual(previous.get(previous.last()).options, Options())
        self.assertEqual(previous.preferred(), Options())
        self.assertEqual(previous.messages("old"), [("user", "Keep this")])
        previous.append("old", "assistant", "Kept")
        times = previous.times("old")
        self.assertEqual(times[0], 0)
        self.assertAlmostEqual(times[1], time.time(), delta=5)
        options = Options("claude", "opus", "high", True)
        key = self.history.create("Claude", options)
        self.history.select(key)
        with self.assertRaises(KeyError):
            self.history.configure(key, Options())
        self.assertEqual(self.history.get(key).options, options)
        options = Options("claude", "sonnet", "medium")
        self.history.configure(key, options)
        self.history.close()
        reopened = History(self.folder)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.get(reopened.last()).options, options)
        self.assertEqual(reopened.get(reopened.create("new")).options, Options())

    def test_blank_chat_preferences_survive_restart_per_provider_and_model(self):
        h = self.history
        self.assertIsNone(h.preferred())
        default = Options("codex", "", "high", True)
        first = Options("codex", "vision", "medium")
        second = Options("claude", "vision", "max", True)
        h.configure(None, default)
        h.configure(None, first)
        h.select(None, defaults=second)
        self.assertEqual(h.preferred(), second)
        self.assertEqual(h.preferred("codex"), first)
        self.assertEqual(h.preferred("codex", ""), default)
        self.assertIsNone(h.preferred("claude", ""))
        self.assertIsNone(h.preferred(model="vision"))
        h.select(None, defaults=default)
        h.close()

        reopened = History(self.folder)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.preferred(), default)
        self.assertEqual(reopened.preferred("codex"), default)
        self.assertEqual(reopened.preferred("codex", "vision"), first)
        self.assertEqual(reopened.preferred("claude", "vision"), second)
        self.assertEqual(reopened.list_sessions(), [])

    def test_only_explicit_changes_update_preferences(self):
        h = self.history
        selected = Options("claude", "opus", "high", True)
        older = Options("claude", "opus", "low")
        key = h.create("First", older)
        h.configure(key, selected)
        self.assertEqual(h.get(key).options, selected)
        self.assertEqual(h.preferred(), selected)
        other = h.create("Second", older)
        h.select(other, defaults=older)
        h.append(other, "user", "Different settings")
        self.assertEqual(h.get(other).options, older)
        self.assertEqual(h.preferred(), selected)
        h.select(None)
        self.assertEqual(h.preferred(), selected)
        h.configure(None, Options("claude"))
        h.select(key)
        h.close()

        reopened = History(self.folder)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.last(), key)
        self.assertEqual(reopened.get(key).options, selected)
        self.assertEqual(reopened.preferred(), Options("claude"))
        self.assertEqual(reopened.preferred("claude", "opus"), selected)

    def test_import_prefers_selected_and_latest_valid_unarchived_choices_once(self):
        h = self.history
        selected = Options("claude", "opus", "low")
        current = Options("codex", "vision", "high", True)
        with patch("iphonedesk.chat_history.time.time_ns", return_value=100):
            key = h.create("Selected", selected)
            h.select(key)
            h.create("Later", Options("claude", "opus", "high", True))
            h.create("Older model choice", Options("codex", "vision", "low"))
            h.create("Latest model choice", current)
            bad = h.create("Invalid", Options("codex", "vision", "medium"))
            h.archive(h.create("Archived", Options("claude", "old", "high", True)), True)
        with h._db:
            h._db.execute("UPDATE sessions SET fast = 2 WHERE id = ?", (bad,))
            h._db.execute("DROP TABLE preferences")
        h.close()

        imported = History(self.folder)
        self.addCleanup(imported.close)
        self.assertEqual(imported.preferred(), selected)
        self.assertEqual(imported.preferred("codex"), current)
        self.assertIsNone(imported.preferred("claude", "old"))
        imported.configure(None, Options("codex", "vision"))
        imported.close()
        reopened = History(self.folder)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.preferred(), Options("codex", "vision"))
        self.assertEqual(reopened.get(key).options, selected)

    def test_invalid_preference_never_uses_another_model_or_enables_fast(self):
        h = self.history
        h.configure(None, Options("codex", "other", "high", True))
        h.configure(None, Options("codex", "vision", "low", True))
        with h._db:
            h._db.execute("UPDATE preferences SET effort = '--invalid' WHERE model = 'vision'")
        self.assertIsNone(h.preferred())
        self.assertIsNone(h.preferred("codex"))
        self.assertIsNone(h.preferred("codex", "vision"))
        self.assertEqual(h.preferred("codex", "other"), Options("codex", "other", "high", True))

    def test_interrupted_import_retries_without_changing_the_selected_chat(self):
        options = Options("claude", "opus", "high", True)
        key = self.history.create("Selected", options)
        self.history.select(key)
        self.history._db.execute("DROP TABLE preferences")
        self.history.close()
        with (
            patch.object(History, "_remember", side_effect=sqlite3.OperationalError("full")),
            self.assertRaises(sqlite3.OperationalError),
        ):
            History(self.folder)

        reopened = History(self.folder)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.last(), key)
        self.assertEqual(reopened.preferred(), options)

    def test_failed_preference_save_rolls_back_selection_and_session_options(self):
        h = self.history
        key = h.create("Existing")
        h.select(key)
        before = Options("claude")
        h.configure(None, before)
        with self.assertRaises(KeyError):
            h.configure(key, Options("claude", "opus"))
        self.assertEqual(h.preferred(), before)
        h._db.execute(
            "CREATE TRIGGER refuse BEFORE INSERT ON preferences BEGIN SELECT RAISE(ABORT, 'error'); END"
        )
        changed = Options("codex", "vision", "high", True)
        with self.assertRaises(sqlite3.IntegrityError):
            h.configure(key, changed)
        with self.assertRaises(sqlite3.IntegrityError):
            h.select(None, defaults=changed)
        self.assertEqual(h.last(), key)
        self.assertEqual(h.get(key).options, Options())
        self.assertEqual(h.preferred(), before)

    def test_saved_options_never_become_cli_flags_or_fallback_providers(self):
        for args in [("other",), ("claude", "--tools"), ("claude", "", "--model"), ("codex", "a b")]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                Options(*args)

    def test_unicode_search_matches_literal_title_or_any_message_without_duplicates(self):
        key = self.history.create("Straße")
        self.history.append(key, "user", "배터리 90%_")
        self.history.append(key, "assistant", "배터리 상태")
        self.history.create("Battery 90xm")
        for query in (" STRASSE ", "배터리", "90%_", "%", "_"):
            with self.subTest(query=query):
                self.assertEqual(self.history.list_sessions(query), [self.history.get(key)])
        self.assertEqual(self.history.list_sessions("' OR 1=1 --"), [])
        # A Mac or an iPhone spells the letters of a Korean file name in parts.
        self.history.append(key, "user", "확인", (unicodedata.normalize("NFD", "분기 보고서.hwp"),))
        for query in ("보고서", unicodedata.normalize("NFD", "보고서")):
            self.assertEqual(self.history.list_sessions(query), [self.history.get(key)])

    def test_local_archive_and_restore_keep_messages(self):
        first = self.history.create("첫 대화")
        key = self.history.create("둘째 대화")
        self.history.append(key, "user", "테스트")
        self.history.select(first)
        self.history.select(key)
        self.history.archive(key, True)
        self.assertIsNone(self.history.last())
        self.assertEqual(self.history.list_sessions(), [self.history.get(first)])
        self.assertEqual(self.history.list_sessions("테스트", archived=True), [self.history.get(key)])
        self.history.select(first)
        with self.assertRaises(ValueError):
            self.history.select(key)
        self.history.archive(key, False)
        self.assertEqual(self.history.last(), first)
        self.assertEqual(self.history.list_sessions(archived=True), [])
        self.assertEqual(self.history.messages(key), [("user", "테스트")])

    def test_delete_removes_only_the_requested_conversation_and_its_messages(self):
        archived = self.history.create("삭제할 대화")
        kept = self.history.create("남길 대화")
        self.history.append(archived, "user", "질문")
        self.history.append(archived, "assistant", "답변")
        self.history.append(kept, "assistant", "그대로")
        self.history.archive(archived, True)
        self.history.select(kept)
        self.history.delete(archived)
        with self.assertRaises(KeyError):
            self.history.delete(archived)
        self.assertEqual(self.history.last(), kept)
        self.assertEqual(self.history.messages(kept), [("assistant", "그대로")])
        self.assertEqual(self.history.list_sessions(archived=True), [])
        self.history.delete(kept)
        self.history.close()
        reopened = History(self.folder)
        self.addCleanup(reopened.close)
        self.assertIsNone(reopened.last())
        self.assertEqual(reopened.list_sessions(), [])
        self.assertEqual(reopened._db.execute("SELECT * FROM messages").fetchall(), [])

    def test_failed_delete_rolls_back_message_removal(self):
        key = self.history.create("대화")
        self.history.append(key, "user", "내용")
        self.history.select(key)
        self.history._db.execute(
            "CREATE TRIGGER refuse BEFORE DELETE ON sessions BEGIN SELECT RAISE(ABORT, 'error'); END"
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.history.delete(key)
        self.assertEqual(self.history.last(), key)
        self.assertEqual(self.history.messages(key), [("user", "내용")])

    def test_delete_scrubs_user_and_assistant_text_title_and_freed_pages_before_restart(self):
        h = self.history
        self.assertEqual(h._db.execute("PRAGMA secure_delete").fetchone()[0], 1)
        self.assertEqual(h._db.execute("PRAGMA journal_mode").fetchone()[0], "delete")
        key = h.create("private-initial-title")
        h.rename(key, "private-edited-title")
        h.append(key, "user", "private-user-text" * 2400)
        h.append(key, "assistant", "private-reply-text" * 2400)
        keep = h.create("남길 대화")
        h.append(keep, "assistant", "보존")
        path = self.folder / "history.sqlite3"
        self.assertIn(b"private-user-text", path.read_bytes())
        h.delete(key)
        self.assertGreater(h._db.execute("PRAGMA freelist_count").fetchone()[0], 0)
        for file in self.folder.iterdir():
            self.assertNotIn(b"private-", file.read_bytes())
        self.assertEqual(h.messages(keep), [("assistant", "보존")])

    def test_first_open_removes_legacy_residue_and_preserves_current_and_archived_sessions(self):
        h = self.history
        h._db.executescript("PRAGMA secure_delete = OFF; PRAGMA user_version = 0;")
        options = Options("claude", "opus", "high", True)
        active = h.create("Keep", options)
        h.append(active, "user", "남길 메시지")
        h.pin(active, True)
        h.select(active)
        h.configure(active, options)
        archived = h.create("Archived")
        h.archive(archived, True)
        old = h.create("Removed")
        h.append(old, "assistant", "discarded-content" * 2400)
        h.delete(old)
        h.close()
        path = self.folder / "history.sqlite3"
        self.assertIn(b"discarded-content", path.read_bytes())
        reopened = History(self.folder)
        self.addCleanup(reopened.close)
        self.assertNotIn(b"discarded-content", path.read_bytes())
        self.assertEqual(reopened.last(), active)
        self.assertTrue(reopened.get(active).pinned)
        self.assertTrue(reopened.get(archived).archived)
        self.assertEqual(reopened.messages(active), [("user", "남길 메시지")])
        self.assertEqual(reopened.preferred(), options)
        schema = reopened._db.execute("PRAGMA schema_version").fetchone()
        reopened.close()
        again = History(self.folder)
        self.addCleanup(again.close)
        self.assertEqual(again._db.execute("PRAGMA schema_version").fetchone(), schema)
        self.assertEqual(again._db.execute("PRAGMA secure_delete").fetchone()[0], 1)

    def test_failed_compaction_leaves_history_readable_and_retries_later(self):
        class FullDisk(sqlite3.Connection):
            def execute(self, sql, *args):
                if sql == "VACUUM":
                    raise sqlite3.OperationalError("disk is full")
                return super().execute(sql, *args)

        key = self.history.create("Keep")
        self.history.append(key, "assistant", "answer")
        self.history._db.execute("PRAGMA user_version = 0")
        self.history.close()
        connection = sqlite3.connect(self.folder / "history.sqlite3", factory=FullDisk)
        with patch("iphonedesk.chat_history.sqlite3.connect", return_value=connection):
            failed = History(self.folder)
        self.addCleanup(failed.close)
        self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 0)
        self.assertEqual(failed.messages(key), [("assistant", "answer")])
        failed.close()
        recovered = History(self.folder)
        self.addCleanup(recovered.close)
        self.assertEqual(recovered._db.execute("PRAGMA user_version").fetchone()[0], 1)
        self.assertEqual(recovered.messages(key), [("assistant", "answer")])

    def test_reject_invalid_content_and_missing_sessions_without_partial_edits(self):
        with self.assertRaises(ValueError):
            self.history.create("   ")
        with patch("iphonedesk.chat_history.time.time_ns", return_value=1):
            key = self.history.create("New")
        before = self.history.get(key)
        for role, value in (("tool", "output"), ("user", b"image"), ("assistant", {}), ("system", "")):
            with self.subTest(role=role), self.assertRaises(ValueError):
                self.history.append(key, role, value)
        with self.assertRaises(ValueError):
            self.history.rename(key, "\x00")
        with self.assertRaises(KeyError):
            self.history.append("unknown", "user", "hello")
        with self.assertRaises(KeyError):
            self.history.messages("unknown")
        self.assertEqual(self.history.list_sessions(), [before])
        self.assertEqual(self.history.messages(key), [])

    def test_only_the_names_of_attachments_are_kept(self):
        key = self.history.create("표")
        self.history.append(key, "user", "비교해 줘", ("화면.png", "보고서.hwp"))
        self.history.append(key, "assistant", "네")
        self.assertEqual(self.history.messages(key), [("user", "비교해 줘"), ("assistant", "네")])
        self.assertEqual(self.history.files(key), [("화면.png", "보고서.hwp"), ()])
        self.assertEqual([session.id for session in self.history.list_sessions("보고서")], [key])
        self.assertEqual(self.history.list_sessions("없는 파일"), [])
        self.history.delete(key)
        self.assertEqual(self.history._db.execute("SELECT COUNT(*) FROM messages").fetchone(), (0,))

    def test_an_older_version_can_still_use_the_same_database(self):
        key = self.history.create("대화")
        self.history.append(key, "user", "질문", ("a.png",))
        # What 3.1.3 runs.
        with self.history._db as db:
            db.execute(
                "INSERT INTO messages (session_id, role, body, created) VALUES (?, ?, ?, ?)",
                (key, "assistant", "답", 1),
            )
        self.history.close()
        reopened = History(self.folder)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.files(key), [("a.png",), ()])
