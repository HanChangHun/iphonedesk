"""Qt media actions are local, visible and bound to the share that opened the menu."""

import time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from PySide6.QtCore import QPoint, QUrl
from PySide6.QtTest import QTest

from iphonedesk.media.capture import PNG_SAVED, REPORT_FAILED, SAVED, WRITE_FAILED
from iphonedesk.media.diagnostics import Options
from iphonedesk.media.session import State
from iphonedesk.ui import media
from iphonedesk.ui.screen import LEFT, RIGHT
from tests.fixtures import InputWindowTestCase, app_screen, video_frame


def item(menu, text):
    return next(action for action in menu.actions() if action.text().split("\t")[0] == text)


class MediaMenuTests(InputWindowTestCase):
    def setUp(self):
        self.captures = Path(self.enterContext(TemporaryDirectory())) / "Captures"
        self.local_folder = self.enterContext(
            patch.object(media, "local_capture_folder", return_value=self.captures)
        )
        super().setUp()
        self.engine.enabled = self.engine.running = True
        self.engine.media_request = Mock()
        self.window.status("live", "Wi-Fi")
        self.view.frame(video_frame())
        self.app.processEvents()
        self.view.grab()
        self.controls = self.window.media_ui
        self.gen = self.engine.generation

    def menu(self):
        menu = self.window.make_menu()
        self.addCleanup(menu.deleteLater)
        return menu

    def test_sidebar_saves_png_adjusts_phone_volume_and_stops_without_closing(self):
        w = self.window
        with patch.object(media, "folder_for", return_value=Path("Pictures")):
            QTest.mouseClick(w.capture_btn, LEFT)
        self.engine.media_request.assert_called_once_with(self.gen, "png", True, Path("Pictures"), Options())
        QTest.mouseClick(w.volume_down_btn, LEFT)
        QTest.mouseClick(w.volume_up_btn, LEFT)
        self.assertEqual(self.events, [("volume_down",), ("volume_up",)])
        QTest.mouseClick(w.stop_btn, LEFT)
        self.assertFalse(self.engine.enabled)
        self.assertFalse(w.closing)
        self.assertTrue(w.sidebar.isVisible())
        self.assertFalse(w.stop_btn.isVisible() or w.stop_divider.isVisible())
        self.assertIsNone(self.view.history)

    def test_sidebar_recording_follows_confirmed_state_and_menu(self):
        w, e = self.window, self.engine
        b = w.record_btn
        self.assertEqual(b.accessibleName(), "iPhone 화면 녹화 시작")
        self.assertFalse(b.autoRepeat())
        initial = b.icon().cacheKey()
        self.controls.toggle_option("touches", True)
        with patch.object(media, "folder_for", return_value=Path("Movies")):
            QTest.mouseClick(b, LEFT)
        e.media_request.assert_called_once_with(
            self.gen, "record", True, Path("Movies"), Options(touches=True)
        )
        self.assertIn("개인 정보", w.message.text())
        # No optimistic toggle on an unsuccessful request or a stale session signal.
        e.media_changed.emit(self.gen - 1, State(recording=True))
        self.assertEqual(b.icon().cacheKey(), initial)
        e.media_changed.emit(self.gen, State(recording=True))
        self.assertNotEqual(b.icon().cacheKey(), initial)
        self.assertEqual(b.accessibleName(), "녹화 중지 및 저장")
        self.assertEqual(b.toolTip(), b.accessibleName())
        self.assertIn("REC", self.controls.badge.text())
        menu = item(self.menu(), "녹화 및 스크린샷").menu()
        item(menu, "녹화 중지 및 저장").trigger()
        e.media_request.assert_called_with(self.gen, "record", False, None, Options(touches=True))
        e.media_changed.emit(self.gen, State())
        w.set_language("en")
        self.assertEqual(b.toolTip(), "Start recording iPhone screen")
        w.hide_sidebar_btn.click()
        e.media_changed.emit(self.gen, State(recording=True))
        w.show_sidebar_btn.click()
        self.assertEqual(b.accessibleName(), "Stop and save recording")
        e.media_request.reset_mock()
        QTest.mouseClick(b, LEFT)
        e.media_request.assert_called_once_with(self.gen, "record", False, None, Options(touches=True))
        w.status("off", "")
        self.assertFalse(b.isEnabled() or b.isVisible())
        self.assertEqual(b.toolTip(), "Start recording iPhone screen")
        self.assertFalse(self.events)

    def test_sidebar_lock_sends_one_press_and_closes_the_editor(self):
        w = self.window
        self.assertFalse(w.lock_btn.autoRepeat())
        self.assertEqual(w.lock_btn.accessibleName(), "iPhone 잠그기")
        w.set_language("en")
        self.assertEqual(w.lock_btn.accessibleName(), "Lock iPhone")
        w.compose()
        self.assertTrue(w.composer.isVisible())
        QTest.mouseClick(w.lock_btn, LEFT)
        self.assertTrue(w.composer.isHidden())
        self.assertEqual(self.events, [("lock",)])

    def test_sidebar_toggles_in_place_without_moving_navigation_or_interrupting_input(self):
        w = self.window
        w.compose()
        w.field.setText("작성 중")
        buttons = (w.bell_btn, w.full_btn, w.home_btn, w.switch_btn, w.text_btn)

        def center(button):
            return button.mapTo(w, button.rect().center())

        for width, height in ((322, 442), (446, 969), (1100, 520)):
            with self.subTest(width=width):
                w.resize(width, height)
                self.app.processEvents()
                window, video = w.geometry(), self.view.geometry()
                positions = [center(b) for b in buttons]
                corner = center(w.hide_sidebar_btn)
                self.assertIs(w.childAt(corner), w.hide_sidebar_btn)
                QTest.mouseClick(w.hide_sidebar_btn, LEFT)
                self.app.processEvents()
                self.assertTrue(w.sidebar.isHidden() and w.show_sidebar_btn.isVisible())
                self.assertIs(w.childAt(corner), w.show_sidebar_btn)
                self.assertEqual(w.geometry(), window)
                self.assertEqual(self.view.width(), width)
                self.assertEqual(self.view.height(), video.height())
                self.assertEqual([center(b) for b in buttons], positions)
                self.assertTrue(w.bottom.isAncestorOf(w.show_sidebar_btn))
                self.assertTrue(self.view.geometry().contains(w.input_bar.geometry()))
                self.assertEqual(w.field.text(), "작성 중")
                self.settings.setValue.assert_called_with("sidebarHidden", True)
                QTest.mouseClick(w.show_sidebar_btn, LEFT)
                self.app.processEvents()
                self.assertTrue(w.sidebar.isVisible() and w.show_sidebar_btn.isHidden())
                self.assertEqual(self.view.geometry(), video)
                self.settings.setValue.assert_called_with("sidebarHidden", False)
        self.assertTrue(w.composer.isVisible() and self.engine.running)
        self.assertFalse(self.events)
        self.engine.media_request.assert_not_called()

    def test_interruption_keeps_only_the_sidebar_opener_in_the_bottom_bar(self):
        w = self.window
        w.hide_sidebar_btn.click()
        self.engine.paused = True
        self.engine.video_changed.emit(self.gen, True)
        self.assertTrue(w.show_sidebar_btn.isVisible())
        self.assertFalse(w.home_btn.isVisible() or w.text_btn.isVisible())
        QTest.mouseClick(w.show_sidebar_btn, LEFT)
        self.assertTrue(w.stop_btn.isVisible() and w.stop_btn.isEnabled())
        self.assertFalse(w.lock_btn.isEnabled() or w.capture_btn.isEnabled())
        w.hide_sidebar_btn.click()
        self.engine.paused = False
        self.engine.video_changed.emit(self.gen, False)
        self.assertTrue(w.show_sidebar_btn.isVisible() and w.home_btn.isVisible())
        self.assertTrue(w.sidebar.isHidden())
        self.assertFalse(self.events)

    def test_sidebar_in_view_only_and_during_video_interruption(self):
        w, e = self.window, self.engine
        e.paused = True
        e.video_changed.emit(self.gen, True)
        self.assertTrue(w.stop_btn.isEnabled() and w.stop_btn.isVisible())
        for b in (w.capture_btn, w.record_btn, w.volume_down_btn, w.volume_up_btn, w.lock_btn):
            self.assertFalse(b.isEnabled())
            b.click()
        e.media_request.assert_not_called()
        self.assertFalse(self.events)
        e.paused = False
        e.video_changed.emit(self.gen, False)
        self.assertTrue(w.capture_btn.isEnabled() and w.volume_up_btn.isEnabled() and w.lock_btn.isEnabled())

        w.status("loading", "USB")
        self.assertTrue(w.sidebar.isVisible())
        self.assertFalse(w.stop_btn.isVisible() or w.capture_btn.isVisible() or w.lock_btn.isVisible())
        self.assertFalse(w.record_btn.isVisible() or w.record_btn.isEnabled())
        e.change(True, "usb", "other", view_only=True)
        e.running = True
        w.status("live", "USB")
        self.app.processEvents()
        self.assertFalse(w.volume_down_btn.isVisible() or w.volume_up_btn.isVisible())
        self.assertFalse(w.lock_btn.isVisible())
        self.assertTrue(w.capture_btn.isVisible() and w.stop_btn.isVisible())
        self.assertTrue(w.record_btn.isVisible() and w.record_btn.isEnabled())
        with patch.object(media, "folder_for", return_value=Path("Pictures")):
            QTest.mouseClick(w.capture_btn, LEFT)
        e.media_request.assert_called_once_with(e.generation, "png", True, Path("Pictures"), Options())

    def test_sidebar_preserves_spacing_and_keeps_toasts_over_the_video(self):
        w = self.window
        buttons = (w.capture_btn, w.record_btn, w.volume_up_btn, w.volume_down_btn, w.lock_btn, w.stop_btn)
        positions = [b.geometry() for b in buttons]
        w.toast(media.PRIVACY)
        for lang, capture, stop in (
            ("ko", "화면 캡처", "화면 공유 종료"),
            ("en", "Screenshot", "Stop sharing"),
        ):
            w.set_language(lang)
            w.resize(322, 442)
            self.app.processEvents()
            self.assertEqual((w.capture_btn.accessibleName(), w.stop_btn.accessibleName()), (capture, stop))
            self.assertEqual(w.width(), 322)
            self.assertEqual(w.height(), 442)
            self.assertEqual(self.view.y(), w.head.height())
            self.assertEqual(self.view.width(), w.bottom.width())
            self.assertEqual(w.sidebar.x(), self.view.geometry().right() + 1)
            self.assertTrue(self.view.geometry().contains(w.message.geometry()))
            self.assertEqual([b.geometry() for b in buttons], positions)
            bottom = 0
            for b in (*buttons, w.ai_btn, w.hide_sidebar_btn):
                self.assertTrue(b.isVisible() and w.sidebar.rect().contains(b.geometry()))
                self.assertGreater(b.y() - bottom, 6)
                bottom = b.geometry().bottom()

    def test_default_recording_and_png_are_explicit_and_independent(self):
        capture = item(self.menu(), "녹화 및 스크린샷").menu()
        self.assertTrue(self.controls.badge.isHidden())
        self.assertFalse(item(capture, "최근 30초 저장").isEnabled())
        self.assertFalse(item(capture, "최근 30초 보관").isChecked())
        self.assertTrue(all(not a.isChecked() for a in item(capture, "진단 옵션").menu().actions()))
        self.engine.media_request.assert_not_called()
        with patch.object(media, "folder_for", side_effect=lambda action: Path(action)):
            item(capture, "화면 녹화 시작").trigger()
            self.engine.media_request.assert_called_with(self.gen, "record", True, Path("record"), Options())
            self.assertIn("개인 정보", self.window.message.text())
            item(capture, "원본 크기 PNG 저장").trigger()
            self.engine.media_request.assert_called_with(self.gen, "png", True, Path("png"), Options())
        self.assertFalse(self.events)

    def test_local_save_shows_one_folder_and_keeps_the_file_when_the_zip_fails(self):
        self.window.resize(322, 442)
        self.app.processEvents()
        self.captures.mkdir()
        video = self.captures / "sample.mp4"
        video.touch()
        self.engine.file_result.emit(SAVED, video)
        self.assertEqual(
            self.window.message.text(), "영상을 저장했습니다.\n⋯ → 저장한 파일 → Captures 폴더 열기"
        )
        self.window.set_language("en")
        self.assertEqual(self.window.message.text(), "Video saved.\n⋯ → Saved files → Open Captures folder")
        self.engine.file_result.emit(REPORT_FAILED, video)
        warning = (
            "Only the video was saved. Check free space for the ZIP.\n⋯ → Saved files → Open Captures folder"
        )
        self.assertEqual(self.window.message.text(), warning)
        self.assertTrue(self.view.geometry().contains(self.window.message.geometry()))
        files = item(self.menu(), "Saved files").menu()
        self.assertEqual([a.text() for a in files.actions()], ["Review last file", "Open Captures folder"])
        with patch.object(media, "QDesktopServices") as desktop:
            item(files, "Review last file").trigger()
            desktop.openUrl.assert_called_once_with(QUrl.fromLocalFile(str(video)))
            item(files, "Open Captures folder").trigger()
            desktop.openUrl.assert_called_with(QUrl.fromLocalFile(str(self.captures)))
        with patch.object(self.window, "closing", True), patch.object(media, "QMessageBox") as dialog:
            self.controls.saved(REPORT_FAILED, video)
            dialog.warning.assert_called_once_with(None, media.APP_NAME, warning)

    def test_local_folder_is_available_without_a_recent_file_and_distinct_from_pictures(self):
        self.window.status("off", "")
        self.assertFalse(any(a.text() == "저장한 파일" for a in self.menu().actions()))
        self.captures.mkdir()
        files = item(self.menu(), "저장한 파일").menu()
        self.assertEqual([a.text() for a in files.actions()], ["Captures 폴더 열기"])
        with patch.object(media, "QDesktopServices") as desktop:
            item(files, "Captures 폴더 열기").trigger()
            desktop.openUrl.assert_called_once_with(QUrl.fromLocalFile(str(self.captures)))
        picture = self.captures.parent / "sample.png"
        self.engine.file_result.emit(PNG_SAVED, picture)
        self.assertEqual(self.window.message.text(), PNG_SAVED)
        self.engine.file_result.emit(WRITE_FAILED, None)
        self.assertEqual(self.window.message.text(), WRITE_FAILED)
        files = item(self.menu(), "저장한 파일").menu()
        self.assertEqual(
            [a.text() for a in files.actions()], ["마지막 파일 확인", "저장 폴더 열기", "Captures 폴더 열기"]
        )
        with patch.object(media, "QDesktopServices") as desktop:
            item(files, "저장 폴더 열기").trigger()
            desktop.openUrl.assert_called_once_with(QUrl.fromLocalFile(str(picture.parent)))
            self.captures.rmdir()
            item(files, "Captures 폴더 열기").trigger()
            self.assertEqual(self.window.message.text(), "저장 위치를 열지 못했습니다.")
            self.assertEqual(desktop.openUrl.call_count, 1)

    def test_only_successful_local_saves_redirect_the_same_media_type_across_shares(self):
        self.captures.mkdir()
        with patch.object(media, "folder_for", side_effect=Path):
            self.engine.file_result.emit(WRITE_FAILED, None)
            self.controls.request(self.gen, "record")
            self.engine.media_request.assert_called_with(self.gen, "record", True, Path("record"), Options())
            self.engine.file_result.emit(PNG_SAVED, self.captures / "sample.png")
            self.assertIn("Captures 폴더 열기", self.window.message.text())
            self.controls.request(self.gen, "replay")
            self.engine.media_request.assert_called_with(self.gen, "replay", True, Path("replay"), Options())
            self.controls.request(self.gen, "save")
            self.engine.media_request.assert_called_with(self.gen, "save", True, None, Options())
            self.engine.file_result.emit(SAVED, self.captures / "sample.mp4")
            self.controls.reset()
            for action in ("record", "replay", "save", "png"):
                self.controls.request(self.gen, action)
                self.engine.media_request.assert_called_with(self.gen, action, True, self.captures, Options())
            self.controls.request(self.gen, "record", False)
            self.engine.media_request.assert_called_with(self.gen, "record", False, None, Options())

    def test_unavailable_local_data_does_not_break_the_menu_or_normal_saves(self):
        self.local_folder.side_effect = RuntimeError("relative LOCALAPPDATA")
        self.engine.file_result.emit(SAVED, self.captures.parent / "sample.mp4")
        self.assertEqual(self.window.message.text(), SAVED)
        files = item(self.menu(), "저장한 파일").menu()
        self.assertEqual([a.text() for a in files.actions()], ["마지막 파일 확인", "저장 폴더 열기"])
        with patch.object(Path, "exists", side_effect=PermissionError):
            item(files, "마지막 파일 확인").trigger()
        self.assertEqual(self.window.message.text(), "저장 위치를 열지 못했습니다.")

    def test_diagnostic_options_are_per_share_and_locked_during_capture(self):
        capture = item(self.menu(), "녹화 및 스크린샷").menu()
        options = item(capture, "진단 옵션").menu()
        for action in options.actions():
            action.trigger()
        self.assertEqual(self.controls.options, Options(True, True, True))
        self.engine.media_changed.emit(self.gen, State(True, True, "on"))
        self.app.processEvents()
        self.assertTrue(self.controls.badge.isVisible())
        for word in ("REC", "30초", "오디오"):
            self.assertIn(word, self.controls.badge.accessibleName())
        self.assertEqual(self.window.windowTitle(), "iPhoneDesk · REC · 30s")
        capture = item(self.menu(), "녹화 및 스크린샷").menu()
        self.assertFalse(item(capture, "진단 옵션").isEnabled())
        item(capture, "녹화 중지 및 저장").trigger()
        self.engine.media_request.assert_called_with(
            self.gen, "record", False, None, Options(True, True, True)
        )
        self.window.status("off", "")
        self.assertEqual(self.controls.options, Options())
        self.assertEqual(self.controls.state, State())
        self.assertTrue(self.controls.badge.isHidden())
        self.assertEqual(self.window.windowTitle(), "iPhoneDesk")

    def test_shortcuts_are_local_and_do_not_override_phone_commands(self):
        shortcuts = {s.key().toString(): s for s in self.window.shortcuts}
        self.assertTrue({"F6", "F7", "F8", "F9", "Ctrl+Up", "Ctrl+Down", "Ctrl+K"} <= shortcuts.keys())
        self.assertFalse({"Ctrl+P", "Ctrl+M", "Ctrl+S", "Ctrl+L", "Ctrl+Shift+Space"} & shortcuts.keys())
        shortcuts["F9"].activated.emit()
        self.engine.media_request.assert_not_called()
        self.engine.media_changed.emit(self.gen, State(buffering=True))
        shortcuts["F9"].activated.emit()
        self.engine.media_request.assert_called_once_with(self.gen, "save", True, None, Options())
        original = self.window.width()
        shortcuts["F7"].activated.emit()
        self.assertLess(self.window.width(), original)
        shortcuts["F8"].activated.emit()
        self.assertGreater(self.window.width(), self.window.minimumWidth())
        self.assertFalse(self.events)

    def test_title_menu_and_right_click_back_are_distinct(self):
        with patch.object(self.window, "menu") as menu:
            QTest.mouseClick(self.window.head, RIGHT, pos=QPoint(16, 22))
            menu.assert_called_once()
            QTest.mouseClick(self.view, RIGHT, pos=self.view.rect_on_screen.center().toPoint())
            menu.assert_called_once()
        self.assertEqual([e[0] for e in self.events], ["gesture"])

    def test_old_menu_closes_on_pause_or_transport_change(self):
        self.window.open_menu = Mock()
        self.engine.paused = True
        self.engine.video_changed.emit(self.gen, True)
        self.window.open_menu.close.assert_called_once()
        self.window.open_menu.reset_mock()
        self.window.status("loading", "Wi-Fi")
        self.window.open_menu.close.assert_called_once()
        self.window.open_menu = None

    def test_toast_does_not_obscure_recording_indicator(self):
        self.window.toast(media.PRIVACY)
        self.controls.changed(self.gen, State(True, True, "on"))
        badge = self.controls.badge
        self.assertLess(
            badge.mapTo(self.window, badge.rect().bottomLeft()).y(), self.window.message.geometry().top()
        )

    def test_hardware_control_is_hidden_in_view_only_and_stale_menu_is_inert(self):
        menu = self.menu()
        controls = item(menu, "iPhone 버튼").menu()
        item(controls, "음량 높이기").trigger()
        self.assertEqual(self.events, [("volume_up",)])
        self.engine.change(True, "usb", "other", view_only=True)
        self.engine.running = True
        self.window.status("live", "USB")
        item(controls, "iPhone 잠그기").trigger()
        item(menu, "iPhone 재생 오디오").trigger()
        item(item(menu, "녹화 및 스크린샷").menu(), "화면 녹화 시작").trigger()
        self.engine.media_changed.emit(self.gen, State(True, True, "on"))
        self.assertFalse(any(a.text() == "iPhone 버튼" for a in self.menu().actions()))
        self.assertEqual(self.events, [("volume_up",)])
        self.engine.media_request.assert_not_called()
        self.assertEqual(self.controls.state, State())

    def test_optional_home_click_and_double_click_never_send_both(self):
        point = QPoint(
            round(self.view.rect_on_screen.center().x()), int(self.view.rect_on_screen.bottom()) - 5
        )
        self.controls.set_home_bar(True)
        QTest.mouseClick(self.view, LEFT, pos=point)
        self.assertTrue(self.view.home_timer.isActive())
        QTest.mouseDClick(self.view, LEFT, pos=point)
        self.assertFalse(self.view.home_timer.isActive())
        self.assertEqual(self.events, [("switcher",)])
        QTest.mouseClick(self.view, LEFT, pos=point)
        self.view.home_timer.stop()
        self.view.click_home()
        self.assertEqual(self.events, [("switcher",), ("home",)])
        QTest.mouseClick(self.view, LEFT, pos=point)
        self.engine.change(False)
        self.view.click_home()
        self.assertEqual(len(self.events), 2)
        self.view.lost()
        self.assertFalse(self.view.home_timer.isActive())

    def test_preview_expires_and_paused_input_cannot_fill_drafts(self):
        e = self.engine
        e.media = NS(gen=self.gen, mirror=NS(cover=app_screen()))
        self.window.pc.setText("a draft")
        e.paused = e.allow_stills = True
        e.video_changed.emit(self.gen, True)
        self.assertFalse(self.window.pc.text())
        self.assertIsNone(self.view.history)
        e.preview = (time.monotonic(), e.media.mirror.cover.revision, video_frame())
        self.window.refresh()
        self.assertTrue(self.view.history)
        self.assertIn("대체 화면", self.controls.badge.text())
        QTest.mouseClick(self.view, LEFT, pos=self.view.rect().center())
        self.window.compose()
        self.window.paste()
        self.assertFalse(self.events)
        self.assertTrue(self.window.composer.isHidden())
        e.preview = (time.monotonic() - 3, e.media.mirror.cover.revision, video_frame())
        self.window.refresh()
        self.assertIsNone(self.view.history)
        self.assertNotIn("대체 화면", self.controls.badge.text())
        e.paused = False
        e.video_changed.emit(self.gen, False)
        self.assertTrue(self.controls.badge.isHidden())

    def test_frozen_replay_can_be_saved_or_discarded_but_no_new_capture(self):
        self.engine.paused = True
        self.engine.media_changed.emit(self.gen, State(buffering=True, frozen=True))
        capture = item(self.menu(), "녹화 및 스크린샷").menu()
        self.assertFalse(item(capture, "원본 크기 PNG 저장").isEnabled())
        self.assertFalse(item(capture, "화면 녹화 시작").isEnabled())
        item(capture, "최근 30초 저장").trigger()
        self.engine.media_request.assert_called_with(self.gen, "save", True, None, Options())
        item(capture, "미저장 기록 지우기").trigger()
        self.engine.media_request.assert_called_with(self.gen, "replay", False, None, Options())

    def test_same_phone_reconnect_is_opt_in_and_can_be_canceled(self):
        self.assertFalse(self.engine.auto_reconnect)
        settings = item(self.menu(), "연결 설정").menu()
        item(settings, "같은 iPhone에 자동 재연결").trigger()
        self.assertTrue(self.engine.auto_reconnect)
        self.settings.setValue.assert_called_with("autoReconnect", True)
        self.engine.retry = 1
        self.controls.reconnect(False)
        self.assertFalse(self.engine.enabled)

    def test_menu_spacing_and_indicators_at_minimum_width_in_both_languages(self):
        self.captures.mkdir()
        self.window.resize(322, 442)
        self.controls.changed(self.gen, State(True, True, "starting"))
        for code in ("en", "ko"):
            self.window.set_language(code)
            self.app.processEvents()
            self.assertLessEqual(self.controls.badge.geometry().right(), self.view.width())
            main = self.menu()
            for menu in [main, *[a.menu() for a in main.actions() if a.menu()]]:
                self.assertLessEqual(menu.sizeHint().width(), 322, menu.title())
            self.assertLessEqual(self.window.close_btn.geometry().right(), 322)
