"""Offline memory tests with synthetic preferences and disposable history files."""

import sqlite3
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from iphonedesk import memory
from iphonedesk.chat_history import History
from iphonedesk.memory import Profile


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.history = History(self.folder)
        self.addCleanup(self.history.close)
        self.db = self.history._db
        self.store = self.history.memory

    def test_profile_and_edits_persist_without_mining_the_transcript(self):
        chat = self.history.create("예전 대화")
        self.history.append(chat, "user", "기억해 줘: 나는 고양이를 좋아해.")
        self.assertEqual(self.store.profile(), Profile())
        self.assertTrue(self.store.profile().auto)
        self.assertEqual(self.store.notes("codex"), [])
        profile = Profile("하늘님", concise=False, auto=False)
        self.store.configure(profile)
        first = self.store.add("codex", "첫 번째 메모")
        other = self.store.add("codex", "다른 메모")
        changed = self.store.edit("codex", first.id, "  다크 모드가  편해요.  ")
        self.assertEqual(changed.id, first.id)
        self.assertEqual(changed.text, "다크 모드가 편해요.")
        self.history.close()
        reopened = History(self.folder)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.memory.profile(), profile)
        self.assertIsNone(reopened.memory.remember("codex", "I like cats."))
        self.assertEqual(reopened.memory.notes("codex"), [changed, other])
        self.assertEqual(reopened.memory.notes("claude"), [])
        self.assertEqual(len(reopened.messages(chat)), 1)

    def test_sharing_only_affects_retrieval_and_clear_never_erases_another_provider(self):
        note = self.store.add("codex", "광고 알림만 끄고 중요한 알림은 유지하고 싶어")
        other = self.store.add("claude", "가족과 사진을 공유해요")
        question = "알림 설정을 바꿔 줘"
        self.assertEqual(self.store.select("codex", question), [note])
        self.assertEqual(self.store.select("claude", question), [])
        self.store.configure(Profile(shared=True, auto=True))
        self.assertEqual(self.store.select("claude", question), [note])
        self.assertEqual(self.store.notes("claude"), [other])
        self.assertEqual(self.store.select("codex", "계산기 열어 줘"), [])
        self.assertEqual(self.store.select("plus", question), [])
        self.assertEqual(self.store.notes("other"), [])
        self.assertIsNone(self.store.remember("other", "I prefer dark mode."))
        with self.assertRaises(ValueError):
            self.store.add("other", "Example")
        with self.assertRaises(KeyError):
            self.store.edit("claude", note.id, "바꿔 줘")
        with self.assertRaises(KeyError):
            self.store.delete("claude", note.id)
        self.store.configure(Profile(enabled=False, shared=True, auto=True))
        self.assertEqual(self.store.select("codex", question), [])
        self.assertIsNone(self.store.remember("codex", "I prefer light mode."))
        self.assertEqual(self.store.notes("codex"), [note])
        self.store.clear("claude")
        self.assertEqual(self.store.notes("claude"), [])
        self.assertEqual(self.store.notes("codex"), [note])

    def test_explicit_deletion_clears_note_bytes_and_preserves_the_chat(self):
        chat = self.history.create("Keep")
        self.history.append(chat, "user", "Keep this question.")
        first = self.store.add("codex", "Unique original memo")
        second = self.store.add("codex", "Unique extra memo")
        self.store.delete("codex", first.id)
        self.assertEqual(self.store.notes("codex"), [second])
        self.store.clear("codex")
        self.assertEqual(self.store.notes("codex"), [])
        self.assertEqual(self.history.messages(chat), [("user", "Keep this question.")])
        raw = (self.folder / "history.sqlite3").read_bytes()
        self.assertNotIn(first.text.encode(), raw)
        self.assertNotIn(second.text.encode(), raw)
        # Stale list items cannot delete a newly created note.
        replacement = self.store.add("codex", "Replacement")
        with self.assertRaises(KeyError):
            self.store.delete("codex", second.id)
        self.assertEqual(self.store.notes("codex"), [replacement])

    def test_automatic_conflicts_update_one_note_and_never_replace_manual_edits(self):
        first = self.store.remember("codex", "I prefer dark mode.")
        self.assertTrue(first.automatic)
        latest = self.store.remember("codex", "I prefer light mode.")
        self.assertEqual(first.id, latest.id)
        self.assertNotEqual(first.text, latest.text)
        self.assertEqual(self.store.notes("codex"), [latest])
        manual = self.store.edit("codex", latest.id, "다크 모드")
        self.assertFalse(manual.automatic)
        self.assertIsNone(self.store.remember("codex", "I prefer light mode."))
        self.assertEqual(self.store.notes("codex"), [manual])
        self.assertIsNone(self.store.remember("codex", "설빙 앱 열어 줘"))

    def test_reading_current_notes_does_not_require_an_exclusive_writer(self):
        note = self.store.add("codex", "다크 모드")
        self.db.execute("PRAGMA query_only = ON")
        self.assertEqual(self.store.notes("codex"), [note])
        self.assertEqual(self.store.select("codex", "다크 모드 설정"), [note])

    def test_automatic_cap_is_per_provider_and_excludes_manual_notes(self):
        self.store.configure(Profile(auto=True))
        manual = self.store.add("codex", "Manual note")
        with (
            patch.object(memory, "_AUTO_LIMIT", 2),
            patch.object(memory, "extract", side_effect=lambda text: (text, text, False)),
        ):
            other = self.store.remember("claude", "Original")
            self.store.remember("codex", "Oldest")
            previous = self.store.remember("codex", "Previous")
            newest = self.store.remember("codex", "Newest")
        self.assertEqual(self.store.notes("codex"), [newest, previous, manual])
        self.assertEqual(self.store.notes("claude"), [other])

    def test_temporary_notes_expire_at_thirty_days_and_are_removed(self):
        self.store.configure(Profile(auto=True))
        durable = self.store.add("codex", "읽기 전용을 선호해요.")
        manual = self.store.add("codex", "여행 준비 중이에요.", temporary=True)
        auto = self.store.remember("codex", "나 집 구했어")
        self.assertEqual(auto.expires, auto.updated + 30 * 86400)
        self.assertEqual(manual.expires, manual.updated + 30 * 86400)
        with patch("iphonedesk.memory.time.time", return_value=manual.expires - 1):
            self.assertEqual(self.store.notes("codex"), [auto, manual, durable])
        with patch("iphonedesk.memory.time.time", return_value=auto.expires):
            self.assertEqual(self.store.notes("codex"), [durable])
            self.assertEqual(self.db.execute("SELECT count(*) FROM memories").fetchone(), (1,))

    def test_retrieval_limits_and_newest_conflict_precede_relevance(self):
        self.store.configure(Profile(auto=True, shared=True))
        old = self.store.remember("codex", "I prefer dark mode.")
        new = self.store.remember("claude", "I prefer light mode.")
        self.store.add("codex", "Other preference")
        duplicate = self.store.add("claude", "other preference")
        with patch.object(memory, "relevance", side_effect=lambda _, text: 2 if text == old.text else 1):
            self.assertEqual(self.store.select("codex", "mode"), [duplicate, new])
            for i in range(6):
                self.store.add("codex", f"메모 {i}")
            self.assertEqual(len(self.store.select("codex", "메모")), 4)
            for i in range(4):
                self.store.add("codex", str(i) + " 가" * 103)
            chosen = self.store.select("codex", "메모")
            self.assertEqual(len(chosen), 4)
            self.assertLessEqual(sum(len(n.text) for n in chosen), 600)

    def test_invalid_data_and_failed_writes_do_not_enable_or_replace_memories(self):
        profile = Profile("하늘님")
        self.store.configure(profile)
        for invalid in (replace(profile, shared=1), Profile("x" * 31), Profile("이름\n명령")):
            with self.assertRaises(ValueError):
                self.store.configure(invalid)
        self.assertEqual(self.store.profile(), profile)
        original = self.store.add("codex", "안전한 기록")
        for text in ("", "a" * 241, "비밀번호는 abcdefg", "인증번호 123456"):
            with self.assertRaises(ValueError):
                self.store.edit("codex", original.id, text)
        self.db.execute(
            "CREATE TRIGGER refuse BEFORE UPDATE ON memories BEGIN SELECT RAISE(ABORT, 'full'); END"
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.edit("codex", original.id, "변경할 내용")
        self.assertEqual(self.store.notes("codex"), [original])
        with self.db:
            self.db.execute("DROP TRIGGER refuse")
            self.db.execute("UPDATE memories SET body = '인증번호 123456'")
            self.db.execute("UPDATE memory_profile SET shared = 2")
        self.assertEqual(self.store.notes("codex"), [])
        self.assertEqual(self.store.profile(), Profile(enabled=False, auto=False))
        self.assertIsNone(self.store.remember("codex", "I prefer dark mode."))
