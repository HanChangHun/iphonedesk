"""Exercise the docked and floating chat without real accounts or an iPhone."""

import tempfile
import time
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

from PySide6.QtCore import QEvent, QPoint, QRect, QSettings, Qt
from PySide6.QtGui import QContextMenuEvent, QMouseEvent, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QLabel, QLineEdit, QMenu, QPlainTextEdit

from iphonedesk.chat_options import Model, Options
from iphonedesk.claude import ClaudeChat
from iphonedesk.commands.control import Commands, View
from iphonedesk.ui.chat import WIDTH, Bubble, ChatPanel, Composer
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
        self.assertEqual(p.caption.text(), p.ui("화면 확인 중…"))
        self.assertTrue(p.notice.isHidden())
        self.assertEqual(composer_top(), top)
        p.client.progress.emit("thinking")
        server.notify("item/agentMessage/delta", itemId="text", delta="A reply")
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
            p.choose_provider("claude")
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
        p.choose_provider("claude")
        self.assertEqual(p.editor.toPlainText(), "Claude draft")
        p.configure(Options("claude", "opus", "low", True))
        p.new_chat()
        self.assertEqual(p.client.options, Options("claude", "opus", "low", True))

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
