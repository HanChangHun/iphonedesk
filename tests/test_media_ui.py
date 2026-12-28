"""Qt media actions are local, visible and bound to the share that opened the menu."""

import time
import warnings
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from PySide6.QtCore import QPoint, QSettings, QUrl
from PySide6.QtTest import QTest

from iphonedesk.engine import Engine
from iphonedesk.inputs import InputQueue
from iphonedesk.media.capture import PNG_SAVED, REPORT_FAILED, SAVED, WRITE_FAILED
from iphonedesk.media.diagnostics import Options
from iphonedesk.media.session import State
from iphonedesk.ui import media
from iphonedesk.ui.keyboard import CTRL, SHIFT, K
from iphonedesk.ui.screen import LEFT, RIGHT
from iphonedesk.ui.window import Window
from tests.fixtures import InputWindowTestCase, app_screen, video_frame

DIAGNOSTICS = ("터치와 드래그 표시", "FPS와 디코딩 시간 표시", "진단 ZIP 함께 저장")


def item(menu, text):
    return next(action for action in menu.actions() if action.text().split("\t")[0] == text)


def labels(menu):
    return [a.text() for a in menu.actions() if not a.isSeparator()]


def menu_tree(*menus):
    for menu in menus:
        yield menu
        for action in menu.actions():
            if action.menu() is not None:
                yield from menu_tree(action.menu())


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
        self.sequence = self.enterContext(
            patch.object(media.winclip, "GetClipboardSequenceNumber", return_value=42)
        )
        self.target = (int(self.window.winId()), 42)

    def menu(self):
        menu = self.window.make_menu()
        self.addCleanup(menu.deleteLater)
        return menu

    def settings_menu(self):
        menu = self.window.settings_actions()
        self.addCleanup(menu.deleteLater)
        return menu

    def capture_settings(self):
        return item(self.settings_menu(), self.window.ui("캡처 및 녹화")).menu()

    def test_sidebar_saves_png_adjusts_phone_volume_and_stops_without_closing(self):
        w = self.window
        with patch.object(media, "folder_for", return_value=Path("Pictures")):
            QTest.mouseClick(w.capture_btn, LEFT)
        self.engine.media_request.assert_called_once_with(self.gen, "png", True, Path("Pictures"), Options())
        self.assertNotIn("클립보드", w.capture_btn.toolTip())
        self.sequence.assert_not_called()
        QTest.mouseClick(w.volume_down_btn, LEFT)
        QTest.mouseClick(w.volume_up_btn, LEFT)
        self.assertEqual(self.events, [("volume_down",), ("volume_up",)])
        QTest.mouseClick(w.stop_btn, LEFT)
        self.assertFalse(self.engine.enabled)
        self.assertFalse(w.closing)
        self.assertTrue(w.sidebar.isVisible())
        self.assertFalse(w.stop_btn.isVisible() or w.stop_divider.isVisible())
        self.assertIsNone(self.view.history)

    def test_custom_bottom_buttons_share_sidebar_media_state(self):
        w, e = self.window, self.engine
        w.hide_sidebar_btn.click()
        w.set_bottom_order(("back", "fullscreen", "rotate", "capture", "record"))
        w.resize(322, 442)
        self.app.processEvents()
        self.assertEqual(w.width(), 322)
        capture, record = w.bottom_buttons["capture"], w.bottom_buttons["record"]
        self.assertTrue(w.sidebar.isHidden() and capture.isVisible() and record.isVisible())
        self.controls.set_copy_screenshots(True)
        self.assertIn("클립보드", capture.toolTip())
        e.media_request.assert_not_called()
        QTest.mouseClick(capture, LEFT)
        e.media_request.assert_called_once_with(
            self.gen, "png", True, media.folder_for("png"), Options(), clipboard=self.target
        )
        QTest.mouseClick(record, LEFT)
        e.media_request.assert_called_with(self.gen, "record", True, media.folder_for("record"), Options())
        e.media_changed.emit(self.gen, State(recording=True))
        self.assertEqual(record.icon().cacheKey(), w.record_btn.icon().cacheKey())
        w.set_language("en")
        self.assertEqual(record.accessibleName(), "Stop and save recording")
        self.assertIn("clipboard", capture.toolTip())
        QTest.mouseClick(record, LEFT)
        e.media_request.assert_called_with(self.gen, "record", False, None, Options())
        e.media_request.reset_mock()
        e.paused = True
        e.video_changed.emit(self.gen, True)
        self.assertFalse(capture.isVisible() or record.isEnabled())
        capture.click()
        record.click()
        e.media_request.assert_not_called()
        self.assertFalse(self.events)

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
        item(self.menu(), "녹화 중지 및 저장").trigger()
        e.media_request.assert_called_with(self.gen, "record", False, None, Options(touches=True))
        e.media_changed.emit(self.gen, State())
        w.set_language("en")
        self.assertEqual(b.toolTip(), "Start recording iPhone screen")
        w.hide_sidebar_btn.click()
        e.media_changed.emit(self.gen, State(recording=True))
        self.assertTrue(w.sidebar.isHidden())
        e.media_request.reset_mock()
        item(self.menu(), "Stop and save recording").trigger()
        e.media_request.assert_called_once_with(self.gen, "record", False, None, Options(touches=True))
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

    def test_sleeping_screen_replaces_lock_with_wake_even_while_video_is_paused(self):
        w, e = self.window, self.engine
        cover = app_screen()
        e.inputs = InputQueue(e, NS(cover=cover), self.gen)
        w.resize(322, 442)
        self.app.processEvents()
        slot = w.lock_btn.geometry()
        shortcut = next(s for s in w.shortcuts if s.key().toString() == "Ctrl+Shift+H")
        self.assertFalse(shortcut.autoRepeat() or w.wake_btn.autoRepeat())
        # A keyboard request can recheck a missed backlight update.
        shortcut.activated.emit()
        self.assertEqual(self.events, [("wake",)])
        self.events.clear()
        cover.display({"backlightState": "off"})
        e.paused = True
        e.video_changed.emit(self.gen, True)
        self.app.processEvents()
        self.assertTrue(w.wake_btn.isVisible() and w.wake_btn.isEnabled())
        self.assertFalse(w.lock_btn.isVisible() or w.volume_up_btn.isEnabled())
        self.assertEqual(w.wake_btn.geometry(), slot)
        self.assertEqual(w.wake_btn.accessibleName(), "iPhone 화면 깨우기")
        self.assertEqual(self.controls.badge.text(), w.wake_btn.toolTip())
        self.assertIn("Ctrl+Shift+H", self.controls.badge.text())
        self.assertTrue(self.view.rect().contains(self.controls.badge.geometry()))
        w.set_language("en")
        self.assertEqual(w.wake_btn.accessibleName(), "Wake iPhone")
        self.assertEqual(self.controls.badge.text(), "Wake iPhone  ·  Ctrl+Shift+H")
        self.assertTrue(item(self.menu(), "Wake iPhone").isEnabled())
        w.set_language("ko")
        QTest.mouseClick(w.wake_btn, LEFT)
        self.assertEqual(self.events, [("wake",)])
        w.hide_sidebar_btn.click()
        menu = self.menu()
        self.assertNotIn("입력 및 제어", labels(menu))
        wake = item(menu, "iPhone 화면 깨우기")
        wake.trigger()
        shortcut.activated.emit()
        self.assertEqual(self.events, [("wake",)] * 3)
        # Light can return before the next frame. Only the latter restores input.
        cover.display({"backlightState": "activeOn"})
        w.refresh()
        self.assertTrue(w.wake_btn.isHidden())
        self.assertFalse(w.lock_btn.isEnabled())
        self.assertEqual(self.controls.badge.text(), media.MEDIA_WAIT)
        e.paused = False
        e.video_changed.emit(self.gen, False)
        w.show_sidebar_btn.click()
        self.assertTrue(w.lock_btn.isEnabled() and w.lock_btn.isVisible())
        wake.trigger()
        self.assertEqual(self.events, [("wake",)] * 3)

    def test_active_lock_screen_sends_home_volume_and_lock_as_distinct_controls(self):
        w, e = self.window, self.engine
        cover = app_screen()
        e.inputs = InputQueue(e, NS(cover=cover), self.gen)
        cover.update({"lockScreenVisible": True})
        cover.display({"backlightState": "activeOn"})
        e.video_changed.emit(self.gen, False)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            self.app.setActiveWindow(w)
        self.view.setFocus()
        QTest.keyClick(self.app.focusWidget() or self.view, K.Key_H, CTRL)
        for button in (w.home_btn, w.volume_up_btn, w.volume_down_btn, w.lock_btn):
            QTest.mouseClick(button, LEFT)
        self.assertEqual(self.events, [("home",), ("home",), ("volume_up",), ("volume_down",), ("lock",)])

    def test_dark_lock_screen_supports_wake_key_and_consumes_the_wake_click(self):
        w, e = self.window, self.engine
        cover = app_screen()
        e.inputs = InputQueue(e, NS(cover=cover), self.gen)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            self.app.setActiveWindow(w)
        self.view.setFocus()
        cover.display({"backlightState": "inactiveOn"})
        self.assertFalse(e.can_wake())
        cover.update({"standByVisible": False, "lockScreenVisible": True})
        e.paused = True
        e.video_changed.emit(self.gen, True)
        self.app.processEvents()
        self.assertTrue(w.wake_btn.isVisible() and w.lock_btn.isHidden())
        self.assertTrue(self.view.rect_on_screen.isEmpty())
        QTest.keyClick(self.app.focusWidget() or self.view, K.Key_H, CTRL | SHIFT)
        self.assertEqual(self.events, [("wake",)])
        point = self.view.rect().center()
        QTest.mouseClick(self.view, RIGHT, pos=point)
        QTest.mousePress(self.view, LEFT, pos=point)
        self.assertFalse(self.view.pressed)
        self.assertEqual(self.events, [("wake",), ("wake",)])
        cover.display({"backlightState": "activeOn"})
        e.paused = False
        e.video_changed.emit(self.gen, False)
        self.view.frame(video_frame())
        self.view.grab()
        QTest.mouseRelease(self.view, LEFT, pos=point)
        QTest.mouseDClick(self.view, LEFT, pos=point)
        QTest.mouseRelease(self.view, LEFT, pos=point)
        self.assertEqual(self.events, [("wake",), ("wake",)])
        QTest.mouseClick(self.view, LEFT, pos=point)
        self.assertEqual([event[0] for event in self.events], ["wake", "wake", "down", "up"])

    def test_power_actions_do_not_follow_backlight_or_session_changes(self):
        w, e = self.window, self.engine
        cover = app_screen()
        e.inputs = InputQueue(e, NS(cover=cover), self.gen)
        lock = item(item(self.menu(), "입력 및 제어").menu(), "iPhone 잠그기")
        cover.display({"backlightState": "alwaysOn"})
        w.refresh()
        self.assertTrue(w.wake_btn.isVisible())
        lock.trigger()
        QTest.mousePress(w.wake_btn, LEFT)
        cover.display({"backlightState": "activeOn"})
        w.refresh()
        QTest.mouseRelease(w.wake_btn, LEFT)
        self.assertTrue(w.lock_btn.isVisible())
        cover.display({"backlightState": "off"})
        w.refresh()
        # The previous foreground app is no longer authoritative. Wait for
        # the lock monitor to report a state before offering another wake.
        self.assertFalse(w.wake_btn.isVisible())
        cover.update({"lockScreenVisible": True})
        w.refresh()
        wake = item(self.menu(), "iPhone 화면 깨우기")
        QTest.mousePress(w.wake_btn, LEFT)
        e.change(True, "usb", "other")
        e.running = True
        e.inputs = InputQueue(e, NS(cover=cover), e.generation)
        self.assertTrue(e.can_wake())
        QTest.mouseRelease(w.wake_btn, LEFT)
        wake.trigger()
        e.view_only = True
        w.update_controls()
        self.assertFalse(w.wake_btn.isVisible() or w.lock_btn.isVisible())
        self.assertNotIn("iPhone 화면 깨우기\tCtrl+Shift+H", labels(self.menu()))
        self.assertFalse(self.events)

    def test_sidebar_toggles_in_place_without_moving_navigation_or_interrupting_input(self):
        w = self.window
        w.compose()
        w.field.setText("작성 중")
        buttons = (w.bell_btn, w.control_center_btn, w.home_btn, w.switch_btn, w.text_btn)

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
        item(self.capture_settings(), "캡처 시 클립보드에 복사").trigger()
        with patch.object(media, "folder_for", return_value=Path("Pictures")):
            QTest.mouseClick(w.capture_btn, LEFT)
        e.media_request.assert_called_once_with(
            e.generation, "png", True, Path("Pictures"), Options(), clipboard=self.target
        )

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
        self.window.hide_sidebar_btn.click()
        menu = self.menu()
        self.assertTrue(self.controls.badge.isHidden())
        prefs = self.capture_settings()
        self.assertFalse(item(prefs, "캡처 시 클립보드에 복사").isChecked())
        self.assertTrue(all(not item(prefs, name).isChecked() for name in DIAGNOSTICS))
        self.assertFalse({"창 크기", "저장한 파일", "iPhone 버튼", "캡처 및 녹화"} & set(labels(menu)))
        sections = menu_tree(menu, self.settings_menu())
        self.assertFalse(any("30초" in label for section in sections for label in labels(section)))
        self.engine.media_request.assert_not_called()
        with patch.object(media, "folder_for", side_effect=lambda action: Path(action)):
            item(menu, "화면 녹화 시작").trigger()
            self.engine.media_request.assert_called_with(self.gen, "record", True, Path("record"), Options())
            self.assertIn("개인 정보", self.window.message.text())
            item(menu, "화면 캡처").trigger()
            self.engine.media_request.assert_called_with(self.gen, "png", True, Path("png"), Options())
        self.sequence.assert_not_called()
        self.assertFalse(self.events)

    def test_screenshot_copy_is_opt_in_for_both_actions_and_survives_restart(self):
        w = self.window
        profile = str(self.captures.parent / "window.ini")
        w.settings = QSettings(profile, QSettings.Format.IniFormat)
        item(self.capture_settings(), "캡처 시 클립보드에 복사").trigger()
        self.engine.media_request.assert_not_called()
        self.sequence.assert_not_called()
        self.assertIn("클립보드", w.capture_btn.toolTip())
        self.assertTrue(item(self.capture_settings(), "캡처 시 클립보드에 복사").isChecked())
        args = (self.gen, "png", True, media.folder_for("png"), Options())
        for take in (w.capture_btn.click, item(self.menu(), "화면 캡처").trigger):
            self.engine.media_request.reset_mock()
            take()
            self.engine.media_request.assert_called_once_with(*args, clipboard=self.target)
        self.assertEqual(self.sequence.call_count, 2)

        saved = QSettings(profile, QSettings.Format.IniFormat)
        self.assertTrue(saved.value("copyScreenshots", False, type=bool))
        with patch("iphonedesk.ui.window.QSettings", return_value=saved):
            restored = Window(Engine())
        self.addCleanup(restored.deleteLater)
        self.assertIn("클립보드", restored.capture_btn.toolTip())

        w.set_language("en")
        self.assertIn("clipboard", w.capture_btn.toolTip())
        self.assertTrue(item(self.menu(), "Screenshot").isEnabled())
        item(self.capture_settings(), "Copy screenshots to clipboard").trigger()
        self.assertNotIn("clipboard", w.capture_btn.toolTip())
        self.assertFalse(
            QSettings(profile, QSettings.Format.IniFormat).value("copyScreenshots", False, type=bool)
        )
        w.set_language("ko")
        self.assertNotIn("클립보드", w.capture_btn.toolTip())
        self.assertFalse(item(self.capture_settings(), "캡처 시 클립보드에 복사").isChecked())
        self.sequence.reset_mock()
        for take in (w.capture_btn.click, item(self.menu(), "화면 캡처").trigger):
            self.engine.media_request.reset_mock()
            take()
            self.engine.media_request.assert_called_once_with(*args)
        self.sequence.assert_not_called()

    def test_one_persistent_folder_for_captures_and_recordings_can_be_reset(self):
        folder = self.captures.parent / "내 다운로드"
        folder.mkdir()
        profile = str(self.captures.parent / "window.ini")
        self.window.settings = QSettings(profile, QSettings.Format.IniFormat)
        self.window.status("off", "")
        self.controls.local_folders[".png"] = self.captures
        with patch.object(media.QFileDialog, "getExistingDirectory", return_value=str(folder)):
            item(self.capture_settings(), "저장 폴더 변경…").trigger()
        self.assertEqual(self.controls.local_folders, {})
        self.window.settings = QSettings(profile, QSettings.Format.IniFormat)
        self.window.status("live", "USB")
        self.window.capture_btn.click()
        self.engine.media_request.assert_called_with(self.gen, "png", True, folder, Options())
        self.window.record_btn.click()
        self.engine.media_request.assert_called_with(self.gen, "record", True, folder, Options())
        files = self.capture_settings()
        self.assertEqual(labels(files).count("저장 폴더 열기"), 1)
        self.assertFalse({"캡처 폴더 열기", "녹화 폴더 열기"} & set(labels(files)))
        with patch.object(media.QFileDialog, "getExistingDirectory", return_value="") as dialog:
            item(files, "저장 폴더 변경…").trigger()
            self.assertEqual(dialog.call_args.args[-1], str(folder))
        self.assertEqual(self.controls.custom_folder(), folder)
        with patch.object(media, "QDesktopServices") as desktop:
            item(files, "저장 폴더 열기").trigger()
            desktop.openUrl.assert_called_once_with(QUrl.fromLocalFile(str(folder)))
        item(files, "기본 폴더로 되돌리기").trigger()
        self.assertFalse(self.window.settings.contains("captureFolder"))
        self.window.record_btn.click()
        self.engine.media_request.assert_called_with(
            self.gen, "record", True, media.folder_for("record"), Options()
        )
        self.window.capture_btn.click()
        self.engine.media_request.assert_called_with(
            self.gen, "png", True, media.folder_for("png"), Options()
        )

    def test_folder_change_overrides_a_late_fallback(self):
        self.captures.mkdir()
        folder = self.captures.parent
        self.window.settings = QSettings(str(folder / "window.ini"), QSettings.Format.IniFormat)
        self.controls.changed(self.gen, State(recording=True))
        self.controls.set_folder(folder)
        self.assertIn("이전 폴더", self.window.message.text())
        self.engine.file_result.emit(SAVED, self.captures / "old.mp4")
        self.controls.request(self.gen, "record")
        self.engine.media_request.assert_called_with(self.gen, "record", True, folder, Options())
        self.window.set_language("en")
        files = self.capture_settings()
        self.assertIn("Open Captures folder", labels(files))
        self.assertIn("Restore default folders", labels(files))
        with patch.object(media, "QDesktopServices") as desktop:
            item(files, "Open folder").trigger()
            desktop.openUrl.assert_called_once_with(QUrl.fromLocalFile(str(folder)))
        item(files, "Restore default folders").trigger()
        self.engine.file_result.emit(SAVED, self.captures / "also-old.mp4")
        self.controls.request(self.gen, "record")
        self.engine.media_request.assert_called_with(
            self.gen, "record", True, media.folder_for("record"), Options()
        )

    def test_bad_preference_or_unavailable_clipboard_does_not_block_png_save(self):
        item(self.capture_settings(), "캡처 시 클립보드에 복사").trigger()
        self.settings.value.return_value = "relative/path"
        self.sequence.side_effect = media.winclip.error(5, "GetClipboardSequenceNumber", "busy")
        self.window.capture_btn.click()
        self.engine.media_request.assert_called_once_with(
            self.gen, "png", True, media.folder_for("png"), Options(), clipboard=(self.target[0], 0)
        )

    def test_local_save_points_to_the_actual_folder_even_when_the_zip_fails(self):
        self.window.resize(322, 442)
        self.app.processEvents()
        self.captures.mkdir()
        video = self.captures / "sample.mp4"
        video.touch()
        self.engine.file_result.emit(SAVED, video)
        self.assertEqual(
            self.window.message.text(), "영상을 저장했습니다.\n⋯ → 설정 → 캡처 및 녹화 → Captures 폴더 열기"
        )
        self.window.set_language("en")
        suffix = "\n⋯ → Settings → Screenshots and recording → Open Captures folder"
        self.assertEqual(self.window.message.text(), "Video saved." + suffix)
        self.engine.file_result.emit(REPORT_FAILED, video)
        warning = "Only the video was saved. Check free space for the ZIP." + suffix
        self.assertEqual(self.window.message.text(), warning)
        self.assertTrue(self.view.geometry().contains(self.window.message.geometry()))
        files = self.capture_settings()
        self.assertEqual(labels(files).count("Open Captures folder"), 1)
        self.assertNotIn("Review last file", labels(files))
        with patch.object(media, "QDesktopServices") as desktop:
            item(files, "Open Captures folder").trigger()
            desktop.openUrl.assert_called_once_with(QUrl.fromLocalFile(str(self.captures)))
        with patch.object(self.window, "closing", True), patch.object(media, "QMessageBox") as dialog:
            self.controls.saved(REPORT_FAILED, video)
            dialog.warning.assert_called_once_with(None, media.APP_NAME, warning)

    def test_default_folders_and_fallback_can_be_opened_before_sharing(self):
        self.window.status("off", "")
        pictures, videos = (self.captures.parent / name for name in ("Pictures", "Videos"))
        pictures.mkdir()
        videos.mkdir()
        with patch.object(media, "folder_for", side_effect={"png": pictures, "record": videos}.__getitem__):
            self.assertNotIn("Captures 폴더 열기", labels(self.capture_settings()))
            self.captures.mkdir()
            files = self.capture_settings()
        self.assertFalse(set(DIAGNOSTICS) & set(labels(files)))
        self.assertNotIn("저장 폴더 열기", labels(files))
        self.assertIn("저장 폴더 변경…", labels(files))
        self.assertNotIn("기본 폴더로 되돌리기", labels(files))
        with patch.object(media, "QDesktopServices") as desktop:
            for label, folder in (
                ("캡처 폴더 열기", pictures),
                ("녹화 폴더 열기", videos),
                ("Captures 폴더 열기", self.captures),
            ):
                item(files, label).trigger()
                desktop.openUrl.assert_called_with(QUrl.fromLocalFile(str(folder)))
            self.captures.rmdir()
            item(files, "Captures 폴더 열기").trigger()
            self.assertEqual(self.window.message.text(), "저장 위치를 열지 못했습니다.")
            self.assertEqual(desktop.openUrl.call_count, 3)

    def test_default_folder_is_created_only_when_opened(self):
        folder = self.captures.parent / "Pictures" / media.APP_NAME
        with (
            patch.object(media, "folder_for", return_value=folder),
            patch.object(media, "QDesktopServices") as desktop,
        ):
            action = item(self.capture_settings(), "저장 폴더 열기")
            self.assertFalse(folder.exists())
            action.trigger()
            self.assertTrue(folder.is_dir())
            desktop.openUrl.assert_called_once_with(QUrl.fromLocalFile(str(folder)))

    def test_coincident_save_paths_are_listed_once(self):
        common = self.captures.parent
        with patch.object(media, "folder_for", return_value=common):
            files = self.capture_settings()
        self.assertEqual(labels(files).count("저장 폴더 열기"), 1)
        self.assertFalse({"캡처 폴더 열기", "녹화 폴더 열기"} & set(labels(files)))
        self.captures.mkdir()
        self.engine.file_result.emit(PNG_SAVED, self.captures / "sample.png")
        self.engine.file_result.emit(SAVED, self.captures / "sample.mp4")
        self.assertEqual(
            [name for name in labels(self.capture_settings()) if "열기" in name], ["Captures 폴더 열기"]
        )

    def test_saving_does_not_reintroduce_recent_file_actions(self):
        picture = self.captures.parent / "sample.png"
        self.engine.file_result.emit(PNG_SAVED, picture)
        self.assertEqual(self.window.message.text(), PNG_SAVED)
        self.engine.file_result.emit(WRITE_FAILED, None)
        self.assertEqual(self.window.message.text(), WRITE_FAILED)
        sections = menu_tree(self.menu(), self.settings_menu())
        names = {label for section in sections for label in labels(section)}
        self.assertFalse({"저장한 파일", "마지막 파일 확인", "마지막 파일의 폴더 열기"} & names)

    def test_only_successful_local_saves_redirect_the_same_media_type_across_shares(self):
        self.captures.mkdir()
        with patch.object(media, "folder_for", side_effect=Path):
            self.engine.file_result.emit(WRITE_FAILED, None)
            self.controls.request(self.gen, "record")
            self.engine.media_request.assert_called_with(self.gen, "record", True, Path("record"), Options())
            self.engine.file_result.emit(PNG_SAVED, self.captures / "sample.png")
            self.assertIn("Captures 폴더 열기", self.window.message.text())
            self.controls.request(self.gen, "record")
            self.engine.media_request.assert_called_with(self.gen, "record", True, Path("record"), Options())
            self.engine.file_result.emit(SAVED, self.captures / "sample.mp4")
            self.controls.reset()
            for action in ("record", "png"):
                self.controls.request(self.gen, action)
                self.engine.media_request.assert_called_with(self.gen, action, True, self.captures, Options())
            self.controls.request(self.gen, "record", False)
            self.engine.media_request.assert_called_with(self.gen, "record", False, None, Options())

    def test_unavailable_local_data_does_not_break_the_menu_or_normal_saves(self):
        self.local_folder.side_effect = RuntimeError("relative LOCALAPPDATA")
        self.engine.file_result.emit(SAVED, self.captures.parent / "sample.mp4")
        self.assertEqual(self.window.message.text(), SAVED)
        with patch.object(media, "folder_for", return_value=self.captures.parent):
            files = self.capture_settings()
        self.assertNotIn("Captures 폴더 열기", labels(files))
        with patch.object(media.QDesktopServices, "openUrl", side_effect=PermissionError):
            item(files, "저장 폴더 열기").trigger()
        self.assertEqual(self.window.message.text(), "저장 위치를 열지 못했습니다.")

    def test_diagnostic_options_are_per_share_and_locked_during_capture(self):
        prefs = self.capture_settings()
        for name in DIAGNOSTICS:
            item(prefs, name).trigger()
        self.assertEqual(self.controls.options, Options(True, True, True))
        self.engine.media_changed.emit(self.gen, State(True, "on"))
        self.app.processEvents()
        self.assertTrue(self.controls.badge.isVisible())
        for word in ("REC", "오디오"):
            self.assertIn(word, self.controls.badge.accessibleName())
        self.assertEqual(self.window.windowTitle(), "iPhoneDesk · REC")
        prefs = self.capture_settings()
        for name in DIAGNOSTICS:
            self.assertTrue(item(prefs, name).isChecked())
            self.assertFalse(item(prefs, name).isEnabled())
        self.assertTrue(item(prefs, "캡처 시 클립보드에 복사").isEnabled())
        item(self.menu(), "녹화 중지 및 저장").trigger()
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
        self.assertTrue(
            {"F1", "F6", "F7", "F8", "Ctrl+Up", "Ctrl+Down", "Ctrl+K", "Ctrl+,"} <= shortcuts.keys()
        )
        self.assertFalse({"Ctrl+P", "Ctrl+M", "Ctrl+S", "Ctrl+L", "Ctrl+Shift+Space"} & shortcuts.keys())
        self.assertNotIn("F9", shortcuts)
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
        self.controls.changed(self.gen, State(True, "on"))
        badge = self.controls.badge
        self.assertLess(
            badge.mapTo(self.window, badge.rect().bottomLeft()).y(), self.window.message.geometry().top()
        )

    def test_hardware_control_is_hidden_in_view_only_and_stale_menu_is_inert(self):
        menu = self.menu()
        controls = item(menu, "입력 및 제어").menu()
        self.assertTrue(
            {"iPhone 음량 높이기", "iPhone 음량 낮추기", "Siri 호출", "iPhone 잠그기"}
            <= set(labels(controls))
        )
        item(controls, "iPhone 음량 높이기").trigger()
        self.assertEqual(self.events, [("volume_up",)])
        self.engine.change(True, "usb", "other", view_only=True)
        self.engine.running = True
        self.window.status("live", "USB")
        item(controls, "iPhone 잠그기").trigger()
        item(menu, "iPhone 재생 오디오").trigger()
        item(menu, "화면 녹화 시작").trigger()
        item(menu, "화면 캡처").trigger()
        self.engine.media_changed.emit(self.gen, State(True, "on"))
        preview = self.menu()
        self.assertNotIn("입력 및 제어", labels(preview))
        self.assertTrue(item(preview, "화면 캡처").isEnabled())
        self.assertTrue(item(preview, "화면 녹화 시작").isEnabled())
        self.assertNotIn("홈 바 클릭과 더블클릭", labels(self.settings_menu()))
        self.assertEqual(self.events, [("volume_up",)])
        self.engine.media_request.assert_not_called()
        self.assertEqual(self.controls.state, State())

    def test_optional_home_click_and_double_click_never_send_both(self):
        point = QPoint(
            round(self.view.rect_on_screen.center().x()), int(self.view.rect_on_screen.bottom()) - 5
        )
        item(self.settings_menu(), "홈 바 클릭과 더블클릭").trigger()
        self.settings.setValue.assert_called_with("homeBarClick", True)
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

    def test_paused_share_cannot_capture_or_record(self):
        self.engine.paused = True
        menu = self.menu()
        self.assertNotIn("입력 및 제어", labels(menu))
        for name in ("화면 캡처", "화면 녹화 시작", "iPhone 재생 오디오"):
            self.assertFalse(item(menu, name).isEnabled())
        prefs = self.capture_settings()
        self.assertFalse(set(DIAGNOSTICS) & set(labels(prefs)))
        self.assertTrue(item(prefs, "저장 폴더 변경…").isEnabled())
        self.engine.media_request.assert_not_called()

    def test_same_phone_reconnect_is_opt_in_and_can_be_canceled(self):
        self.assertFalse(self.engine.auto_reconnect)
        settings = item(self.settings_menu(), "연결 설정").menu()
        item(settings, "같은 iPhone에 자동 재연결").trigger()
        self.assertTrue(self.engine.auto_reconnect)
        self.settings.setValue.assert_called_with("autoReconnect", True)
        self.engine.retry = 1
        self.controls.reconnect(False)
        self.assertFalse(self.engine.enabled)

    def test_menu_spacing_and_indicators_at_minimum_width_in_both_languages(self):
        self.captures.mkdir()
        self.window.resize(322, 442)
        self.controls.changed(self.gen, State(True, "starting"))
        for code in ("en", "ko"):
            self.window.set_language(code)
            self.app.processEvents()
            self.assertLessEqual(self.controls.badge.geometry().right(), self.view.width())
            for menu in menu_tree(self.menu(), self.settings_menu()):
                self.assertLessEqual(menu.sizeHint().width(), 322, menu.title())
            self.assertLessEqual(self.window.close_btn.geometry().right(), 322)
