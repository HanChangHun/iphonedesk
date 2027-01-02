"""Exercise the docked and floating chat without real accounts or an iPhone."""

import sqlite3
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QRect, QSettings, Qt, QUrl
from PySide6.QtGui import QContextMenuEvent, QDragEnterEvent, QDropEvent, QImage, QMouseEvent, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QLabel, QLineEdit, QMenu, QPlainTextEdit, QPushButton

from iphonedesk.attachments import CUT, File, Unusable
from iphonedesk.chat_options import Model, Options
from iphonedesk.claude import ClaudeChat
from iphonedesk.commands.control import Commands, View
from iphonedesk.ui.chat import WIDTH, Bubble, ChatPanel, Composer, MessageFooter
from iphonedesk.ui.chat_files import Attached, Preparer, Sent
from iphonedesk.ui.chat_review import InputReview
from iphonedesk.ui.widgets import DeskDialog
from tests.fixtures import WindowTestCase, app_screen
from tests.test_chat import FakeProcess, isolated
from tests.test_commands import frame


class ChatWindowTests(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("iphonedesk.ui.window.STATE", self.base))
        self.enterContext(patch("iphonedesk.chat.ChatProcess", FakeProcess))
        self.enterContext(
            patch(
                "iphonedesk.claude.ChatProcess",
                side_effect=lambda parent, command_factory: FakeProcess(parent),
            )
        )
        # Offline UI tests feed the detected providers explicitly.
        self.scan = self.enterContext(patch("iphonedesk.ui.chat_settings.ChatSettings.scan"))
        self.open_window((380, 620))
        self.w = self.window
        self.addCleanup(self.shutdown)

    def shutdown(self):
        if self.w.chat:
            self.w.chat.shutdown()

    def open_chat(self):
        self.w.ai_btn.click()
        self.app.processEvents()
        return self.w.chat

    def live(self, target="a" * 64):
        e = self.engine
        e.target = target
        e.enabled = e.running = True
        e.control = Commands(e, NS(view_only=False, closed=False, cover=app_screen()), e.generation)
        self.w.status("live", "USB")

    def start(self, text):
        p = self.w.chat
        p.editor.setPlainText(text)
        p.send_btn.click()
        server = p.client.process
        if server.sent[-1]["method"] == "initialize":
            server.respond({})
            server.respond({"requiresOpenaiAuth": False})
            server.respond(isolated())
        server.respond({"turn": {"id": "turn"}})
        return server

    def complete(self, text, answer):
        server = self.start(text)
        server.notify("item/agentMessage/delta", itemId="text", delta="partial")
        server.notify("item/completed", item={"id": "text", "type": "agentMessage", "text": answer})
        server.notify("turn/completed", turn={"id": "turn", "status": "completed"})
        self.app.processEvents()

    def test_progress_never_pushes_the_composer_up(self):
        p = self.open_chat()

        def composer_top():
            self.app.processEvents()
            return p.box.mapTo(p, QPoint(0, 0)).y()

        top = composer_top()
        p.editor.setPlainText("Check the screen")
        p.send_btn.click()
        self.assertEqual(p.status, "starting")
        self.assertEqual(composer_top(), top)
        server = p.client.process
        server.respond({})
        server.respond({"requiresOpenaiAuth": False})
        server.respond(isolated())
        server.respond({"turn": {"id": "turn"}})
        self.assertEqual(p.status, "thinking")
        self.assertTrue(p.notice.isHidden())
        self.assertTrue(p.pause_btn.isVisible())
        self.assertTrue(p.stop_btn.isVisible())
        self.assertEqual(composer_top(), top)
        p.client.progress.emit("iphone_screen")
        self.assertEqual(p.activity.text.text(), p.ui("화면 확인 중…"))
        self.assertEqual(p.caption.text(), "Check the screen")
        self.assertTrue(p.notice.isHidden())
        self.assertEqual(composer_top(), top)
        p.client.progress.emit("thinking")
        self.assertEqual(p.activity.text.text(), p.ui("화면 확인 중…"))
        p.activity.changed -= 1
        p.activity.refresh()
        self.assertEqual(p.activity.text.text(), p.ui("생각 중…"))
        with patch.object(p.client.access, "repeat", NS(sent=7, count=20, reading=False)):
            p.client.progress.emit("iphone_repeat_tap")
            self.assertEqual(p.activity.text.text(), "반복 탭 중… 7/20")
            p.client.access.repeat.sent += 1
            p.activity.refresh()
            self.assertEqual(p.activity.text.text(), "반복 탭 중… 8/20")
            p.client.access.repeat.reading = True
            p.activity.refresh()
            self.assertEqual(p.activity.text.text(), "보조 모델 판독 중… 8/20")
            self.assertEqual(composer_top(), top)
        server.notify("item/agentMessage/delta", itemId="text", delta="A reply")
        self.assertEqual(p.activity.text.text(), p.ui("답변 작성 중…"))
        self.assertGreater(p.activity.y(), p.reply.y())
        self.assertEqual(p.caption.text(), "Check the screen")
        self.assertEqual(composer_top(), top)
        server.notify("turn/completed", turn={"id": "turn", "status": "completed"})
        self.assertEqual(composer_top(), top)
        self.assertTrue(p.disclosure.isVisible())
        self.assertTrue(p.notice.isHidden())
        p.set_status("failed")
        self.assertTrue(p.notice.isVisible())
        self.assertTrue(p.notice.text())

    def test_open_close_and_detach_keep_view_size_and_draft(self):
        self.assertIsNone(self.w.chat)
        self.assertFalse((self.base / "chat").exists())
        self.live()
        self.app.processEvents()
        video = self.w.view.size()
        old = self.w.geometry()
        p = self.open_chat()
        self.assertFalse(p.isWindow())
        self.assertEqual(self.w.width(), old.width() + WIDTH)
        self.assertEqual(self.w.view.size(), video)
        self.assertFalse(p.client.busy)
        self.assertIsNone(p.client.process)
        self.assertEqual(p.db.list_sessions(), [])
        p.read_example.click()
        draft = p.editor.toPlainText()
        self.assertTrue(draft)
        p.float_btn.click()
        self.app.processEvents()
        self.assert_offscreen(p)
        self.assertEqual(self.w.geometry(), old)
        self.assertEqual(p.editor.toPlainText(), draft)
        p.float_btn.click()
        self.app.processEvents()
        self.assertFalse(p.isWindow())
        self.assertFalse(p.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen))
        self.assertEqual(self.w.view.size(), video)
        p.close_btn.click()
        self.app.processEvents()
        self.assertEqual(self.w.geometry(), old)
        self.assertFalse(self.w.ai_btn.isChecked())
        self.assertEqual(self.open_chat().editor.toPlainText(), draft)

    def test_hidden_chat_skips_activation_and_focus_even_on_first_open(self):
        self.live()
        with (
            patch.object(ChatPanel, "raise_") as raise_panel,
            patch.object(ChatPanel, "activateWindow") as activate,
            patch.object(Composer, "setFocus") as focus,
            patch.object(self.w.view, "setFocus") as restore,
        ):
            p = self.open_chat()
            p.read_example.click()
            p.toggle_float()
            with patch.object(p.search, "setFocus") as search:
                p.toggle_list()
                p.toggle_list()
                search.assert_not_called()
            p.dismiss()
            raise_panel.assert_not_called()
            activate.assert_not_called()
            focus.assert_not_called()
            restore.assert_not_called()

    def test_visible_parent_still_shows_and_activates_detached_chat(self):
        p = self.open_chat()
        # Simulate the app's display policy without mapping a real window.
        with (
            patch.object(self.w, "testAttribute", return_value=False),
            patch.object(p, "show") as show,
            patch.object(p, "raise_") as raise_panel,
            patch.object(p, "activateWindow") as activate,
            patch.object(p.editor, "setFocus") as focus,
        ):
            p.toggle_float()
            self.assertFalse(p.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen))
            show.assert_called_once_with()
            raise_panel.assert_called_once_with()
            activate.assert_called_once_with()
            focus.assert_called_once_with()

    def test_dialog_inherits_display_policy_from_docked_and_detached_chat(self):
        p = self.open_chat()
        for floating in (False, True):
            if floating:
                p.toggle_float()
            dialog = DeskDialog(p, "Chat", [])
            self.addCleanup(dialog.deleteLater)
            self.assertTrue(dialog.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen))

    def test_small_height_and_english_controls(self):
        self.w.resize(322, 442)
        self.live()
        p = self.open_chat()
        self.w.set_language("en")
        self.app.processEvents()
        self.assertEqual(self.w.ai_btn.toolTip(), "AI chat")
        self.assertIn("access off", p.access_btn.text())
        self.assertEqual(p.rename.text(), "Rename")
        self.assertEqual(self.w.height(), 442)
        self.assertTrue(p.rect().contains(p.box.mapTo(p, p.box.rect().bottomRight())))
        self.assertGreater(self.w.ai_btn.y(), self.w.stop_btn.geometry().bottom())
        self.assertGreater(self.w.hide_sidebar_btn.y(), self.w.ai_btn.geometry().bottom())

    def test_chat_can_shrink_from_tall_to_phone_minimum(self):
        self.live()
        height = self.w.minimumHeight()
        p = self.open_chat()
        for language in ("ko", "en"):
            self.w.set_language(language)
            for status in ("", "no_cli"):
                self.w.resize(self.w.width(), 620)
                p.set_status(status)
                self.app.processEvents()
                self.assertLessEqual(self.w.minimumSizeHint().height(), height)
                self.assertLessEqual(self.w.layout().minimumHeightForWidth(self.w.width()), height)
                self.w.resize(self.w.width(), height)
                self.app.processEvents()
                self.assertEqual(self.w.height(), height)
                self.assertGreaterEqual(p.box.height(), p.box.minimumSizeHint().height())
                self.assertGreaterEqual(
                    p.disclosure.height(), p.disclosure.heightForWidth(p.disclosure.width())
                )
                self.assertTrue(p.read_example.isVisible())
                self.assertTrue(p.welcome.rect().contains(p.read_example.geometry()))
        self.complete("질문", "답변\n" * 30)
        p.set_status("options")
        self.app.processEvents()
        self.assertLessEqual(self.w.minimumSizeHint().height(), height)
        self.assertGreater(p.scroll.viewport().height(), 0)
        self.assertGreaterEqual(p.box.height(), p.box.minimumSizeHint().height())

    def test_dock_shares_space_and_undoes_only_the_available_expansion(self):
        self.live()
        area = self.w.screen().availableGeometry()
        for space in (40, 0):
            self.w.setGeometry(area.left() + space, area.top(), area.width() - space, 550)
            before = self.w.geometry()
            p = self.open_chat()
            self.assertFalse(p.isWindow())
            self.assertEqual(self.w.width(), area.width())
            self.assertTrue(area.contains(self.w.geometry()))
            self.assertEqual(p.geometry().right(), self.w.rect().right())
            self.assertGreater(self.w.view.width(), 0)
            p.editor.setPlainText("draft")
            p.float_btn.click()
            self.app.processEvents()
            self.assert_offscreen(p)
            self.assertEqual(self.w.geometry(), before)
            p.float_btn.click()
            self.app.processEvents()
            self.assertFalse(p.isWindow())
            self.assertEqual(p.editor.toPlainText(), "draft")
            self.assertTrue(area.contains(self.w.geometry()))
            p.dismiss()
            self.assertEqual(self.w.geometry(), before)

    def test_dock_fits_a_compact_work_area(self):
        self.live()
        area = QRect(80, 20, 576, 560)
        self.w.setGeometry(140, 40, 450, 442)
        before = self.w.geometry()
        with patch.object(self.w, "screen") as screen:
            screen.return_value.availableGeometry.return_value = area
            p = self.open_chat()
            self.assertFalse(p.isWindow())
            self.assertTrue(area.contains(self.w.geometry()))
            self.assertEqual(self.w.height(), before.height())
            self.assertEqual(self.w.sidebar.geometry().right() + 1, p.x())
            self.assertEqual(p.geometry().right(), self.w.rect().right())
            self.assertTrue(p.rect().contains(p.close_btn.mapTo(p, p.close_btn.rect().bottomRight())))
            self.assertGreaterEqual(p.read_example.width(), p.read_example.sizeHint().width())
            self.complete("질문", "긴 답변" * 100)
            self.app.processEvents()
            self.assertEqual(p.scroll.horizontalScrollBar().maximum(), 0)
            self.assertEqual(p.scroll.findChildren(Bubble)[-1].verticalScrollBar().maximum(), 0)
            p.dismiss()
            self.assertEqual(self.w.geometry(), before)

    def test_resizing_docked_window_reflows_messages_and_keeps_new_phone_size(self):
        self.live()
        area = self.w.screen().availableGeometry()
        self.w.setGeometry(area.left(), area.top(), area.width() - 40, 550)
        p = self.open_chat()
        self.complete("질문", "긴 답변" * 100)
        answer = p.scroll.findChildren(Bubble)[-1]
        for width in (640, 576, 744):
            self.w.resize(width, 442)
            self.app.processEvents()
            self.assertEqual(self.w.width(), width)
            self.assertEqual(p.docked_width, width - self.w.sidebar.geometry().right() - 1)
            self.assertLessEqual(answer.width(), p.scroll.viewport().width())
            self.assertEqual(answer.verticalScrollBar().maximum(), 0)
        video = self.w.view.size()
        p.dismiss()
        self.app.processEvents()
        self.assertEqual(self.w.view.size(), video)

    def test_tray_dismisses_explicitly_detached_chat(self):
        p = self.open_chat()
        p.float_btn.click()
        self.assert_offscreen(p)
        self.start("상태 확인")
        self.w.stop_for_background()
        self.assertFalse(p.isVisible())
        self.assertFalse(p.client.busy)
        self.assertFalse(self.w.ai_btn.isChecked())
        p.submit()
        self.assertIsNone(p.client.process)

    def test_docked_chat_never_overwrites_pending_phone_placement(self):
        w = self.w
        rect = QRect(20, 10, 274, 596)
        w.setGeometry(rect)
        self.open_chat()
        self.assertGreater(w.width(), rect.width())
        self.send_to_tray()
        self.settings.setValue.assert_any_call("normalGeometry", rect)
        self.assertFalse(w.placement_timer.isActive())

    def test_close_while_maximized_preserves_original_width(self):
        width = self.w.width()
        p = self.open_chat()
        self.w.showMaximized()
        self.app.processEvents()
        p.dismiss()
        self.w.showNormal()
        for _ in range(3):
            self.app.processEvents()
        self.assertEqual(self.w.width(), width)

    def test_redock_while_maximized_keeps_both_panes_on_restore(self):
        minimum = self.w.minimumWidth()
        p = self.open_chat()
        docked = self.w.minimumWidth()
        self.w.showMaximized()
        self.app.processEvents()
        p.toggle_float()
        p.toggle_float()
        self.w.showNormal()
        self.app.processEvents()
        self.assertEqual(self.w.minimumWidth(), docked)
        self.w.resize(minimum, 442)
        self.app.processEvents()
        self.assertEqual(p.geometry().right(), self.w.rect().right())
        p.dismiss()
        self.assertEqual(self.w.minimumWidth(), minimum)

    def test_rename_pin_search_archive_restore_and_last_selected(self):
        p = self.open_chat()
        self.complete("첫 질문", "서울의 날씨")
        key = p.key
        p.editor.setPlainText("unfinished")
        p.new_btn.click()
        self.complete("둘째 질문", "둘째 답변")
        p.history_btn.click()
        p.search.setText("날씨")
        self.assertEqual(p.sessions.count(), 1)
        self.assertEqual(p.current().id, key)
        p.pin.trigger()
        self.assertTrue(p.db.get(key).pinned)
        with patch.object(DeskDialog, "exec", self.rename_dialog("서울")):
            p.rename.trigger()
        self.assertEqual(p.db.get(key).title, "서울")
        p.choose.trigger()
        self.assertEqual(p.editor.toPlainText(), "unfinished")
        p.history_btn.click()
        p.archive.trigger()
        self.assertTrue(p.db.get(key).archived)
        self.assertIsNone(p.key)
        p.archived.click()
        p.archive.trigger()
        self.assertFalse(p.db.get(key).archived)
        p.recent.click()
        p.choose.trigger()
        p.shutdown()
        self.open_chat()
        self.assertEqual(p.key, key)
        self.assertEqual(p.records, [("user", "첫 질문"), ("assistant", "서울의 날씨")])
        self.assertEqual(p.client.access.mode, "off")

    def test_restart_restores_only_selected_chat_and_looks_up_an_older_answer_once(self):
        p = self.open_chat()
        other = p.db.create("다른 대화")
        p.db.append(other, "user", "등대 위치는 비공개")
        key = p.db.create("여행")
        p.db.append(key, "user", "바다 여행을 계획해 줘", ("여행.png",))
        p.db.append(key, "assistant", "일정을 정해요.")
        p.db.append(key, "user", "기차로 확정")
        p.db.append(key, "assistant", "첫차로 갈게요.")
        p.db.append(key, "user", "등대 위치는?")
        p.db.append(key, "assistant", "항구 동쪽이에요.")
        for i in range(20):
            p.db.append(key, "user", f"경유지 {i}")
            p.db.append(key, "assistant", f"장소 {i}")
        p.db.select(key)
        p.shutdown()
        self.open_chat()
        self.assertEqual(p.key, key)
        self.assertIsNone(p.client.process)
        self.assertEqual(p.client.access.mode, "off")
        server = self.start("계속해 줘")
        parts = server.sent[-1]["params"]["input"]
        self.assertEqual(len(parts), 1)
        text = parts[0]["text"]
        for included in ("바다 여행", "no longer available: 여행.png", "기차로 확정", "장소 19"):
            self.assertIn(included, text)
        self.assertNotIn("등대", text)
        self.finish(server, "이어서 하겠습니다.")
        self.finish(self.start("등대는 어디 있었지?"), "동쪽입니다.")
        text = server.sent[-1]["params"]["input"][0]["text"]
        self.assertIn("항구 동쪽이에요.", text)
        for excluded in ("비공개", "바다 여행", "장소 19"):
            self.assertNotIn(excluded, text)
        self.finish(self.start("등대 위치 다시 알려줘"), "네")
        self.assertNotIn("항구 동쪽이에요.", server.sent[-1]["params"]["input"][0]["text"])
        self.assertEqual(len(p.db.messages(key)), 52)
        p.new_chat()
        text = self.start("등대 위치").sent[-1]["params"]["input"][0]["text"]
        self.assertNotIn("동쪽", text)

    def test_handover_keeps_older_excerpts_out_of_the_new_provider_after_restart(self):
        p = self.open_chat()
        key = p.db.create("남겨 둘 대화")
        p.db.append(key, "user", "이전 제공자에서만 볼 결정")
        p.db.append(key, "assistant", "비공개")
        for i in range(20):
            p.db.append(key, "user", f"질문 {i}")
            p.db.append(key, "assistant", f"답변 {i}")
        p.select(key)
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            p.choose_provider("claude")
        p.shutdown()
        self.open_chat()
        self.assertEqual(p.client.provider, "claude")
        self.assertEqual(len(p.records), 42)
        self.assertEqual(p._history(), p.records[2:])
        self.assertEqual(p.db.messages(key), p.records)

    @staticmethod
    def rename_dialog(title):
        def rename(dialog):
            dialog.findChild(QLineEdit).setText(title)
            return QDialog.DialogCode.Accepted

        return rename

    def test_list_click_opens_but_double_click_renames_without_switching(self):
        p = self.open_chat()
        other = p.db.create("이전 대화")
        self.complete("현재 대화", "답변")
        active = p.key
        p.history_btn.click()
        self.app.processEvents()
        view = p.sessions
        pos = view.visualItemRect(view.item(1)).center()
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=pos)
        self.assertTrue(view.open_timer.isActive())
        with patch.object(DeskDialog, "exec", self.rename_dialog("바뀐 제목")):
            QTest.mouseDClick(view.viewport(), Qt.MouseButton.LeftButton, pos=pos)
            QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=pos)
        self.assertFalse(view.open_timer.isActive())
        self.assertEqual(p.db.get(other).title, "바뀐 제목")
        self.assertEqual(p.key, active)
        self.assertIs(p.pages.currentWidget(), p.library)
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=pos)
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Rejected):
            QTest.mouseDClick(view.viewport(), Qt.MouseButton.LeftButton, pos=pos)
            QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=pos)
        self.assertFalse(view.open_timer.isActive())
        self.assertEqual(p.key, active)
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=pos)
        view.open_timer.setInterval(0)
        self.app.processEvents()
        self.assertEqual(p.key, other)
        self.assertIs(p.pages.currentWidget(), p.conversation)

    def move_over_list(self, view, pos):
        event = QMouseEvent(
            QEvent.Type.MouseMove,
            pos,
            view.viewport().mapToGlobal(pos),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        self.app.sendEvent(view.viewport(), event)

    def test_hover_actions_apply_to_the_hovered_row_and_disappear_on_leave(self):
        p = self.open_chat()
        other = p.db.create("두 번째 줄")
        self.complete("활성 대화", "답변")
        active = p.key
        p.history_btn.click()
        self.app.processEvents()
        view = p.sessions

        self.move_over_list(view, view.visualItemRect(view.item(1)).center())
        self.assertEqual(p.current().id, active)
        self.assertTrue(view.tools.isVisible())
        self.assertEqual(view.pin.toolTip(), "고정")
        self.assertTrue(view.visualItemRect(view.item(1)).contains(view.tools.geometry()))
        QTest.mouseClick(view.pin, Qt.MouseButton.LeftButton)
        self.assertTrue(p.db.get(other).pinned)
        self.assertFalse(p.db.get(active).pinned)
        self.move_over_list(view, view.visualItemRect(view.item(0)).center())
        self.assertEqual(view.pin.accessibleName(), "고정 해제")
        self.assertEqual(view.archive.accessibleName(), "보관")
        QTest.mouseClick(view.archive, Qt.MouseButton.LeftButton)
        self.assertTrue(p.db.get(other).archived)
        self.assertEqual(p.key, active)
        p.archived.click()
        self.w.set_language("en")
        self.move_over_list(view, view.visualItemRect(view.item(0)).center() + QPoint(5, 0))
        self.assertEqual(view.archive.toolTip(), "Restore")
        self.move_over_list(view, view.viewport().rect().bottomLeft() - QPoint(0, 10))
        self.assertFalse(view.tools.isVisible())

    def test_pinned_rows_follow_scroll_keyboard_navigation_and_first_click(self):
        p = self.open_chat()
        for n in range(28):
            key = p.db.create(f"{n} · " + "긴 제목 " * 10)
            p.db.pin(key, n % 5 != 0)
        p.history_btn.click()
        self.app.processEvents()
        view = p.sessions
        pos = QPoint(86, view.visualItemRect(view.item(2)).center().y())
        self.move_over_list(view, pos)
        self.assertIs(view.hot, view.item(2))
        view.verticalScrollBar().setValue(7)
        self.app.processEvents()
        self.assertIsNot(view.hot, view.item(2))
        self.assertIs(view.hot, view.itemAt(pos))
        self.assertTrue(view.tools.isVisible())
        self.assertTrue(view.visualItemRect(view.hot).contains(view.tools.geometry()))
        for key in (Qt.Key.Key_End, Qt.Key.Key_PageUp, Qt.Key.Key_Up, Qt.Key.Key_Home):
            QTest.keyClick(view, key)
            self.app.processEvents()
            self.assertIs(view.hot, view.currentItem())
            self.assertTrue(view.tools.isVisible())
            self.assertTrue(view.visualItemRect(view.hot).contains(view.tools.geometry()))
        target = p.current()
        self.assertTrue(target.pinned)
        pos = QPoint(80, view.visualItemRect(view.currentItem()).center().y())
        self.move_over_list(view, pos)
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=pos)
        self.assertTrue(view.open_timer.isActive())
        self.assertIs(
            view.viewport().childAt(view.pin.mapTo(view.viewport(), view.pin.rect().center())), view.pin
        )
        QTest.mousePress(view.pin, Qt.MouseButton.LeftButton)
        self.assertFalse(view.open_timer.isActive())
        QTest.mouseRelease(view.pin, Qt.MouseButton.LeftButton)
        self.assertFalse(p.db.get(target.id).pinned)
        self.assertIs(p.pages.currentWidget(), p.library)
        self.assertIsNone(p.key)

    def test_context_menu_targets_the_clicked_chat_and_keyboard_uses_selection(self):
        p = self.open_chat()
        other = p.db.create("다른 대화")
        self.complete("현재 대화", "답변")
        p.history_btn.click()
        self.app.processEvents()
        view = p.sessions
        pos = view.visualItemRect(view.item(1)).center()
        point = view.viewport().mapToGlobal(pos)
        with patch.object(p.session_menu, "popup") as popup:
            event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, pos, point)
            self.app.sendEvent(view.viewport(), event)
            popup.assert_called_once_with(point)
            self.assertEqual(p.current().id, other)
            self.assertEqual(
                [a.text() for a in p.session_menu.actions() if not a.isSeparator()],
                ["열기", "이름 변경", "고정", "보관", "삭제"],
            )
            p.pin.trigger()
            self.assertTrue(p.db.get(other).pinned)
            QTest.keyClick(view, Qt.Key.Key_F10, Qt.KeyboardModifier.ShiftModifier)
            self.assertEqual(popup.call_count, 2)
            self.assertEqual(p.pin.text(), "고정 해제")
        with patch.object(DeskDialog, "exec", self.rename_dialog("키보드")):
            QTest.keyClick(view, Qt.Key.Key_F2)
        self.assertEqual(p.db.get(other).title, "키보드")
        QTest.keyClick(view, Qt.Key.Key_Return)
        self.assertEqual(p.key, other)

    def test_delete_active_requires_confirmation_and_clears_access_draft_and_last_chat(self):
        self.live()
        p = self.open_chat()
        self.complete("비공개 대화", "답변")
        key = p.key
        p.editor.setPlainText("임시 입력")
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            p.authorize("control")
        self.assertEqual(p.client.access.mode, "control")
        p.history_btn.click()
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Rejected):
            QTest.keyClick(p.sessions, Qt.Key.Key_Delete)
        self.assertEqual(p.db.last(), key)
        self.assertEqual(p.client.access.mode, "control")
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            p.delete.trigger()
        self.assertIsNone(p.key)
        self.assertIsNone(p.db.last())
        self.assertEqual(p.client.access.mode, "off")
        self.assertEqual(p.records, [])
        self.assertNotIn(key, p.drafts)
        self.assertEqual(p.editor.toPlainText(), "")
        self.assertIs(p.pages.currentWidget(), p.library)
        self.assertEqual(p.sessions.count(), 0)
        self.assertFalse(p.delete.isEnabled())
        p.shutdown()
        self.open_chat()
        self.assertIsNone(p.key)
        self.assertEqual(p.records, [])

    def test_delete_archived_chat_preserves_active_draft_and_history(self):
        p = self.open_chat()
        self.complete("기존 대화", "답변")
        key = p.key
        p.editor.setPlainText("임시 입력")
        p.new_btn.click()
        self.complete("다른 대화", "그대로")
        active = p.key
        p.editor.setPlainText("남길 입력")
        p.db.archive(key, True)
        p.history_btn.click()
        p.archived.click()
        self.assertFalse(p.choose.isVisible())
        self.assertEqual(p.archive.text(), "복원")
        self.assertIn(key, p.drafts)
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            QTest.keyClick(p.sessions, Qt.Key.Key_Delete)
        self.assertEqual(p.db.list_sessions(archived=True), [])
        self.assertNotIn(key, p.drafts)
        self.assertEqual(p.key, active)
        self.assertEqual(p.records, [("user", "다른 대화"), ("assistant", "그대로")])
        self.assertEqual(p.editor.toPlainText(), "남길 입력")

    def test_cancel_before_ack_is_not_in_the_next_turn_or_storage(self):
        p = self.open_chat()
        p.editor.setPlainText("unsent")
        p.submit()
        p.stop_btn.click()
        self.assertFalse(p.editor.isReadOnly())
        self.assertEqual(p.editor.toPlainText(), "unsent")
        self.assertEqual(p.db.list_sessions(), [])
        server = self.start("current")
        self.assertNotIn("unsent", repr(server.sent))
        self.assertEqual(p.db.messages(p.key), [("user", "current")])
        self.assertFalse(p.history_btn.isEnabled())
        p.pause_btn.click()
        self.assertTrue(p.resume_btn.isVisible())
        self.assertTrue(p.history_btn.isEnabled())
        p.resume_btn.click()
        self.assertTrue(p.client.busy)
        p.stop_btn.click()
        self.assertFalse(p.resume_btn.isVisible())

    def remember(self):
        """Keep settings in memory, as the real settings file would."""
        values = {}
        self.settings.value.side_effect = lambda key, *args, **kwargs: values.get(key)
        self.settings.setValue.side_effect = values.__setitem__
        return values

    def enter(self, text, modifier=Qt.KeyboardModifier.NoModifier):
        p = self.w.chat
        p.editor.setPlainText(text)
        QTest.keyClick(p.editor, Qt.Key.Key_Return, modifier)

    def read(self, server, text):
        content = [{"type": "text", "text": text}]
        item = {"type": "userMessage", "clientId": server.sent[-1]["params"]["clientUserMessageId"]}
        server.notify("item/completed", item={**item, "content": content})

    def finish(self, server, text=""):
        if text:
            server.notify("item/completed", item={"id": text, "type": "agentMessage", "text": text})
        server.notify("turn/completed", turn={"id": "turn", "status": "completed"})
        self.app.processEvents()

    def test_the_ai_names_a_chat_but_never_replaces_a_name_the_user_typed(self):
        p = self.open_chat()
        long = "이거 해츨링이라는 카카오톡 게임 하는 법을 위에를 보면서 알려 주고 전략도 세워 줘"
        server = self.start(long)
        self.assertTrue(long.startswith(p.title))
        self.assertIn("<chat-title>", server.sent[-1]["params"]["input"][0]["text"])
        server.notify(
            "item/agentMessage/delta", itemId="a", delta="<chat-title>해츨링 공략</chat-title>확인 중"
        )
        self.assertEqual((p.title, p.db.get(p.key).title), ("해츨링 공략", "해츨링 공략"))
        self.assertEqual(p.caption.text(), "해츨링 공략")
        self.finish(server)
        self.assertEqual(p.records[-1], ("assistant", "확인 중"))
        server = self.start("다음")
        self.assertNotIn("<chat-title>", server.sent[-1]["params"]["input"][0]["text"])
        self.finish(server, "답")
        # Reopen a chat from an older version. Its first message is still its name.
        key = p.key
        p.db._db.execute("UPDATE sessions SET title = ?, named = 0", (long[:52].strip(),))
        p.new_chat()
        p.select(key)
        server = self.start("또")
        self.assertIn("<chat-title>", server.sent[-1]["params"]["input"][0]["text"])
        self.finish(server, "답")
        # Even the first message counts as a name when the user typed it.
        p.toggle_list()
        with patch.object(DeskDialog, "exec", self.rename_dialog(long[:52])):
            p.rename_selected()
        p.show_chat()
        server = self.start("이름을 바꾼 뒤")
        self.assertNotIn("<chat-title>", server.sent[-1]["params"]["input"][0]["text"])
        self.finish(server, "답")
        # A name equal to a short first message is final too.
        p.new_chat()
        server = self.start("배터리 사용량")
        answer = "<chat-title>배터리 사용량</chat-title>답"
        server.notify("item/agentMessage/delta", itemId="c", delta=answer)
        self.finish(server)
        server = self.start("날씨도")
        self.assertNotIn("<chat-title>", server.sent[-1]["params"]["input"][0]["text"])

    def test_each_finished_message_has_a_copy_button_and_its_time(self):
        p = self.open_chat()
        server = self.start("첫 질문")
        answer = "### 순서\n탐험\u00a0보내기 → <b>동굴</b>"
        server.notify("item/agentMessage/delta", itemId=answer, delta="### 순")
        self.assertTrue(p.reply.footer.isHidden())
        self.finish(server, answer)
        user, reply = p.scroll.findChildren(MessageFooter)
        self.assertTrue(user.isVisible() and reply.isVisible())
        clipboard = Mock()
        with patch("iphonedesk.ui.chat.QGuiApplication.clipboard", return_value=clipboard):
            reply.copy.click()
        clipboard.setText.assert_called_once_with(answer)
        self.assertEqual(reply.copy.toolTip(), "복사했습니다.")
        reply.reset.timeout.emit()
        self.assertEqual(reply.copy.toolTip(), "메시지 복사")
        reply.finish(datetime(2026, 1, 2, 22, 29).timestamp())
        self.assertEqual(reply.time.text(), "1월 2일 오후 10:29")
        self.w.set_language("en")
        self.assertEqual(reply.time.text(), "Jan 2, 10:29 PM")
        reply.finish(datetime.now().replace(hour=9, minute=5).timestamp())
        self.assertEqual(reply.time.text(), "9:05 AM")
        # After midnight, the next message gives older ones their date.
        yesterday = datetime.now() - timedelta(days=1)
        reply.when = yesterday.timestamp()
        reply.time.setText("9:05 AM")
        self.start("다음 날")
        self.assertIn(f"{yesterday.day}, ", reply.time.text())
        p.stop()
        # A message saved before times were kept can still be copied.
        key = p.key
        p.db._db.execute("UPDATE messages SET created = 0")
        p.new_chat()
        p.select(key)
        footer = p.scroll.findChildren(MessageFooter)[0]
        self.assertTrue(footer.copy.isVisibleTo(footer))
        self.assertFalse(footer.time.isVisibleTo(footer))

    def test_activity_is_visible_only_while_the_ai_works(self):
        p = self.open_chat()
        self.assertTrue(p.activity.isHidden())
        server = self.start("작업")
        self.app.processEvents()
        self.assertTrue(p.activity.isVisible())
        self.assertEqual(p.activity.text.text(), "생각 중…")
        self.assertEqual(p.activity.time.text(), "")
        p.activity.began -= 65
        server.notify("item/agentMessage/delta", itemId="a", delta="답")
        self.assertEqual(p.activity.text.text(), "답변 작성 중…")
        self.assertRegex(p.activity.time.text(), r"^1:0\d$")
        p.activity.changed -= 2
        p.activity.refresh()
        p.activity.refresh()
        self.assertEqual(p.activity.text.text(), "생각 중…")
        self.w.set_language("en")
        self.assertEqual(p.activity.text.text(), "Thinking…")
        self.finish(server)
        self.assertTrue(p.activity.isHidden())
        self.assertFalse(p.activity.timer.isActive())
        for end in (p.pause, p.stop):
            self.start("다시")
            self.assertTrue(p.activity.timer.isActive())
            end()
            self.assertFalse(p.activity.timer.isActive())

    def test_a_message_during_a_task_joins_it_and_enters_the_chat_only_when_read(self):
        self.remember()
        p = self.open_chat()
        server = self.start("동굴 파 줘")
        server.notify("item/agentMessage/delta", itemId="a", delta="동굴을 파는 중")
        self.assertFalse(p.send_btn.isVisible())
        self.assertTrue(p.running_btn.isVisible())
        self.enter("탐험부터 해 줘")
        self.assertEqual(server.sent[-1]["method"], "turn/steer")
        self.assertEqual(p.editor.toPlainText(), "")
        self.assertTrue(p.waiting_list.isVisible())
        self.assertEqual(p.records, [("user", "동굴 파 줘")])
        self.read(server, "탐험부터 해 줘")
        self.assertFalse(p.waiting_list.isVisible())
        self.finish(server, "탐험을 보냈습니다.")
        expected = [
            ("user", "동굴 파 줘"),
            ("assistant", "동굴을 파는 중"),
            ("user", "탐험부터 해 줘"),
            ("assistant", "탐험을 보냈습니다."),
        ]
        self.assertEqual(p.records, expected)
        self.assertEqual(p.db.messages(p.key), expected)
        self.assertEqual([b.toPlainText() for b in p.scroll.findChildren(Bubble)], [t for _, t in expected])
        self.assertFalse(p.client.busy)

    def test_queued_messages_run_one_at_a_time_after_each_finished_task(self):
        values = self.remember()
        p = self.open_chat()
        server = self.start("첫 작업")
        values["chatRunning"] = "queue"
        self.enter("둘째")
        self.enter("셋째")
        self.assertEqual(server.sent[-1]["method"], "turn/start")
        p.editor.setPlainText("쓰는 중")
        self.finish(server, "첫 답")
        self.assertIn("둘째", server.sent[-1]["params"]["input"][0]["text"])
        self.assertFalse(p.editor.isReadOnly())
        server.respond({"turn": {"id": "turn"}})
        self.assertEqual([item.text for item in p.waiting], ["셋째"])
        self.finish(server, "둘째 답")
        server.respond({"turn": {"id": "turn"}})
        self.finish(server, "셋째 답")
        self.assertEqual(
            [text for _, text in p.records], ["첫 작업", "첫 답", "둘째", "둘째 답", "셋째", "셋째 답"]
        )
        self.assertEqual(p.editor.toPlainText(), "쓰는 중")
        self.assertFalse(p.client.busy or p.waiting)

    def test_a_queued_message_never_moves_what_the_user_is_reading(self):
        values = self.remember()
        p = self.open_chat()
        self.complete("먼저", "긴 답변입니다.\n" * 50)
        bar = p.scroll.verticalScrollBar()
        for position in ("top", "bottom"):
            with self.subTest(position=position):
                server = self.start("작업")
                values["chatRunning"] = "queue"
                self.enter("다음")
                for _ in range(6):
                    self.app.processEvents()
                bar.setValue(20 if position == "top" else bar.maximum())
                self.finish(server, "답\n" * 20)
                for _ in range(6):
                    self.app.processEvents()
                self.assertTrue(p.client.busy)
                self.assertEqual(bar.value(), 20 if position == "top" else bar.maximum())
                p.stop()

    def test_the_activity_never_widens_a_narrow_chat(self):
        p = self.open_chat()
        self.start("작업")
        p.activity.text.setText("Waiting for your approval on the iPhone " * 3)
        self.assertLess(p.activity.minimumSizeHint().width(), 200)

    def test_ctrl_enter_uses_the_other_way_once_and_the_menu_changes_the_default(self):
        values = self.remember()
        p = self.open_chat()
        server = self.start("작업")
        self.enter("나중에", Qt.KeyboardModifier.ControlModifier)
        self.assertEqual([(i.steer, bool(i.ident)) for i in p.waiting], [(False, False)])
        self.enter("지금")
        self.assertEqual([(i.steer, bool(i.ident)) for i in p.waiting], [(False, False), (True, True)])
        with patch.object(QMenu, "popup"):
            p.running_btn.click()
            menu = p.findChildren(QMenu)[-1]
            next(a for a in menu.actions() if a.text().startswith("대기열")).trigger()
            menu.close()
        self.assertEqual(values["chatRunning"], "queue")
        self.enter("지금 다시", Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(server.sent[-1]["method"], "turn/steer")
        self.enter("맨 나중")
        self.assertEqual([i.steer for i in p.waiting], [False, True, True, False])
        p.steer_now(p.waiting[0])
        self.assertTrue(p.waiting[0].ident)
        p.take_back(p.waiting[0])  # Already sent. It can't come back.
        self.assertEqual(len(p.waiting), 4)
        p.take_back(p.waiting[-1])
        self.assertEqual(p.editor.toPlainText(), "맨 나중")

    def test_stopping_returns_unread_messages_instead_of_running_them(self):
        self.remember()
        for end in ("stop", "pause", "failed"):
            with self.subTest(end=end):
                p = self.open_chat() if not self.w.chat else self.w.chat
                server = self.start("작업")
                self.enter("끼어들기")
                self.enter("대기", Qt.KeyboardModifier.ControlModifier)
                p.editor.setPlainText("쓰는 중")
                sent = len(p.db.messages(p.key))
                if end == "failed":
                    server.notify("error", willRetry=False)
                else:
                    getattr(p, end)()
                self.assertFalse(p.client.busy or p.waiting or p.waiting_list.isVisible())
                self.assertEqual(p.editor.toPlainText(), "끼어들기\n\n대기\n\n쓰는 중")
                self.assertEqual(len(p.db.messages(p.key)), sent)

    def test_an_unread_message_starts_the_next_task_when_the_task_ends_first(self):
        self.remember()
        p = self.open_chat()
        server = self.start("작업")
        self.enter("대기", Qt.KeyboardModifier.ControlModifier)
        self.enter("끼어들기")
        self.finish(server, "답")
        self.assertEqual(server.sent[-1]["method"], "turn/start")
        self.assertIn("끼어들기", server.sent[-1]["params"]["input"][0]["text"])
        server.respond({"turn": {"id": "turn"}})
        server = self.w.chat.client.process
        self.enter("거절될 메시지")
        server.message.emit({"id": server.sent[-1]["id"], "error": {"code": -32600}})
        self.assertEqual([(i.text, i.steer, i.ident) for i in p.waiting][-1], ("거절될 메시지", False, ""))
        self.assertEqual(p.records[-1], ("user", "끼어들기"))

    def test_a_queued_message_waits_for_access_like_any_other(self):
        self.remember()
        self.live()
        p = self.open_chat()
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            p.authorize("control")
        server = self.start("작업")
        self.enter("대기", Qt.KeyboardModifier.ControlModifier)
        with patch.object(p, "_grant_access", return_value=False):
            self.finish(server, "답")
        self.assertEqual(server.sent[-1]["method"], "turn/start")
        self.assertNotIn("대기", server.sent[-1]["params"]["input"][0]["text"])
        self.assertEqual(p.editor.toPlainText(), "대기")
        self.assertFalse(p.waiting or p.client.busy)

    def test_a_pc_folder_needs_its_own_confirmation_for_each_path_and_ai(self):
        values = self.remember()
        p = self.open_chat()
        first, second = self.base / "첫 폴더", self.base / "둘째"
        first.mkdir()
        second.mkdir()
        self.enterContext(patch("iphonedesk.commands.files._protected", return_value=[]))
        self.assertIsNone(p.client.folder)
        with (
            patch("iphonedesk.ui.chat.QFileDialog.getExistingDirectory") as pick,
            patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Rejected) as ask,
        ):
            pick.return_value = ""
            p.choose_folder("write")
            ask.assert_not_called()
            pick.return_value = str(first).replace("\\", "/")
            p.choose_folder("write")
            self.assertIsNone(p.client.folder)
            self.assertEqual(values, {})
            ask.return_value = QDialog.DialogCode.Accepted
            p.choose_folder("write")
            self.assertEqual((p.client.folder.path, p.client.folder.write), (str(first), True))
            self.assertIn("PC 폴더", p.disclosure.text())
            old, asked = p.client.folder, ask.call_count
            p.choose_folder("read")
            self.assertTrue(old.closed)
            self.assertFalse(p.client.folder.write)
            p.choose_folder("off")
            self.assertIsNone(p.client.folder)
            self.assertNotIn("PC 폴더", p.disclosure.text())
            p.choose_folder("write")
            self.assertEqual((ask.call_count, pick.call_count), (asked, 3))
            pick.return_value = str(second)
            p.choose_folder("read", pick=True)
            self.assertEqual(ask.call_count, asked + 1)
            self.assertEqual(p.client.folder.path, str(second))
            p.choose_folder("write")
            self.assertEqual(ask.call_count, asked + 2)
        p.new_chat()
        self.assertEqual((p.client.folder.path, p.client.folder.write), (str(second), True))
        p.choose_provider("claude")
        self.assertIsNone(p.client.folder)
        # An edited settings file cannot widen what was confirmed.
        values["chatFolder/codex/path"] = str(self.base)
        p.choose_provider("codex")
        self.assertIsNone(p.client.folder)

    def test_the_web_search_switch_applies_to_the_open_chat_at_once(self):
        values = self.remember()
        p = self.open_chat()
        self.assertIsNone(p.client.web)
        self.w.set_web_search(True)
        self.assertEqual(values["chatWeb"], "on")
        first = p.client.web
        self.assertFalse(first.closed)
        self.w.set_web_search(True)
        self.assertIs(p.client.web, first)
        self.w.set_web_search(False)
        self.assertTrue(first.closed)  # A search that is still running ends too.
        self.assertIsNone(p.client.web)
        self.w.set_web_search(True)
        p.choose_provider("claude")  # One choice for every AI and every chat.
        self.assertIsNotNone(p.client.web)
        p.new_chat()
        self.assertIsNotNone(p.client.web)

    def test_the_folder_dialog_states_the_path_level_and_risks(self):
        self.remember()
        p = self.open_chat()
        shown = []

        def record(dialog):
            texts = [label.text() for label in dialog.findChildren(QLabel)]
            shown.append((" ".join(texts), dialog.approve.text()))
            return QDialog.DialogCode.Rejected

        with patch.object(DeskDialog, "exec", record):
            p._confirm_folder("C:\\Notes\\해츨링", "read")
            p._confirm_folder("C:\\Notes\\해츨링", "write")
        (reading, read), (writing, write) = shown
        self.assertEqual((read, write), ("읽기만 허용", "읽기와 쓰기 허용"))
        for text in (reading, writing):
            self.assertIn("C:\\Notes\\해츨링", text.replace("\u200b", ""))
            self.assertIn("Codex 모델에 전송됩니다", text)
        self.assertIn("찾아 읽을 수 있습니다", reading)
        self.assertNotIn("고칠 수 있습니다", reading)
        self.assertIn("고칠 수 있습니다", writing)
        self.assertIn("노트를 잘못 고치거나", writing)

    def test_claude_code_has_the_folder_and_reports_each_save(self):
        self.remember()
        self.enterContext(patch("iphonedesk.commands.files._protected", return_value=[]))
        p = self.open_chat()
        p.choose_provider("claude")
        vault = self.base / "vault"
        vault.mkdir()
        with (
            patch("iphonedesk.ui.chat.QFileDialog.getExistingDirectory", return_value=str(vault)),
            patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted),
        ):
            p.choose_folder("write")
        self.assertTrue(p.folder_btn.isVisible() and p.client.can_steer)
        self.assertTrue(p.folder_btn.property("granted"))
        with patch.object(self.w, "toast") as toast:
            p.client.saved.emit("플리팅/기록.md")
        toast.assert_called_once_with("PC에 저장했습니다: 기록.md")

    def test_a_message_typed_while_the_cli_starts_joins_the_task(self):
        self.remember()
        p = self.open_chat()
        p.editor.setPlainText("첫 요청")
        p.submit()
        server = p.client.process
        self.assertTrue(p.editor.isReadOnly())
        p.editor.setPlainText("덧붙일 말")
        p.submit()
        self.assertEqual([(i.steer, i.ident) for i in p.waiting], [(True, "")])
        server.respond({})
        server.respond({"requiresOpenaiAuth": False})
        server.respond(isolated())
        server.respond({"turn": {"id": "turn"}})
        self.assertEqual(server.sent[-1]["method"], "turn/steer")
        self.assertTrue(p.waiting[0].ident)

    def test_an_added_message_applies_saved_access_to_an_iphone_connected_since(self):
        values = self.remember()
        p = self.open_chat()
        server = self.start("노트 정리해 줘")
        key = f"chatPhoneAccess/{'a' * 64}/codex"
        values[key + "/mode"] = values[key + "/notice"] = "control"
        self.live()
        self.enter("나중에 볼 것", Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(p.client.access.mode, "off")  # A queued message gives this task nothing.
        self.enter("연결했어. 화면 봐 줘")
        self.assertEqual(p.client.access.mode, "control")
        self.assertIn("access: control", server.sent[-1]["params"]["input"][0]["text"])

    def test_a_storage_error_returns_waiting_messages_instead_of_keeping_them(self):
        self.remember()
        p = self.open_chat()
        server = self.start("작업")
        self.enter("대기", Qt.KeyboardModifier.ControlModifier)
        with patch.object(p.db, "append", side_effect=sqlite3.OperationalError):
            self.finish(server, "답")
        self.assertEqual(p.status, "storage")
        self.assertEqual((p.waiting, p.editor.toPlainText()), ([], "대기"))

    def test_folding_the_chat_keeps_the_task_and_its_queue_running(self):
        self.remember()
        self.live()
        p = self.open_chat()
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            p.authorize("control")
        server = self.start("작업")
        self.enter("다음 작업", Qt.KeyboardModifier.ControlModifier)
        self.w.ai_btn.click()
        self.assertTrue(p.isHidden())
        self.assertTrue(p.client.busy and p.poll.isActive())
        self.assertEqual(p.client.access.mode, "control")
        self.assertTrue(self.w.ai_dot.isVisible())
        self.assertIn("작업 중", self.w.ai_btn.toolTip())
        self.finish(server, "첫 답")
        self.assertIn("다음 작업", server.sent[-1]["params"]["input"][0]["text"])
        self.assertEqual(p.client.access.mode, "control")
        server.respond({"turn": {"id": "turn"}})
        with patch.object(self.w, "toast") as toast:
            self.finish(server, "둘째 답")
        toast.assert_called_once_with("AI 작업이 끝났습니다.")
        # Nothing stays behind a folded chat after the last task.
        self.assertTrue(server.closed)
        self.assertEqual(p.client.access.mode, "off")
        self.assertFalse(p.poll.isActive() or self.w.ai_dot.isVisible())
        self.w.ai_btn.click()
        self.assertEqual([text for _, text in p.records], ["작업", "첫 답", "다음 작업", "둘째 답"])

    def test_a_task_without_an_iphone_goes_on_behind_a_minimized_window(self):
        self.remember()
        p = self.open_chat()
        for keep in (True, False):
            with self.subTest(keep=keep):
                server = self.start("노트 정리")
                self.enter("다음 작업", Qt.KeyboardModifier.ControlModifier)
                if keep:
                    self.w.showMinimized()
                else:
                    self.send_to_tray()
                self.app.processEvents()
                self.assertTrue(self.engine.minimized)  # Nothing looks for iPhones meanwhile.
                self.assertEqual(p.client.busy, keep)
                if keep:
                    self.finish(server, "첫 답")
                    self.assertIn("다음 작업", server.sent[-1]["params"]["input"][0]["text"])
                    server.respond({"turn": {"id": "turn"}})
                    self.finish(server, "둘째 답")
                    self.assertFalse(p.client.busy)
                    self.assertFalse(self.w.message.isHidden() or self.w.toast_timer.isActive())
                self.w.restore_window()
                self.app.processEvents()
                self.assertFalse(self.engine.minimized)
                # A chat that ended with its window shows the reason itself.
                self.assertEqual(self.w.message.isVisible() and self.w.toast_timer.isActive(), keep)
        self.assertEqual(p.editor.toPlainText(), "다음 작업")

    def test_a_detached_chat_still_works_while_the_main_window_is_minimized(self):
        self.remember()
        self.live()
        p = self.open_chat()
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted) as ask:
            p.authorize("control")
            self.w.showMinimized()
            self.app.processEvents()
            self.assertFalse(p.on_screen)  # The docked chat went away with its window.
            self.enter("보이지 않는 창에서 보낸 글")
            self.assertFalse(p.client.busy)
            p.editor.clear()
            self.w.showNormal()
            p.toggle_float()
            self.app.processEvents()
            self.w.showMinimized()
            self.app.processEvents()
            self.assertTrue(p.on_screen and self.engine.enabled)
            p.authorize("full")
            self.assertEqual(ask.call_count, 2)
        self.assertEqual(p.client.access.choice, "full")
        server = self.start("계산기를 열어 줘")
        self.assertTrue(p.client.busy)
        self.assertEqual(p.client.access.mode, "control")
        self.finish(server, "열었습니다.")
        self.assertTrue(self.w.message.isHidden())  # The user already saw the reply in the chat.
        p.new_chat()
        self.assertEqual(p.client.access.choice, "full")
        # Docking the chat again brings the main window back.
        p.toggle_float()
        self.app.processEvents()
        self.assertFalse(self.w.isMinimized() or p.isWindow())
        self.assertTrue(p.on_screen)

    def test_a_detached_chat_sends_without_an_iphone_while_the_main_window_is_minimized(self):
        self.remember()
        p = self.open_chat()
        p.toggle_float()
        self.w.showMinimized()
        self.app.processEvents()
        self.assertTrue(self.engine.minimized)
        server = self.start("노트 정리")
        self.assertTrue(p.client.busy)
        self.enter("제목도 바꿔 줘")
        self.assertEqual(server.sent[-1]["method"], "turn/steer")
        # The tray hides the chat too, and nothing goes on behind it.
        self.send_to_tray()
        self.assertFalse(p.client.busy or p.on_screen)
        self.enter("보이지 않는 창에서 보낸 글")
        self.assertFalse(p.client.busy)

    def test_windows_keeps_only_a_detached_chat_while_the_main_window_is_minimized(self):
        p = self.open_chat()
        with patch("iphonedesk.ui.chat.taskbar.set_owner") as owner:
            p.follow_window()
            p.toggle_float()
            p.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, False)
            self.addCleanup(p.setAttribute, Qt.WidgetAttribute.WA_DontShowOnScreen, True)
            owner.assert_not_called()
            window = int(p.winId())
            for minimized, parent in ((True, None), (False, int(self.w.winId()))):
                with patch.object(self.w, "isMinimized", return_value=minimized):
                    p.follow_window()
                owner.assert_called_with(window, parent)

    def test_a_folded_task_that_ends_with_the_share_says_so(self):
        self.remember()
        self.live()
        p = self.open_chat()
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            p.authorize("control")
        self.start("작업")
        self.w.ai_btn.click()
        self.engine.enabled = self.engine.running = False
        self.w.status("pause", "Stopped")
        self.app.processEvents()
        self.assertFalse(p.client.busy)
        self.assertTrue(self.w.message.isVisible())
        self.assertIn("멈췄습니다", self.w.message.text())

    def test_reopening_a_folded_chat_shows_the_same_running_task(self):
        self.remember()
        p = self.open_chat()
        server = self.start("작업")
        self.w.ai_btn.click()
        server.notify("item/agentMessage/delta", itemId="a", delta="진행 중")
        self.scan.reset_mock()
        self.w.ai_btn.click()
        self.scan.assert_not_called()
        self.assertTrue(p.isVisible() and p.client.busy and p.activity.isVisible())
        self.assertEqual(p.reply.toPlainText(), "진행 중")
        self.w.ai_btn.click()
        p.stop()
        self.assertTrue(server.closed)

    def test_a_folded_chat_comes_back_when_an_action_needs_confirmation(self):
        p = self.input_request("문구")[0]
        p.input_review.reject()
        self.assertFalse(p.client.busy)
        with patch("iphonedesk.ui.chat.DeskDialog.exec", return_value=QDialog.DialogCode.Accepted):
            p.authorize("control")
        server = self.start("다시")
        self.w.ai_btn.click()
        self.assertTrue(p.isHidden())
        c = self.engine.control
        c.view = View("b" * 32, c.epoch, c.revision, 0, 240, 480, time.monotonic() + 45)
        with patch.object(self.engine, "loop", NS(is_running=lambda: True)):
            server.tool(tool="iphone_type", arguments={"view": c.view.token, "text": "문구"})
        self.assertTrue(p.isVisible())
        self.assertIsNotNone(p.input_review)
        self.assertTrue(p.client.busy)
        self.w.stop_for_background()
        self.assertFalse(p.client.busy)

    def test_a_missing_or_protected_folder_is_not_accepted(self):
        values = self.remember()
        p = self.open_chat()
        with (
            patch("iphonedesk.ui.chat.QFileDialog.getExistingDirectory") as pick,
            patch.object(DeskDialog, "exec") as ask,
            patch.object(self.w, "toast") as toast,
        ):
            for path in (str(self.base / "gone"), "C:/Windows"):
                pick.return_value = path
                p.choose_folder("read")
            self.assertEqual(toast.call_count, 2)
            self.assertNotEqual(*(call.args[0] for call in toast.call_args_list))
            ask.assert_not_called()
            # Nobody can see the main window here, so the chat itself says why.
            p.toggle_float()
            self.w.showMinimized()
            p.choose_folder("read")
            self.assertEqual(toast.call_count, 2)
            self.assertIn("선택할 수 없습니다", p.notice.text())
            self.assertTrue(p.notice.isVisible())
        self.assertEqual(values, {})

    def test_approval_requires_live_share_and_is_rechecked_after_modal(self):
        p = self.open_chat()
        with patch("iphonedesk.ui.chat.DeskDialog.exec", return_value=QDialog.DialogCode.Accepted) as ask:
            p.authorize("control")
            ask.assert_not_called()
            self.live()
            ask.side_effect = lambda: (self.w.revoke_session(), QDialog.DialogCode.Accepted)[1]
            p.authorize("control")
        self.assertEqual(p.client.access.mode, "off")

    def input_request(self, text=None):
        self.live()
        p = self.open_chat()
        with patch("iphonedesk.ui.chat.DeskDialog.exec", return_value=QDialog.DialogCode.Accepted):
            p.authorize("control")
        server = self.start("리턴" if text is None else "입력")
        c = self.engine.control
        c.observe(frame(), False, c.mirror.cover.revision)
        c.view = View("a" * 32, c.epoch, c.revision, 0, 240, 480, time.monotonic() + 45)
        call = self.enterContext(patch.object(p.client.access, "_run"))
        with patch.object(self.engine, "loop", NS(is_running=lambda: True)):
            if text is not None:
                server.tool(tool="iphone_type", arguments={"view": c.view.token, "text": text})
            else:
                server.tool(tool="iphone_button", arguments={"view": c.view.token, "button": "return"})
        self.app.processEvents()
        self.assertIsNotNone(p.input_review)
        self.assert_offscreen(p.input_review)
        call.assert_not_called()
        return p, server, call

    def test_review_shows_untrusted_text_literally_and_approves_only_the_original_once(self):
        text = "<img src='untrusted'>\u202e순서\n" + "메모 내용 " * 190 + "마지막 줄"
        p, server, call = self.input_request(text)
        dialog = p.input_review
        preview = dialog.findChild(QPlainTextEdit)
        self.assertTrue(preview.isReadOnly())
        self.assertIn("<img src='untrusted'>⟨U+202E⟩순서↵\n", preview.toPlainText())
        self.assertTrue(preview.toPlainText().endswith("마지막 줄"))
        self.assertFalse(dialog.approve.isEnabled())
        bar = preview.verticalScrollBar()
        bar.setValue(bar.maximum())
        self.assertTrue(dialog.approve.isEnabled())
        dialog.approve.click()
        self.assertIsNone(p.input_review)
        call.assert_called_once()
        self.assertEqual(call.call_args.args[-2], {"view": "a" * 32, "text": text})
        self.assertFalse(server.closed)
        self.assertEqual(p.client.access.mode, "control")

    def test_allow_in_this_chat_skips_the_next_review_until_access_is_chosen_again(self):
        p, server, call = self.input_request("긴 문구 " * 200)
        dialog = p.input_review
        self.assertEqual(dialog.always.text(), "이 대화에서 글 입력 계속 허용")
        self.assertFalse(dialog.always.isEnabled() or dialog.always.isDefault())
        bar = dialog.findChild(QPlainTextEdit).verticalScrollBar()
        bar.setValue(bar.maximum())
        self.assertLess(dialog.remaining.geometry().bottom(), dialog.always.geometry().top())
        self.assertLess(dialog.always.geometry().bottom(), dialog.approve.geometry().top())
        dialog.always.click()
        self.assertIsNone(p.input_review)
        call.assert_called_once()

        ids = iter(range(200, 210))

        def request(tool, **args):
            c = self.engine.control
            c.view = View("b" * 32, c.epoch, c.revision, 0, 240, 480, time.monotonic() + 45)
            with patch.object(self.engine, "loop", NS(is_running=lambda: True)):
                server.tool(next(ids), tool=tool, arguments={"view": "b" * 32, **args})
            self.app.processEvents()

        request("iphone_type", text="다음 문구")
        self.assertIsNone(p.input_review)
        self.assertEqual(call.call_count, 2)
        # Choosing the same menu item again is how the user returns to being asked.
        with patch.object(DeskDialog, "exec", side_effect=AssertionError("already confirmed")):
            p.authorize("control")
        request("iphone_type", text="또 다른 문구")
        self.assertIsNotNone(p.input_review)
        self.assertEqual(call.call_count, 2)
        p.dismiss()

    def test_return_decline_timeout_and_session_change_never_reach_input_queue(self):
        for reason in ("escape", "timeout", "lock", "finish", "dismiss"):
            with self.subTest(reason=reason):
                p, server, call = self.input_request()
                dialog = p.input_review
                self.assertFalse(dialog.approve.isDefault())
                if reason == "escape":
                    QTest.keyClick(dialog, Qt.Key.Key_Escape)
                elif reason == "timeout":
                    with patch("time.monotonic", return_value=dialog.expires):
                        p.poll.timeout.emit()
                    self.assertEqual(p.status, "review_timeout")
                elif reason == "lock":
                    self.w.session_change += 1
                    dialog.approve.click()
                elif reason == "finish":
                    server.notify("turn/completed", turn={"id": "turn", "status": "completed"})
                else:
                    p.dismiss()
                self.assertIsNone(p.input_review)
                self.assertFalse(dialog.isVisible() or p.client.busy)
                dialog.accept()
                call.assert_not_called()
                if reason != "finish":
                    self.assertEqual(p.client.access.mode, "off")
                p.dismiss()
                self.app.processEvents()

    def test_review_counts_down_and_closes_on_screen_or_grant_change(self):
        for reason in ("screen", "grant"):
            with self.subTest(reason=reason):
                p, server, call = self.input_request("내용 확인")
                dialog = p.input_review
                with patch("time.monotonic", return_value=dialog.expires - 3.1):
                    p.poll.timeout.emit()
                self.assertEqual(dialog.remaining.text(), "4초 후 자동 중단")
                if reason == "screen":
                    self.engine.control.changed()
                else:
                    self.assertTrue(p.client.access.grant("control"))
                p.poll.timeout.emit()
                self.assertIsNone(p.input_review)
                self.assertFalse(dialog.isVisible())
                self.assertTrue(server.closed)
                self.assertEqual(p.status, "review_changed")
                self.assertEqual(p.client.access.mode, "off")
                dialog.accept()
                call.assert_not_called()
                p.dismiss()
                self.app.processEvents()

    def test_gesture_review_marks_only_a_valid_point_on_the_visible_phone(self):
        p = self.open_chat()
        view = View("a" * 32, 1, 1, 90, 480, 240, time.monotonic() + 45)
        args = {"x": 135, "y": 180, "to_x": 370, "to_y": 33}
        self.assertIsNone(InputReview.create(p, "swipe", args, view))
        self.w.view.frame(frame(90))
        self.assertIsNone(InputReview.create(p, "tap", {"x": 500, "y": 20}, view))
        dialog = InputReview.create(p, "swipe", args, view)
        self.addCleanup(dialog.deleteLater)
        images = [label.pixmap() for label in dialog.findChildren(QLabel) if not label.pixmap().isNull()]
        self.assertTrue(any(image.width() > 100 and image.width() > image.height() for image in images))
        portrait = View("b" * 32, 1, 1, 0, 240, 480, time.monotonic() + 45)
        self.w.view.frame(frame(0))
        pull = {"x": 120, "y": 10, "to_x": 120, "to_y": 260}
        reviews = {
            False: (
                "화면 상단에서 아래로 쓸어 내릴까요?",
                "노란 원에서 동작을 시작합니다. 알림 센터나 제어 센터가 열릴 수 있으니 위치를 확인하세요.",
            ),
            True: (
                "입력 후 화면 상단에서 아래로 쓸어 내릴까요?",
                "노란 원에서 동작을 시작합니다. 메시지가 전송되거나 알림·제어 센터가 열릴 수 있으니 위치와 내용을 확인하세요.",
            ),
        }
        self.addCleanup(setattr, p.client.access, "_typed", False)
        for typed, (title, tip) in reviews.items():
            with self.subTest(typed=typed):
                p.client.access._typed = typed
                top_pull = InputReview.create(p, "swipe", pull, portrait)
                self.addCleanup(top_pull.deleteLater)
                self.assertEqual(top_pull.windowTitle(), title)
                self.assertIn(tip, [label.text() for label in top_pull.findChildren(QLabel)])
                self.assertEqual(top_pull.approve.text(), "한 번 허용")
        # An ordinary swipe after typing keeps its own wording.
        scroll = InputReview.create(p, "swipe", {"x": 120, "y": 400, "to_x": 120, "to_y": 200}, portrait)
        self.addCleanup(scroll.deleteLater)
        self.assertEqual(scroll.windowTitle(), "입력 후 화면을 쓸어 넘길까요?")

    def test_repeat_review_shows_target_count_and_interval_without_permanent_approval(self):
        p = self.open_chat()
        view = View("a" * 32, 1, 1, 0, 240, 480, time.monotonic() + 45)
        self.w.view.frame(frame())
        args = {"x": 120, "y": 360, "count": 50, "interval_ms": 1250}
        for language, title, accept in (
            ("ko", "이 위치를 반복해서 탭할까요?", "반복 시작"),
            ("en", "Tap here repeatedly?", "Start tapping"),
        ):
            self.w.set_language(language)
            dialog = InputReview.create(p, "repeat_tap", args, view)
            self.addCleanup(dialog.deleteLater)
            labels = dialog.findChildren(QLabel)
            self.assertEqual(dialog.windowTitle(), title)
            self.assertEqual(dialog.approve.text(), accept)
            self.assertTrue(any("50" in label.text() and "1.25" in label.text() for label in labels))
            self.assertTrue(any(not label.pixmap().isNull() for label in labels))
            self.assertFalse(hasattr(dialog, "always"))
            p.client.access.reader_options = Options("codex", "light", "low")
            watch = {
                "x": 20,
                "y": 40,
                "width": 80,
                "height": 40,
                "every": 10,
                "kind": "number",
                "at_least": 8000,
            }
            monitored = InputReview.create(p, "repeat_tap", args | {"watch": watch}, view)
            self.addCleanup(monitored.deleteLater)
            labels = monitored.findChildren(QLabel)
            self.assertTrue(any("light" in label.text() and "8000" in label.text() for label in labels))
            self.assertFalse(hasattr(monitored, "always"))

    def test_secondary_model_is_opt_in_per_provider_and_advertised_after_restart(self):
        values = self.remember()
        self.live()
        p = self.open_chat()
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            p.authorize("control")
        controls = p.settings
        old = self.start("처음")
        self.finish(old, "답")
        controls._stop_probe()
        models = {"": Model("Astra", id="gpt-6.3-astra"), "gpt-6-luna": Model("Luna", ("low",))}
        controls.catalogs["codex"] = models
        self.assertIsNone(controls.reader_options)
        with patch.object(QMenu, "popup"):
            controls.popup("model")
        menu = next(a.menu() for a in controls.menu.actions() if a.text() == "반복 탭 보조 모델")
        next(a for a in menu.actions() if a.text().startswith("자동 선택")).trigger()
        self.assertEqual(values["chatReader/codex"], "auto")
        self.assertEqual(controls.reader_options, Options("codex", "gpt-6-luna", "low"))
        server = self.start("작업")
        self.assertTrue(old.closed)
        params = next(m["params"] for m in server.sent if m.get("method") == "thread/start")
        tool = next(t for t in params["dynamicTools"] if t["name"] == "iphone_repeat_tap")
        self.assertIn("watch", tool["inputSchema"]["properties"])
        self.finish(server, "완료")
        values["chatReader/codex"] = "off"
        server = self.start("다음")
        self.assertIsNone(p.client.access.reader_options)
        self.finish(server, "완료")

    def test_same_provider_switch_preserves_mode_and_deadline_but_not_old_chat_access(self):
        self.live()
        p = self.open_chat()
        self.complete("첫 질문", "첫 대답")
        first = p.key
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted) as ask:
            p.authorize("control")
            commands = self.engine.control
            deadline = commands.deadline
            old = p.client
            p.new_btn.click()
            self.assertTrue(old.access.mode == "off" and old.process is None)
            self.assertEqual(p.records, [])
            self.assertTrue(p.granted and self.w.ai_dot.isVisible())
            self.assertEqual(p.client.access.mode, "control")
            self.assertEqual(p.access_btn.text(), "화면과 조작 허용")
            self.assertEqual(commands.deadline, deadline)
            p.history_btn.click()
            self.assertEqual(p.current().id, first)
            old = p.client
            p.choose.trigger()
            self.assertEqual(p.key, first)
            self.assertEqual(old.access.mode, "off")
            self.assertEqual(p.client.access.mode, "control")
            self.assertEqual(commands.deadline, deadline)
            ask.assert_called_once()
            p.history_btn.click()
            p.archive.trigger()
            self.assertIsNone(commands.permission)
            self.assertFalse(p.granted or self.w.ai_dot.isVisible())

    def test_switch_never_revives_expired_revoked_or_different_share_access(self):
        self.live()
        p = self.open_chat()
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            p.authorize("control")
            self.engine.control.deadline = 0
            p.new_chat()
            self.assertEqual(p.client.access.mode, "off")
            p.authorize("screen")
            p.authorize("off")
            p.new_chat()
            self.assertEqual(p.client.access.mode, "off")
            p.authorize("control")
            self.live()
            p.new_chat()
            self.assertEqual(p.client.access.mode, "off")
            self.assertIsNone(self.engine.control.permission)
            p.authorize("screen")
            other = p.db.create("Other provider", Options("claude"))
            p.toggle_list()
            self.assertEqual(p.current().id, other)
            p.open_selected()
            self.assertEqual(p.client.provider, "claude")
            self.assertEqual(p.client.access.mode, "off")
            self.assertIsNone(self.engine.control.permission)

    def test_revoke_on_pause_disconnect_and_close(self):
        self.live()
        p = self.open_chat()
        with patch("iphonedesk.ui.chat.DeskDialog.exec", return_value=QDialog.DialogCode.Accepted):
            p.authorize("screen")
            self.assertEqual(p.client.access.mode, "screen")
            self.assertEqual(self.w.brand.text(), "iPhoneDesk")
            self.assertTrue(self.w.ai_dot.isVisible())
            p.new_btn.click()
            self.assertEqual(p.client.access.mode, "screen")
            p.authorize("control")
            self.assertEqual(p.client.access.mode, "control")
            self.start("확인")
            p.pause_btn.click()
            self.assertEqual(p.client.access.mode, "off")
            p.authorize("screen")
            self.w.status("pause", "")
            self.assertEqual(p.client.access.mode, "off")
            self.live()
            p.authorize("control")
            p.close_btn.click()
            self.assertIsNone(self.engine.control.permission)

    def attach(self, *names, error=""):
        """Attach made-up files and wait for the worker thread."""
        p = self.w.chat

        def prepare(source, started):
            if error:
                raise Unusable(error)
            thumb = QImage(8, 8, QImage.Format.Format_RGB32) if source.endswith("png") else None
            return File(Path(source).name, "eA==", "image/png" if thumb else "", thumb=thumb)

        with (
            patch("iphonedesk.ui.chat_files.load", side_effect=lambda source: source),
            patch("iphonedesk.ui.chat_files.prepare", side_effect=prepare),
        ):
            p.attach(list(names))
            end = time.monotonic() + 10
            while any(not item.file for item in p.files) and time.monotonic() < end:
                self.app.processEvents()
                time.sleep(0.002)

    def test_a_reply_is_formatted_while_the_users_words_stay_as_typed(self):
        p = self.open_chat()
        self.complete("**굵게** https://e.com", "**결과(표)**입니다.\n[문서](https://e.com/a)")
        mine, reply = p.scroll.findChildren(Bubble)
        self.assertEqual(mine.toPlainText(), "**굵게** https://e.com")
        self.assertEqual(reply.toPlainText(), "결과(표)입니다.\n문서")
        self.assertEqual(reply.source, "**결과(표)**입니다.\n[문서](https://e.com/a)")
        # Only a reply with a link is a stop for the Tab key.
        self.assertEqual(reply.focusPolicy(), Qt.FocusPolicy.StrongFocus)
        self.assertEqual(mine.focusPolicy(), Qt.FocusPolicy.ClickFocus)
        with patch("iphonedesk.ui.chat.QDesktopServices.openUrl") as opened:
            cursor = reply.document().find("문서")
            spot = reply.cursorRect(cursor).center() - QPoint(8, 0)
            QTest.mouseClick(reply.viewport(), Qt.MouseButton.LeftButton, pos=spot)
            opened.assert_called_once_with(QUrl("https://e.com/a"))
            opened.reset_mock()
            for address in ("file:///C:/Windows/win.ini", "ms-settings:bluetooth", "https://a@b.com/"):
                reply.open_link(QUrl(address))
            opened.assert_not_called()
        self.assertIsNone(reply.loadResource(2, QUrl("file:///C:/Windows/win.ini")))

    def test_a_long_reply_is_not_formatted_again_for_every_word(self):
        p = self.open_chat()
        server = self.start("질문")
        with patch.object(Bubble, "_fill", autospec=True, side_effect=Bubble._fill) as fill:
            for word in range(200):
                server.notify("item/agentMessage/delta", itemId="a", delta=f"낱말{word} ")
            self.assertLess(fill.call_count, 60)
            server.notify("turn/completed", turn={"id": "turn", "status": "completed"})
            self.app.processEvents()
        reply = p.scroll.findChildren(Bubble)[-1]
        self.assertTrue(reply.toPlainText().endswith("낱말199"))
        self.assertFalse(reply.late.isActive())

    def test_a_reply_that_cannot_be_formatted_is_shown_as_it_is(self):
        p = self.open_chat()
        with patch("iphonedesk.ui.chat.fill", side_effect=IndexError):
            self.complete("질문", "**답**")
        self.assertEqual(p.scroll.findChildren(Bubble)[-1].toPlainText(), "**답**")
        self.assertEqual(p.records[-1], ("assistant", "**답**"))

    def test_attachments_go_with_one_message_and_only_their_names_stay(self):
        p = self.open_chat()
        self.attach("C:/a/화면.png", "C:/a/보고서.hwp")
        self.assertTrue(p.strip.isVisible())
        server = self.start("")
        self.assertEqual((p.files, p.strip.isVisible()), ([], False))
        sent = server.sent[-1]["params"]["input"]
        self.assertEqual([item["type"] for item in sent], ["text", "image"])
        self.assertTrue(sent[0]["text"].endswith(p.ui("첨부한 파일을 확인해 줘.")))
        self.assertEqual(len(p.scroll.findChildren(Sent)), 1)
        self.finish(server, "봤습니다.")
        self.assertEqual(p.db.files(p.key), [("화면.png", "보고서.hwp"), ()])
        self.assertNotIn("eA==", str(p.db._db.execute("SELECT * FROM messages").fetchall()))
        self.finish(self.start("다음"), "네")
        self.assertEqual(len(server.sent[-1]["params"]["input"]), 1)
        # A new session knows that something was there, but gets neither the file nor a wrong claim.
        key = p.key
        p.new_chat()
        p.select(key)
        self.assertEqual(len(p.scroll.findChildren(Sent)), 1)
        text = self.start("이어서").sent[-1]["params"]["input"][0]["text"]
        self.assertIn("[Attached to this message, no longer available: 화면.png, 보고서.hwp]", text)

    def test_attachments_wait_with_their_message_and_come_back_with_it(self):
        values = self.remember()
        p = self.open_chat()
        server = self.start("작업")
        self.attach("C:/a/1.png")
        self.enter("이것도")
        self.assertEqual(server.sent[-1]["method"], "turn/steer")
        self.assertEqual(server.sent[-1]["params"]["input"][1]["type"], "image")
        self.assertEqual(p.files, [])
        self.read(server, "이것도")
        self.assertEqual(p.db.files(p.key), [(), ("1.png",)])
        values["chatRunning"] = "queue"
        self.attach("C:/a/2.png")
        self.enter("다음")
        item = p.waiting[0]
        p.take_back(item)
        self.assertEqual((p.editor.toPlainText(), [f.name for f in p.files]), ("다음", ["2.png"]))
        p.submit()
        self.attach("C:/a/3.png")
        p.editor.setPlainText("쓰는 중")
        p.stop()
        self.assertEqual(p.editor.toPlainText(), "다음\n\n쓰는 중")
        self.assertEqual([f.name for f in p.files], ["2.png", "3.png"])

    def test_a_queued_message_takes_its_attachments_into_the_next_task(self):
        values = self.remember()
        p = self.open_chat()
        server = self.start("작업")
        values["chatRunning"] = "queue"
        self.attach("C:/a/2.png")
        self.enter("다음")
        self.attach("C:/a/draft.png")
        self.finish(server, "답")
        self.assertEqual(server.sent[-1]["params"]["input"][1]["type"], "image")
        self.assertEqual([f.name for f in p.files], ["draft.png"])

    def test_a_failed_start_and_a_pause_never_lose_attachments(self):
        p = self.open_chat()
        self.attach("C:/a/1.png")
        p.editor.setPlainText("봐 줘")
        p.send_btn.click()
        p.stop()
        self.assertEqual((p.editor.toPlainText(), [f.name for f in p.files]), ("봐 줘", ["1.png"]))
        self.start("봐 줘")
        p.pause()
        self.assertEqual(p.files, [])
        p.resume_btn.click()
        server = p.client.process
        for reply in ({}, {"requiresOpenaiAuth": False}, isolated()):
            server.respond(reply)
        self.assertEqual(server.sent[-1]["params"]["input"][1]["type"], "image")
        server.respond({"turn": {"id": "turn"}})
        self.finish(server, "답")
        self.assertEqual(p.turn_files, [])

    def test_a_task_that_fails_gives_its_attachments_back_once(self):
        p = self.open_chat()
        self.attach("C:/a/1.png")
        server = self.start("봐 줘")
        self.attach("C:/a/2.png")
        self.enter("이것도")
        self.read(server, "이것도")
        self.attach("C:/a/draft.png")
        server.notify("turn/completed", turn={"id": "turn", "status": "failed"})
        self.assertEqual((p.status, p.turn_files), ("failed", []))
        self.assertEqual([f.name for f in p.files], ["1.png", "2.png", "draft.png"])
        self.assertEqual(p.editor.toPlainText(), "")  # The messages are in the chat already.
        p.editor.setPlainText("다시")
        p.submit()
        p.client.stop("failed")  # Before the AI took it
        self.assertEqual([f.name for f in p.files], ["1.png", "2.png", "draft.png"])
        self.start("다시")
        p.stop()
        self.assertEqual(p.files, [])

    def test_resume_sends_what_fits_and_survives_a_refused_message(self):
        p = self.open_chat()
        self.attach(*(f"C:/a/{n}.png" for n in range(4)))
        server = self.start("작업")
        self.attach("C:/a/4.png", "C:/a/5.png")
        self.enter("이것도")
        self.read(server, "이것도")
        p.pause()
        with patch.object(p.preparer, "start"):
            p.attach(["C:/a/slow.png"])
        p.editor.setPlainText("보내기")
        p.submit()
        self.assertEqual(p.status, "attach_busy")
        self.assertTrue(p.resume_btn.isVisible())
        p.detach(p.files[0])
        self.assertEqual(p.status, "paused")
        p.editor.clear()
        p.resume_btn.click()
        self.assertEqual([item.name for item in p.turn_files], [f"{n}.png" for n in range(5)])
        self.assertIn(
            "5.png: " + p.ui("다시 보내지 못했습니다. 필요하면 다시 첨부해 주세요."), p.notice.text()
        )

    def test_attachments_stay_with_the_draft_of_their_chat(self):
        p = self.open_chat()
        self.complete("첫 대화", "답")
        key = p.key
        self.attach("C:/a/1.png")
        p.new_chat()
        self.assertEqual((p.files, p.strip.isVisible()), ([], False))
        p.select(key)
        self.assertEqual([f.name for f in p.files], ["1.png"])
        # An unsent file must not change the provider of a new chat either.
        p.new_chat()
        self.attach("C:/a/2.png")
        p.settings.installed = ("claude",)
        p.settings.activate(choose=True)
        self.assertEqual((p.client.provider, len(p.files)), ("codex", 1))

    def test_a_late_result_only_reaches_the_draft_it_belongs_to(self):
        p = self.open_chat()
        self.complete("첫 대화", "답")
        key = p.key
        with patch.object(p.preparer, "start") as start:
            p.attach(["C:/a/slow.png", "C:/a/bad.pdf", "C:/a/gone.png"])
        slow, bad, gone = (call.args[0] for call in start.call_args_list)
        p.detach(gone)
        p.editor.setPlainText("보내기")
        p.submit()
        self.assertEqual((p.client.busy, p.status), (False, "attach_busy"))
        p.new_chat()
        for item, result in ((slow, File("slow.png", "eA==", "image/png")), (bad, "오류"), (gone, "오류")):
            p.preparer.done.emit(item, result)
        self.assertTrue(p.notice.isHidden())
        p.select(key)
        self.assertEqual(p.notice.text(), "bad.pdf: 오류")
        self.assertEqual(p.files, [slow])
        self.assertTrue(slow.file)

    def test_problems_with_a_file_are_told_beside_its_name(self):
        p = self.open_chat()
        self.attach("C:/a/" + "아주긴이름" * 20 + ".pdf", error="문서를 읽을 수 없습니다.")
        self.assertEqual(p.files, [])
        self.assertIn(p.ui("문서를 읽을 수 없습니다."), p.notice.text())
        self.assertLess(len(p.notice.text()), 60)
        with patch.object(p.preparer, "start"):
            p.attach([f"C:/a/{n}.png" for n in range(9)])
        many = p.ui("파일은 한 번에 5개까지 첨부할 수 있습니다.")
        items = list(p.files)
        for item, result in zip(
            items, (File("0", "x", warning=CUT), "오류", "오류", "다른 오류"), strict=False
        ):
            p.preparer.done.emit(item, result)
        told = [many, "0.png: " + p.ui(CUT), "1.png, 2.png: 오류", "3.png: 다른 오류"]
        self.assertEqual(p.notice.text().split("\n"), told)
        self.assertEqual((p.files, p.status), ([items[0], items[4]], ""))
        self.w.set_language("en")
        self.assertIn(p.ui(CUT), p.notice.text())
        p.detach(items[4])
        self.assertTrue(p.notice.isHidden())
        # The next step of a running task doesn't hide it.
        self.start("작업")
        self.attach("C:/a/scan.pdf", error="오류")
        p.client.progress.emit("iphone_screen")
        self.assertEqual(p.notice.text(), "scan.pdf: 오류")

    def test_many_problems_leave_room_for_the_chat(self):
        p = self.open_chat()
        self.complete("질문", "답")
        p.problems = [(f"{n}.bin", f"이유 {n}") for n in range(4)]
        self.w.resize(self.w.width(), 442)
        self.app.processEvents()
        self.assertEqual(p.notice.text(), "3.bin: 이유 3")
        self.assertIn("0.bin: 이유 0", p.notice.toolTip())
        self.w.resize(self.w.width(), 700)
        self.app.processEvents()
        self.assertEqual(len(p.notice.text().split("\n")), 4)
        self.assertEqual(p.notice.toolTip(), "")

    def test_a_new_chat_drops_unsent_files_and_old_errors_stay_solved(self):
        p = self.open_chat()
        p.set_status("options")
        with patch.object(p.preparer, "start"):
            p.attach(["C:/a/slow.pdf"])
        (slow,) = p.files
        p.editor.setPlainText("보내기")
        p.submit()
        self.assertEqual(p.status, "attach_busy")
        p.preparer.done.emit(slow, File("slow.pdf", "x"))
        self.assertEqual((p.status, p.notice.isHidden()), ("", True))
        p.new_chat()
        self.assertTrue(slow.gone)

    def test_a_removed_file_never_holds_up_the_next_one(self):
        preparer, reading, stopped = Preparer(None), threading.Event(), threading.Event()
        slow, picture, late = Attached("slow.pdf"), Attached("1.png"), Attached("2.png")
        found = []
        preparer.done.connect(lambda item, result: found.append((item, result)))

        def prepare(name, started):
            if name == "slow.pdf":
                started(stopped.set)
                reading.set()
                stopped.wait(10)
            return File(name, "x")

        def wait(count):
            end = time.monotonic() + 10
            while len(found) < count and time.monotonic() < end:
                self.app.processEvents()
                time.sleep(0.002)

        with (
            patch("iphonedesk.ui.chat_files.load", side_effect=lambda source: source),
            patch("iphonedesk.ui.chat_files.prepare", side_effect=prepare),
        ):
            preparer.start(slow, "slow.pdf")
            self.assertTrue(reading.wait(10))
            preparer.start(picture, "1.png")
            slow.discard()
            wait(2)
            self.assertCountEqual([item for item, _ in found], [slow, picture])
            preparer.close()
            preparer.start(late, "2.png")
            time.sleep(0.05)
            self.app.processEvents()
        self.assertEqual(len(found), 2)
        preparer.lock.release()

    def test_attachments_never_widen_a_narrow_chat(self):
        p = self.open_chat()
        p.setFixedWidth(254)
        thumb = QImage(8, 8, QImage.Format.Format_RGB32)
        pictures = [Attached(f"{n}.png", File("", "", "image/png", thumb=thumb)) for n in range(5)]
        for files in (pictures, [Attached("quarterly_revenue_and_expense_forecast_final_v12.docx")]):
            p.bubble("user", "비교해 줘 " * 9, files)
            p.bubble("assistant", "줄\n" * 60)  # The scroll bar takes some of the width.
            for _ in range(4):
                self.app.processEvents()
            self.assertTrue(p.scroll.verticalScrollBar().isVisible())
            self.assertLessEqual(p.scroll.widget().width(), p.scroll.viewport().width())

    def test_tab_scrolls_to_the_next_link(self):
        p = self.open_chat()
        p.bubble("assistant", "[가](https://e.com/1)\n\n" + "줄\n\n" * 80 + "[나](https://e.com/2)")
        for _ in range(4):
            self.app.processEvents()
        bar, reply = p.scroll.verticalScrollBar(), p.scroll.findChildren(Bubble)[-1]
        bar.setValue(0)
        reply.setFocus()
        QTest.keyClick(reply, Qt.Key.Key_Tab)
        QTest.keyClick(reply, Qt.Key.Key_Tab)
        self.assertEqual(reply.textCursor().charFormat().anchorHref(), "https://e.com/2")
        self.assertGreater(bar.value(), bar.maximum() - 60)

    def test_too_much_text_or_an_ai_without_attachments_keeps_the_message(self):
        p = self.open_chat()
        self.attach("C:/a/1.txt")
        p.editor.setPlainText("보내기")
        with patch("iphonedesk.ui.chat.fits", return_value=False):
            p.submit()
        self.assertEqual((p.status, p.client.busy, len(p.files)), ("attach_long", False, 1))
        p.client.can_attach = False
        p.submit()
        self.assertEqual((p.status, p.client.busy, len(p.files)), ("attach_off", False, 1))
        p.sync_send()
        self.assertFalse(p.attach_btn.isVisible())
        p.attach(["C:/a/2.txt"])
        self.assertEqual(len(p.files), 1)

    def test_a_paste_or_drop_attaches_files_and_never_moves_them(self):
        p = self.open_chat()
        files, text = QMimeData(), QMimeData()
        files.setUrls([QUrl.fromLocalFile("C:/a/1.png")])
        text.setText("글")
        both = Qt.DropAction.CopyAction | Qt.DropAction.MoveAction
        buttons = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier
        with patch.object(p, "attach") as attach:
            p.editor.insertFromMimeData(files)
            p.editor.insertFromMimeData(text)
            self.assertEqual(p.editor.toPlainText(), "글")
            attach.assert_called_once_with(["C:/a/1.png"])
        enter = QDragEnterEvent(QPoint(5, 5), both, files, *buttons)
        p.editor.dragEnterEvent(enter)
        self.assertFalse(enter.isAccepted())  # The panel takes it instead.
        p.dragEnterEvent(enter)
        self.assertTrue(p.box.property("drop"))
        drop = QDropEvent(QPointF(5, 5), both, files, *buttons)
        with patch.object(p.preparer, "start"):
            p.dropEvent(drop)
        self.assertEqual(drop.dropAction(), Qt.DropAction.CopyAction)
        self.assertEqual(([item.name for item in p.files], p.box.property("drop")), (["1.png"], False))
        p.toggle_list()
        refused = QDragEnterEvent(QPoint(5, 5), both, files, *buttons)
        p.dragEnterEvent(refused)
        self.assertFalse(refused.isAccepted())

    def test_removing_an_attachment_by_keyboard_never_types_on_the_iphone(self):
        self.live()
        p = self.open_chat()
        self.attach("C:/a/1.png", "C:/a/2.png")
        remove = p.strip.findChildren(QPushButton)[0]
        self.assertIn("1.png", remove.accessibleName())
        remove.setFocus()
        QTest.keyClick(remove, Qt.Key.Key_Space)
        self.assertEqual([item.name for item in p.files], ["2.png"])
        self.assertIs(self.w.focusWidget(), p.editor)
        self.w.set_language("en")
        self.assertIn("2.png", p.strip.findChildren(QPushButton)[0].accessibleName())

    def test_every_button_fits_the_narrowest_chat_during_a_task(self):
        p = self.open_chat()
        p.setFixedWidth(254)
        self.start("작업")
        self.attach(*(f"C:/a/{n}.png" for n in range(5)))
        p.editor.setPlainText("다음")
        for _ in range(4):
            self.app.processEvents()
        self.assertTrue(all(button.isVisible() for button in p.tools))
        right = p.send_btn.mapTo(p, p.send_btn.rect().topRight()).x()
        self.assertLess(right, p.width())
        self.assertGreaterEqual(p.attach_btn.x(), p.access_btn.geometry().right())
        self.assertEqual(p.strip.horizontalScrollBar().maximum(), 0)

    def test_plain_text_and_wrapping(self):
        p = self.open_chat()
        answer = "<img src='file:///never'>\n" + "긴 단어와 URL " * 10 + "x" * 350
        self.complete("휴대폰 상태를 확인해 줘", answer)
        bubbles = p.scroll.findChildren(Bubble)
        self.assertEqual(len(bubbles), 2)
        self.assertEqual(bubbles[-1].toPlainText(), answer)
        for b in bubbles:
            self.assertEqual(b.verticalScrollBar().maximum(), 0)
            self.assertLessEqual(b.width(), p.scroll.viewport().width())

    def test_shift_enter_and_phone_shortcuts_do_not_leak(self):
        self.live()
        p = self.open_chat()
        with patch.object(self.engine, "send") as send:
            QTest.keyClick(p.editor, Qt.Key.Key_H, Qt.KeyboardModifier.ControlModifier)
            QTest.keyClick(p.editor, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
            self.assertEqual(p.editor.toPlainText(), "\n")
            self.assertFalse(p.client.busy)
            p.editor.setPlainText("질문")
            QTest.keyClick(p.editor, Qt.Key.Key_Return)
            self.assertTrue(p.client.busy)
            send.assert_not_called()

    def test_selection_stays_copyable_while_an_answer_streams(self):
        self.live()
        p = self.open_chat()
        server = self.start("질문")
        server.notify("item/agentMessage/delta", itemId="a", delta="첫째 줄\n둘째 줄")
        for _ in range(3):
            self.app.processEvents()
        bubble = p.reply
        self.assertTrue(bubble.focusPolicy() & Qt.FocusPolicy.ClickFocus)
        QTest.mouseClick(bubble.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(4, 5))
        self.assertIs(self.w.focusWidget(), bubble)
        cursor = bubble.textCursor()
        cursor.setPosition(0)
        selected = "첫째 줄\n둘째"
        cursor.setPosition(len(selected), QTextCursor.MoveMode.KeepAnchor)
        bubble.setTextCursor(cursor)
        server.notify("item/agentMessage/delta", itemId="a", delta=" 그리고 다음 줄")
        with (
            patch("iphonedesk.ui.chat.QGuiApplication.clipboard") as clipboard,
            patch.object(self.engine, "send") as send,
        ):
            QTest.keyClick(bubble, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
            clipboard.return_value.setText.assert_called_once_with(selected)
            send.assert_not_called()

    def test_sending_follows_the_bottom_even_after_late_layout_and_respects_manual_scroll(self):
        p = self.open_chat()
        self.complete("먼저", "긴 답변입니다.\n" * 50)
        bar = p.scroll.verticalScrollBar()

        def settle():
            for _ in range(6):
                self.app.processEvents()
            self.assertGreater(bar.maximum(), 0)

        settle()
        bar.setValue(0)
        server = self.start("다음 메시지")
        settle()
        self.assertEqual(bar.value(), bar.maximum())
        server.notify("item/agentMessage/delta", itemId="a", delta="추가 내용\n" * 40)
        settle()
        self.assertEqual(bar.value(), bar.maximum())
        bar.setValue(20)
        server.notify("item/agentMessage/delta", itemId="a", delta="나머지 내용\n" * 40)
        settle()
        self.assertEqual(bar.value(), 20)
        server.notify("turn/completed", turn={"id": "turn", "status": "completed"})
        settle()
        self.assertEqual(bar.value(), 20)

    def test_access_menu_has_four_choices_and_old_notices_never_grant_access(self):
        self.live()
        p = self.open_chat()
        saved = {"chatAccessNotice/codex": "control", "chatShareNotice/codex": "control"}
        self.settings.value.side_effect = lambda key, *a, **kw: saved.get(key)
        self.settings.setValue.side_effect = saved.__setitem__
        saved[p._access_key() + "/mode"] = "control"  # An incomplete preference is not consent.
        with patch("iphonedesk.ui.chat.DeskDialog.exec", return_value=QDialog.DialogCode.Accepted) as ask:
            self.complete("질문", "대답")
            self.assertEqual(p.client.access.mode, "off")
            p.authorize("screen")
            p.new_chat()
            self.assertEqual(p.client.access.mode, "screen")
            p.dismiss()
            self.open_chat()
            self.assertIsNone(self.engine.control.permission)
            self.assertEqual(p.access_btn.text(), "화면만 허용")
            self.complete("화면 확인", "대답")
            self.assertEqual(ask.call_count, 1)
            ask.return_value = QDialog.DialogCode.Rejected
            p.authorize("control")
            self.assertEqual(p.client.access.mode, "screen")
            ask.return_value = QDialog.DialogCode.Accepted
            p.authorize("control")
            self.assertEqual(ask.call_count, 3)
            self.assertEqual(p.client.access.mode, "control")
            self.engine.control.activity = ("screen", float("inf"))
            self.w.update_brand()
            self.assertEqual(self.w.brand.text(), "iPhoneDesk")
            self.assertNotIn("background", self.w.brand.styleSheet())
            self.assertTrue(self.w.ai_dot.isVisible())
            self.assertIn("조작", self.w.ai_btn.toolTip())
            self.w.media_ui.update()
            self.assertEqual(self.w.windowTitle(), "iPhoneDesk")
            menu = self.w.make_menu()
            controls = self.w.settings_actions()
            self.addCleanup(controls.deleteLater)
            mcp = next(a for a in controls.actions() if "MCP" in a.text())
            self.assertFalse(mcp.isEnabled() or mcp.isChecked())
            self.assertEqual(menu.actions()[0].text(), "AI 대화에서 iPhone 접근 끄기")
            menu.actions()[0].trigger()
            self.assertFalse(self.w.ai_dot.isVisible())
            p.authorize("control")
            self.assertEqual(ask.call_count, 3)
            p.select(None, provider="claude")
            self.assertEqual(p.client.access.mode, "off")
            p.authorize("screen")
            self.assertEqual(ask.call_count, 4)
            with patch.object(QMenu, "popup", autospec=True):
                p.access_btn.click()
            actions = p.findChildren(QMenu)[-1].actions()
            self.assertEqual(
                [a.text() for a in actions],
                [
                    "iPhone 접근 꺼짐",
                    "화면만 허용",
                    "화면과 조작 허용 · 입력 전 확인",
                    "전체 허용 · 묻지 않음",
                ],
            )
            self.assertEqual([a.isChecked() for a in actions], [False, True, False, False])
            p.choose_provider("codex")
            actions[0].trigger()  # A menu left over from Claude cannot change Codex.
            self.assertEqual(p.access_btn.text(), "화면과 조작 허용")
            self.complete("확인", "대답")
            self.assertEqual(p.client.access.mode, "control")
            self.assertEqual(ask.call_count, 4)

    def test_saved_mode_survives_restart_reconnect_and_downgrade_only_for_the_same_phone(self):
        settings = self.base / "access.ini"
        self.w.settings = QSettings(str(settings), QSettings.Format.IniFormat)
        self.live()
        p = self.open_chat()
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted) as ask:
            p.authorize("control")
            p.shutdown()
            self.w.settings = QSettings(str(settings), QSettings.Format.IniFormat)
            self.w.status("pause", "")
            self.live("b" * 64)
            self.open_chat()
            self.complete("다른 기기", "대답")
            self.assertEqual(p.client.access.mode, "off")
            self.w.status("pause", "")
            self.live()
            p.sync_access()
            self.assertEqual(p.access_btn.text(), "화면과 조작 허용")
            self.assertIsNone(self.engine.control.permission)
            self.complete("같은 기기", "대답")
            self.assertEqual(p.client.access.mode, "control")
            p.authorize("screen")
            p.dismiss()
            self.open_chat()
            self.complete("다시 열기", "대답")
            self.assertEqual(p.client.access.mode, "screen")
            self.assertFalse(self.engine.control.permission.control)
            p.authorize("off")
            p.shutdown()
            self.w.settings = QSettings(str(settings), QSettings.Format.IniFormat)
            self.open_chat()
            self.complete("다시 시작", "대답")
            self.assertEqual(p.client.access.mode, "off")
            self.assertEqual(p.access_btn.text(), "iPhone 접근 꺼짐")
            ask.assert_called_once()

    def test_full_access_needs_its_own_consent_once_and_is_remembered(self):
        settings = self.base / "access.ini"
        self.w.settings = QSettings(str(settings), QSettings.Format.IniFormat)
        self.live()
        p = self.open_chat()
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted) as ask:
            p.authorize("control")
            key = p._access_key()
            self.w.settings.setValue(key + "/mode", "full")  # Consent to control is not enough.
            p.stop()
            self.assertEqual(p.access_btn.text(), "iPhone 접근 꺼짐")
            ask.return_value = QDialog.DialogCode.Rejected
            p.authorize("full")
            self.assertEqual(p.client.access.choice, "off")
            ask.return_value = QDialog.DialogCode.Accepted
            p.authorize("full")
            self.assertEqual(ask.call_count, 3)
            self.assertEqual(p.access_btn.text(), "전체 허용")
            self.assertIn("전체 허용", self.w.ai_btn.toolTip())
            p.new_chat()
            self.assertEqual(p.client.access.choice, "full")
            p.shutdown()
            self.w.settings = QSettings(str(settings), QSettings.Format.IniFormat)
            self.open_chat()
            server = self.start("다시 시작")
            self.assertEqual(p.client.access.choice, "full")
            self.assertIn("access: control", server.sent[-1]["params"]["input"][0]["text"])
            for choice in ("control", "screen", "full"):
                p.authorize(choice)
                self.assertEqual(p.client.access.choice, choice)
            self.assertEqual(ask.call_count, 3)

    def test_full_access_types_without_opening_a_review(self):
        self.live()
        p = self.open_chat()
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            p.authorize("full")
        server = self.start("입력")
        c = self.engine.control
        c.observe(frame(), False, c.mirror.cover.revision)
        c.view = View("a" * 32, c.epoch, c.revision, 0, 240, 480, time.monotonic() + 45)
        with (
            patch.object(p.client.access, "_run") as run,
            patch.object(self.engine, "loop", NS(is_running=lambda: True)),
        ):
            server.tool(tool="iphone_type", arguments={"view": c.view.token, "text": "문구"})
        run.assert_called_once()
        self.assertIsNone(p.input_review)
        self.assertTrue(p.client.busy)

    def test_access_save_failure_warns_and_off_still_cancels_the_current_grant(self):
        self.live()
        p = self.open_chat()
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            p.authorize("control")
        self.settings.status.return_value = QSettings.Status.AccessError
        with patch.object(self.w, "toast") as toast:
            p.authorize("off")
            toast.assert_called_once()
        self.assertIsNone(self.engine.control.permission)
        self.assertEqual(p.client.access.mode, "off")

    def test_saved_mode_renews_on_send_and_resume_but_never_from_poll_or_over_another_tool(self):
        self.w.settings = QSettings(str(self.base / "access.ini"), QSettings.Format.IniFormat)
        self.live()
        p = self.open_chat()
        control = self.engine.control
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted) as ask:
            p.authorize("control")
            old = control.permission
            control.deadline = time.monotonic() + 3
            self.complete("첫 요청", "대답")
            self.assertIsNot(control.permission, old)
            self.assertGreater(control.deadline, time.monotonic() + 240)
            control.deadline = 0
            p.poll.timeout.emit()
            self.assertIsNone(control.permission)
            self.assertEqual(p.access_btn.text(), "화면과 조작 허용")
            self.assertFalse(self.w.ai_dot.isVisible())
            server = self.start("두 번째 요청")
            self.assertEqual(p.client.access.mode, "control")
            self.assertIn("access: control", server.sent[-1]["params"]["input"][0]["text"])
            p.pause()
            self.assertIsNone(control.permission)
            p.resume()
            self.assertEqual(p.client.access.mode, "control")
            p.stop()
            self.assertIsNone(control.permission)
            self.engine.view_only = True
            self.complete("보기 전용", "대답")
            self.assertIsNone(control.permission)
            self.engine.view_only = False
            with patch("iphonedesk.commands.control.local_pipe.Listener") as listener:
                listener.return_value.stop.is_set.return_value = False
                self.assertTrue(control.enable())
                p.editor.setPlainText("다른 도구가 실행 중")
                p.submit()
                self.assertEqual(p.status, "busy")
                self.assertFalse(p.client.busy)
                self.assertIs(control.listener, listener.return_value)
                self.assertEqual(p.editor.toPlainText(), "다른 도구가 실행 중")
                control.disable()
            ask.assert_called_once()

    def test_switching_providers_never_transfers_messages_drafts_or_grants(self):
        self.live()
        p = self.open_chat()
        self.complete("Codex private", "secret reply")
        key = p.key
        p.editor.setPlainText("private draft")
        options = Options("codex", "vision", "high", True)
        p.configure(options)
        with patch("iphonedesk.ui.chat.DeskDialog.exec", return_value=QDialog.DialogCode.Accepted):
            p.authorize("control")
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Rejected):
            p.choose_provider("claude")
        self.assertEqual((p.key, p.client.provider), (key, "codex"))
        with patch.object(DeskDialog, "exec", return_value=DeskDialog.OTHER):
            p.choose_provider("claude")
        self.assertIsInstance(p.client, ClaudeChat)
        self.assertIsNone(self.engine.control.permission)
        self.assertEqual(p.client.options, Options("claude"))
        self.assertEqual(p.records, [])
        self.assertEqual(p.editor.toPlainText(), "")
        p.editor.setPlainText("Claude draft")
        p.select(key)
        self.assertEqual(p.client.options, options)
        self.assertEqual(p.editor.toPlainText(), "private draft")
        self.assertEqual(p.client.access.mode, "off")
        self.assertEqual(p.records, [("user", "Codex private"), ("assistant", "secret reply")])
        with patch.object(DeskDialog, "exec", return_value=DeskDialog.OTHER):
            p.choose_provider("claude")
        self.assertEqual(p.editor.toPlainText(), "Claude draft")
        p.configure(Options("claude", "opus", "low", True))
        p.new_chat()
        self.assertEqual(p.client.options, Options("claude", "opus", "low", True))

    def test_a_chat_can_continue_with_another_provider_after_the_user_agrees(self):
        self.live()
        p = self.open_chat()
        self.complete("동굴 몇 칸?", "50칸입니다.")
        key, title = p.key, p.title
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            p.authorize("control")
        p.editor.setPlainText("쓰는 중")
        shown, told = [], []

        def new_chat(dialog):
            told.extend(label.text() for label in dialog.findChildren(QLabel))
            next(b for b in dialog.findChildren(QPushButton) if b.text() == "새 대화").click()
            return dialog.result()

        with patch.object(DeskDialog, "exec", new_chat):
            p.choose_provider("claude")
        self.assertEqual((p.key, p.records, p.client.provider), (None, [], "claude"))
        p.select(key)
        with patch.object(DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            p.authorize("control")

        def accept(dialog):
            shown.extend(
                [dialog.windowTitle(), *(b.text() for b in dialog.findChildren(QPushButton) if b.text())]
            )
            return QDialog.DialogCode.Accepted

        with patch.object(DeskDialog, "exec", accept):
            p.choose_provider("claude")
        self.assertEqual(shown, ["Claude Code에서 이어 갈까요?", "취소", "새 대화", "이어 가기"])
        self.assertIn("이어 가면 이 대화의 최근 메시지와 답변이 Claude Code에 전송됩니다.", told)
        self.assertTrue(any("PC 파일은 보내지 않고, 첨부 파일은 이름만 보냅니다" in text for text in told))
        self.assertIsInstance(p.client, ClaudeChat)
        self.assertEqual((p.key, p.title, p.editor.toPlainText()), (key, title, "쓰는 중"))
        self.assertEqual(p.records, [("user", "동굴 몇 칸?"), ("assistant", "50칸입니다.")])
        self.assertEqual(p.db.get(key).options.provider, "claude")
        # The other AI starts without access. It gets the record only with the next message.
        self.assertIsNone(self.engine.control.permission)
        self.assertEqual(p.client.access.mode, "off")
        self.assertIsNone(p.client.process)
        with patch.object(p.client, "ask") as ask:
            p.send_btn.click()
        self.assertEqual(ask.call_args.args, ("쓰는 중", p.records))

    def test_model_and_effort_chosen_during_a_task_apply_to_the_next_one(self):
        values = self.remember()
        p = self.open_chat()
        controls = p.settings
        server = self.start("작업")
        self.assertFalse(controls.isEnabled())  # Without a model list there is nothing to choose.
        self.finish(server, "답")
        controls._stop_probe()
        model = Model("Astra", ("low", "high"), True, id="vision", default="low")
        controls.catalogs["codex"] = {"": model, "vision": model}
        controls.update_labels()
        server = self.start("다음 작업")
        self.assertTrue(controls.isEnabled())
        self.assertFalse(p.provider_btn.isEnabled())
        with patch.object(QMenu, "popup"):
            controls.popup("effort")
        texts = [action.text() for action in controls.menu.actions()]
        self.assertIn("지금 작업이 끝나면 적용됩니다.", texts)
        self.assertNotIn("모델 목록 새로 고침", texts)
        next(a for a in controls.menu.actions() if a.text() == "High").trigger()
        self.assertEqual(controls.effort.text(), "High")
        self.assertEqual(p.client.options, Options())
        self.assertTrue(p.client.busy and not server.closed)
        values["chatRunning"] = "queue"
        self.enter("대기 중인 작업")
        self.finish(server, "답")
        self.assertIs(p.client.process, server)
        server.respond({"config": {}, "origins": {}})
        params = server.sent[-1]["params"]
        self.assertIn("대기 중인 작업", params["input"][0]["text"])
        self.assertEqual((params["model"], params["effort"]), ("vision", "high"))
        self.assertIsNone(p.planned)
        self.assertEqual(p.db.get(p.key).options, Options(effort="high"))
        # Going back to the running choice leaves nothing to apply.
        server.respond({"turn": {"id": "turn"}})
        p.configure(Options(effort="low"))
        p.configure(Options(effort="high"))
        self.assertIsNone(p.planned)
        # Stopping applies the choice too.
        p.configure(Options(effort="low"))
        p.stop()
        self.assertEqual((p.client.options, p.status), (Options(effort="low"), "stopped"))
        # A saved choice that the model no longer has never blocks the running task, only the next one.
        p.configure(Options())
        server = self.start("또")
        p.configure(Options(effort="ultra"))
        p.editor.setPlainText("고칠 내용")
        self.assertTrue(p.send_btn.isEnabled())
        self.finish(server, "답")
        self.assertEqual((p.status, p.send_btn.isEnabled()), ("options", False))
        p.configure(Options())
        self.start("또")
        p.configure(Options(effort="high"))
        # A storage error stays visible, even though the task itself ended well.
        with patch.object(p.db, "configure", side_effect=sqlite3.OperationalError):
            self.finish(p.client.process, "답")
        self.assertEqual((p.status, p.pages.isEnabled()), ("storage", False))

    def test_fast_can_be_turned_back_on_during_a_task(self):
        p = self.open_chat()
        controls = p.settings
        p.choose_provider("claude")
        controls._stop_probe()
        controls.catalogs["claude"] = {"": Model("Opus", ("low",), check_fast=True)}
        fast = Options("claude", fast=True)
        p.configure(fast)
        with patch.object(p.client, "busy", True):
            p.configure(Options("claude"))
            self.assertFalse(controls.fast.isHidden())
            with patch.object(QMenu, "popup"):
                controls.popup("fast")
            again = next(a for a in controls.menu.actions() if a.text() == "Fast")
            self.assertTrue(again.isEnabled())
            again.trigger()
        self.assertIsNone(p.planned)
        self.assertEqual(p.client.options, fast)

    def test_empty_chat_restores_provider_model_effort_and_fast_before_first_send(self):
        p = self.open_chat()
        codex = Options("codex", "vision", "high", True)
        claude = Options("claude", "vision", "low")
        p.configure(codex)
        p.choose_provider("claude")
        p.configure(claude)
        p.shutdown()
        self.open_chat()
        self.assertEqual(p.client.options, claude)
        self.assertTrue(p.settings.effort.isVisible())
        self.assertEqual(p.settings.effort.text(), "Low")
        p.choose_provider("codex")
        self.assertEqual(p.client.options, codex)
        self.assertTrue(p.settings.fast.isVisible() and p.settings.fast.property("active"))
        self.assertEqual(p.settings.effort.text(), "High")
        self.assertIsNone(p.client.process)
        self.assertEqual(p.db.list_sessions(), [])
        p.shutdown()
        self.open_chat()
        self.assertEqual(p.client.options, codex)
        self.assertEqual(p.client.access.mode, "off")

    def test_old_chat_options_do_not_overwrite_the_next_chat_defaults(self):
        p = self.open_chat()
        old = Options("codex", "vision", "low")
        key = p.db.create("First chat", old)
        new = Options("codex", "vision", "high", True)
        p.configure(new)
        p.select(key)
        self.assertEqual(p.client.options, old)
        p.new_chat()
        self.assertEqual(p.client.options, new)
        self.assertEqual(p.db.get(key).options, old)

    def test_detection_uses_only_installed_cli_for_blank_chat_and_never_sends_a_prompt(self):
        p = self.open_chat()
        s = p.settings
        self.assertTrue(s.fast.isHidden() and s.effort.isHidden())
        s._found(s.generation, ("claude",), True)
        self.assertEqual(p.client.provider, "claude")
        self.assertIsNone(p.client.process)
        self.assertEqual(s.probe.options, Options("claude"))
        self.assertEqual(s.probe.access.mode, "off")
        server = s.probe.process
        self.claude_models(server, reason="sdk_opt_in_required")
        self.assertTrue(server.closed)
        self.assertFalse(any(m["type"] == "user" for m in server.sent))
        self.assertFalse(s.effort.isHidden())
        self.assertTrue(s.fast.isHidden())
        self.assertEqual(s.model.text(), "Opus")
        self.assertEqual(p.db.list_sessions(), [])
        with patch.object(QMenu, "popup"):
            s.popup("provider")
            first, second = s.menu.actions()[:2]
            self.assertFalse(first.isEnabled())
            self.assertIn("설치되지 않음", first.text())
            self.assertTrue(second.isEnabled() and second.isChecked())
            s.menu.close()
            s.popup("model")
            check = next(a for a in s.menu.actions() if a.text() == "Fast 지원 확인")
            s.menu.close()
            check.trigger()
        self.assertTrue(s.probe.options.fast)
        self.assertFalse(p.client.options.fast)
        self.claude_models(s.probe.process, state="on")
        self.assertTrue(s.fast.isVisible())
        self.assertFalse(s.fast.property("active"))
        self.assertEqual(p.status, "fast_ready")
        self.assertFalse(p.client.options.fast)
        s._model("sonnet")
        self.assertTrue(s.fast.isHidden() and s.effort.isHidden())
        self.assertEqual(p.status, "")

    @staticmethod
    def claude_models(server, *, reason=None, state="off"):
        info = {
            "current_permission_mode": "dontAsk",
            "fast_mode_state": state,
            "fast_mode_disabled_reason": reason,
            "models": [
                {
                    "value": "default",
                    "resolvedModel": "vision",
                    "supportsFastMode": True,
                    "supportedEffortLevels": ["high"],
                },
                {"value": "opus", "displayName": "Opus", "resolvedModel": "vision", "supportsFastMode": True},
                {"value": "sonnet", "displayName": "Sonnet"},
            ],
        }
        server.message.emit(
            {
                "type": "control_response",
                "response": {"subtype": "success", "request_id": "init", "response": info},
            }
        )

    def test_scan_never_moves_a_draft_or_existing_chat_to_another_provider(self):
        p = self.open_chat()
        s = p.settings
        p.editor.setPlainText("Draft for Codex")
        s._found(s.generation, ("claude",), True)
        self.assertEqual(p.client.provider, "codex")
        self.assertEqual(p.status, "missing")
        self.assertFalse(p.send_btn.isEnabled())
        p.submit()
        self.assertEqual(p.editor.toPlainText(), "Draft for Codex")
        self.assertIsNone(p.client.process)
        s._found(s.generation, ("codex", "claude"), True)
        self.assertTrue(p.send_btn.isEnabled())
        probe = s.probe.process
        self.complete("Codex only", "A private answer")
        self.assertTrue(probe.closed)
        key = p.key
        s._found(s.generation, ("claude",), True)
        self.assertEqual(p.key, key)
        self.assertEqual(p.client.provider, "codex")
        self.assertEqual(p.records[-1], ("assistant", "A private answer"))
        p.new_chat()
        self.assertEqual(p.client.provider, "claude")
        self.assertEqual(p.records, [])

    def test_no_installation_and_late_scan_after_close(self):
        p = self.open_chat()
        s = p.settings
        s._found(s.generation, (), True)
        p.editor.setPlainText("unsent")
        self.assertEqual(p.status, "no_cli")
        self.assertFalse(p.send_btn.isEnabled())
        self.assertIsNone(s.probe)
        generation = s.generation
        p.dismiss()
        s._found(generation, ("codex",), True)
        self.assertIsNone(s.installed)
        self.assertIsNone(s.probe)

    def test_saved_unavailable_choices_require_explicit_reset_without_losing_draft(self):
        p = self.open_chat()
        p.choose_provider("claude")
        saved = Options("claude", "opus", "high", True)
        key = p.db.create("Previous chat", saved)
        p.db.configure(key, saved)
        p.select(key)
        p.editor.setPlainText("Keep this draft")
        s = p.settings
        s._found(s.generation, ("claude",), False)
        self.assertFalse(s.probe.options.fast)
        self.claude_models(s.probe.process, reason="extra_usage_disabled")
        self.assertTrue(s.fast.isHidden())
        self.assertTrue(s.effort.isHidden())
        self.assertEqual(p.status, "options")
        self.assertFalse(p.send_btn.isEnabled())
        p.submit()
        self.assertIsNone(p.client.process)
        self.assertEqual(p.db.get(key).options, saved)
        with patch.object(QMenu, "popup"):
            s.popup("model")
            reset = next(a for a in s.menu.actions() if a.text() == "모델 설정 초기화")
            reset.trigger()
        self.assertEqual(p.client.options, Options("claude"))
        self.assertEqual(p.db.get(key).options, Options("claude"))
        self.assertEqual(p.editor.toPlainText(), "Keep this draft")
        self.assertTrue(p.send_btn.isEnabled())
        self.assertFalse(p.status)
        s._model("opus")
        self.assertEqual(p.client.options, Options("claude", "opus"))
        self.assertTrue(p.send_btn.isEnabled())

    def test_closing_chat_cancels_pending_fast_check_and_keeps_speed_off(self):
        p = self.open_chat()
        s = p.settings
        s._found(s.generation, ("claude",), True)
        self.claude_models(s.probe.process, reason="sdk_opt_in_required")
        s._discover(check_fast=True)
        server = s.probe.process
        p.dismiss()
        self.assertTrue(server.closed)
        self.claude_models(server, state="on")
        self.assertIsNone(s.probe)
        self.assertFalse(s.catalogs)
        self.assertFalse(p.client.options.fast)
        self.assertFalse(any(m["type"] == "user" for m in server.sent))

    def test_provider_switch_cancels_discovery_and_ignores_previous_result(self):
        p = self.open_chat()
        s = p.settings
        s._found(s.generation, ("codex", "claude"), True)
        old = s.probe.process
        p.choose_provider("claude")
        self.assertTrue(old.closed)
        old.respond({})
        self.assertEqual(s.probe.provider, "claude")
        self.claude_models(s.probe.process, reason="free")
        self.assertEqual(set(s.catalogs), {"claude"})
        self.assertFalse(s.selected.check_fast or s.selected.fast)
        self.assertTrue(s.fast.isHidden())
        self.assertTrue(s.effort.isVisible())
        p.choose_provider("codex")
        server = s.probe.process
        server.respond({})
        server.respond({"requiresOpenaiAuth": False})
        server.respond({**isolated(), "model": "vision"})
        server.respond(
            {
                "data": [
                    {
                        "model": "vision",
                        "displayName": "Vision",
                        "serviceTiers": [{"id": "priority"}],
                        "supportedReasoningEfforts": [{"reasoningEffort": "low"}],
                    },
                    {"model": "other", "serviceTiers": None, "supportedReasoningEfforts": None},
                ]
            }
        )
        self.assertEqual(s.model.text(), "Vision")
        self.assertTrue(s.fast.isVisible() and s.effort.isVisible())
        self.assertFalse(any(m.get("method") == "turn/start" for m in server.sent))
        s._model("other")
        self.assertTrue(s.fast.isHidden() and s.effort.isHidden())

    def test_model_controls_are_dynamic_and_fast_is_opt_in(self):
        p = self.open_chat()
        controls = p.settings
        p.choose_provider("claude")
        controls.catalogs["claude"] = {
            "": Model("new", ("high",), True),
            "opus": Model("opus-5", ("low", "max"), True),
            "sonnet": Model("sonnet-5", ("medium",)),
        }
        controls._model("opus")
        p.configure(Options("claude", "opus", "max", True))
        self.assertEqual(controls.effort.text(), "Max")
        self.assertTrue(controls.fast.property("active"))
        controls._model("sonnet")
        self.assertEqual(p.client.options, Options("claude", "sonnet"))
        self.assertFalse(controls.fast.property("active"))
        controls._model("opus")
        self.assertEqual(p.client.options, Options("claude", "opus", "max", True))
        self.assertTrue(controls.fast.property("active"))
        p.configure(Options("claude", "opus", "low", False))
        controls._model("sonnet")
        controls._model("opus")
        self.assertEqual(p.client.options, Options("claude", "opus", "low", False))
        self.assertFalse(controls.fast.property("active"))
        p.choose_provider("codex")
        self.start("Wait")
        self.assertFalse(p.provider_btn.isEnabled())
        self.assertFalse(controls.isEnabled())
        p.choose_provider("claude")
        self.assertEqual(p.client.provider, "codex")
