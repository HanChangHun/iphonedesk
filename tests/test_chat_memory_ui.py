"""Exercise personalization through the desktop chat with a temporary history."""

import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QLabel, QPushButton

from iphonedesk.memory_text import MAX_TEXT
from iphonedesk.ui.widgets import DeskDialog
from tests.fixtures import WindowTestCase
from tests.test_chat import FakeProcess, isolated


class MemoryWindowTests(WindowTestCase):
    def setUp(self):
        super().setUp()
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("iphonedesk.ui.window.STATE", folder))
        self.enterContext(patch("iphonedesk.chat.ChatProcess", FakeProcess))
        self.enterContext(patch("iphonedesk.ui.chat_settings.ChatSettings.scan"))
        self.open_window((380, 620))
        self.window.ai_btn.click()
        self.app.processEvents()
        self.chat = self.window.chat
        self.addCleanup(self.chat.shutdown)
        self.memory = self.chat.db.memory

    def open_memory(self):
        self.chat.memory_btn.click()
        self.app.processEvents()
        dialog = self.chat.memory_dialog
        self.assert_offscreen(dialog)
        return dialog

    def send(self, text):
        self.chat.editor.setPlainText(text)
        self.chat.submit()
        server = self.chat.client.process
        if server.sent[-1]["method"] == "initialize":
            server.respond({})
            server.respond({"requiresOpenaiAuth": False})
            server.respond(isolated())
        return server.sent[-1]["params"]["input"][0]["text"]

    def complete(self, answer):
        server = self.chat.client.process
        server.respond({"turn": {"id": "turn"}})
        server.notify("item/completed", item={"id": "a", "type": "agentMessage", "text": answer})
        server.notify("turn/completed", turn={"id": "turn", "status": "completed"})
        self.app.processEvents()

    def test_add_search_edit_cancel_and_delete(self):
        d = self.open_memory()
        self.assertTrue(d.empty.isVisible())
        self.assertFalse(d.clear_btn.isEnabled())
        d.add_btn.click()
        self.assertFalse(d.save.isEnabled())
        d.text.setPlainText("가" * (MAX_TEXT + 1))
        self.assertFalse(d.save.isEnabled())
        d.text.setPlainText("인증번호 123456")
        d.save.click()
        self.assertTrue(d.error.isVisible())
        self.assertEqual(self.memory.notes("codex"), [])
        d.text.setPlainText("<b>밝은 화면</b>")
        d.temporary.click()
        d.save.click()
        self.app.processEvents()
        ((note, card),) = d.rows
        self.assertTrue(note.expires)
        label = card.findChild(QLabel)
        self.assertEqual(label.textFormat(), Qt.TextFormat.PlainText)
        self.assertEqual(label.text(), note.text)
        d.search.setText("지하철")
        self.assertTrue(d.empty.isVisible())
        self.assertFalse(d.clear_btn.isEnabled())
        d.search.setText("밝은")
        self.assertTrue(card.isVisible())
        self.assertFalse(d.clear_btn.isEnabled())
        card.findChild(QPushButton, "modify").click()
        self.assertEqual(d.text.toPlainText(), note.text)
        d.text.setPlainText("저장하지 않은 변경")
        d.cancel.click()
        self.assertEqual(d.rows[0][0], note)
        d.rows[0][1].findChild(QPushButton, "modify").click()
        d.text.setPlainText("화면 테마는 다크 모드")
        d.temporary.click()
        d.save.click()
        ((saved, card),) = d.rows
        self.assertEqual(saved.id, note.id)
        self.assertEqual(saved.text, "화면 테마는 다크 모드")
        self.assertFalse(saved.expires)
        self.assertFalse(d.search.text())
        forget = card.findChild(QPushButton, "forget")
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Rejected):
            forget.click()
        self.assertEqual(self.memory.notes("codex"), [saved])
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            forget.click()
        self.assertTrue(d.empty.isVisible())
        self.assertEqual(self.memory.notes("codex"), [])

    def test_settings_persist_and_suspension_hides_memory(self):
        self.window.set_language("ko")
        self.assertIn("자동 저장", self.chat.disclosure.text())
        d = self.open_memory()
        d.settings_tab.click()
        for key in ("polite", "concise", "no_emoji", "enabled", "auto"):
            self.assertTrue(d.switches[key].isChecked())
        self.assertFalse(d.switches["shared"].isChecked())
        d.switches["auto"].click()
        self.assertNotIn("자동 저장", self.chat.disclosure.text())
        d.switches["shared"].click()
        d.switches["enabled"].click()
        self.assertFalse(d.switches["auto"].isEnabled())
        self.assertFalse(d.switches["shared"].isEnabled())
        d.name.setText("하늘님")
        self.chat.suspend()
        self.assertIsNone(self.chat.memory_dialog)
        d = self.open_memory()
        d.settings_tab.click()
        self.assertEqual(d.name.text(), "하늘님")
        self.assertFalse(d.switches["auto"].isChecked())
        self.assertFalse(d.switches["enabled"].isChecked())
        d.switches["enabled"].click()
        self.assertTrue(d.switches["shared"].isChecked())
        d.name.clear()
        d.saved_tab.click()
        self.assertEqual(self.memory.profile().name, "")

    def test_storage_errors_keep_chat_usable_and_do_not_claim_a_delete_succeeded(self):
        saved = self.memory.add("codex", "평소에 지하철을 이용해요.")
        with patch.object(self.memory, "profile", side_effect=sqlite3.OperationalError):
            self.chat.memory_btn.click()
        self.assertIsNone(self.chat.memory_dialog)
        self.assertTrue(self.chat.pages.isEnabled())
        d = self.open_memory()
        with (
            patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted),
            patch.object(self.memory, "clear", side_effect=sqlite3.OperationalError),
        ):
            d.clear_btn.click()
        self.assertTrue(d.error.isVisible())
        self.assertEqual(d.error.text(), d.ui("메모리를 삭제하지 못했습니다."))
        self.assertEqual(self.memory.notes("codex"), [saved])
        self.assertEqual(d.rows[0][0], saved)
        d.reject()
        self.send("안녕하세요")
        self.complete("안녕하세요.")

    def test_clear_resets_live_context_without_deleting_transcripts_or_other_provider(self):
        self.memory.add("codex", "광고 알림만 차단해요")
        self.memory.add("codex", "저는 여행을 좋아해요")
        other = self.memory.add("claude", "모든 알림을 받아요")
        d = self.open_memory()
        d.settings_tab.click()
        d.name.setText("하늘님")
        d.reject()
        prompt = self.send("알림 설정 알려 줘")
        self.assertIn("하늘님", prompt)
        self.assertIn("존댓말", prompt)
        self.assertIn("광고 알림만 차단해요", prompt)
        self.assertNotIn("여행", prompt)
        self.assertNotIn(other.text, prompt)
        self.assertFalse(self.chat.memory_btn.isEnabled())
        self.complete("알겠습니다.")
        history = self.chat.db.messages(self.chat.key)
        self.assertEqual(history[0], ("user", "알림 설정 알려 줘"))
        self.assertIsNotNone(self.chat.client.thread)
        d = self.open_memory()
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            d.clear_btn.click()
        self.assertIsNone(self.chat.client.thread)
        self.assertEqual(self.memory.notes("codex"), [])
        self.assertEqual(self.chat.db.messages(self.chat.key), history)
        d.show_notes(provider="claude")
        self.assertEqual([n for n, _ in d.rows], [other])
        d.reject()
        prompt = self.send("알림 설정 다시 알려 줘")
        self.assertNotIn("광고 알림만 차단해요", prompt)
        self.assertNotIn(other.text, prompt)
        self.complete("네.")

    def test_auto_storage_only_after_acceptance_and_never_from_replies_or_restored_history(self):
        d = self.open_memory()
        d.settings_tab.click()
        d.switches["auto"].click()
        d.reject()
        self.send("평소에 지하철을 이용해")
        self.complete("알겠습니다.")
        d = self.open_memory()
        self.assertFalse(d.rows)
        d.settings_tab.click()
        d.switches["auto"].click()
        d.reject()
        self.send("나는 다크 모드를 선호해.")
        self.assertFalse(self.memory.notes("codex"))
        self.complete("나는 고양이를 좋아해.")
        (note,) = self.memory.notes("codex")
        self.assertTrue(note.automatic)
        self.assertEqual(note.text, "나는 다크 모드를 선호해.")
        self.chat.new_chat()
        self.assertIn(note.text, self.send("테마는 어디서 바꿔?"))
        self.complete("설정에서 바꾸세요.")
        self.assertEqual(self.memory.notes("codex"), [note])

    def test_long_lists_and_options_scroll_in_a_small_window_in_both_languages(self):
        for i in range(8):
            self.memory.add("codex", str(i) + "가" * (MAX_TEXT - 1))
        for language in ("ko", "en"):
            self.window.set_language(language)
            d = self.open_memory()
            d.setFixedSize(380, 415)
            self.app.processEvents()
            self.assertGreater(d.list_area.verticalScrollBar().maximum(), 0)
            self.assertEqual(d.list_area.horizontalScrollBar().maximum(), 0)
            d.settings_tab.click()
            self.app.processEvents()
            self.assertGreater(d.options.verticalScrollBar().maximum(), 0)
            self.assertEqual(d.options.horizontalScrollBar().maximum(), 0)
            d.reject()
