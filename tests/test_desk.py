"""Offline checks for Qt controls, composition, gestures and window behavior."""

import asyncio
import unittest
import warnings
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from PySide6.QtCore import QEvent, QMimeData, QPoint, QSettings, Qt
from PySide6.QtGui import QInputMethodEvent, QWheelEvent
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QCheckBox, QComboBox, QPushButton

from iphonedesk.device import wireless
from iphonedesk.device.link import Mirror, device_hash, hid
from iphonedesk.device.picture import annex_b
from iphonedesk.engine import Engine
from iphonedesk.ui.keyboard import CTRL, SHIFT, K, key_usages
from iphonedesk.ui.screen import LEFT, MIDDLE, RIGHT
from iphonedesk.ui.style import icon
from iphonedesk.ui.widgets import border_hit
from iphonedesk.ui.window import Window
from tests.fixtures import InputWindowTestCase, app_screen, video_frame


class CoreTests(unittest.TestCase):
    def test_first_window_does_not_import_the_device_stack(self):
        """Run before test fixtures or the verifier have imported the iOS services."""
        import os
        import subprocess
        import sys

        from support import ROOT

        script = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import support
support.STATE = Path(sys.argv[2])
import desk
import selfcheck
selfcheck.check_ui()
if "pymobiledevice3" in sys.modules:
    raise RuntimeError("The device stack was imported before the connection worker started")

class OfflineEngine(desk.Engine):
    ready_before_tunnel = False

    def say(self, state, message, gen=None):
        self.ready_before_tunnel = state == "pause" and "pmd_pytcp" not in sys.modules

    async def _wait_for_change(self, gen):
        self.closing = True

# No UI slots are connected, so reaching the picker cannot request a scan.
worker = OfflineEngine()
worker.thread.start()
worker.thread.join(30)
if worker.thread.is_alive() or not worker.closing or "iphonedesk.device.pairing" not in sys.modules:
    raise RuntimeError("The worker could not prepare the picker")
if not worker.ready_before_tunnel or "pmd_pytcp" not in sys.modules:
    raise RuntimeError("The tunnel must warm up after the picker is ready to scan")
"""
        with TemporaryDirectory() as state:
            subprocess.run(
                [sys.executable, "-I", "-B", "-X", "utf8", "-c", script, str(ROOT), state],
                env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "LOCALAPPDATA": state},
                check=True,
                timeout=60,
            )

    def test_windows_default_and_app_language_override(self):
        from iphonedesk.ui import language

        with patch.object(language.ctypes, "windll") as dll:
            for langid, expected in ((0x0412, "ko"), (0x0409, "en"), (0x040C, "en"), (0, "en")):
                dll.kernel32.GetUserDefaultUILanguage.return_value = langid
                for setting in (None, False, "invalid", "auto"):
                    self.assertEqual(language.Language(setting).code, expected)
                self.assertEqual(language.Language("ko").code, "ko")
                self.assertEqual(language.Language("en").code, "en")

    def test_catalog_covers_app_messages_and_dynamic_status(self):
        import ast
        import re

        from iphonedesk.ui.language import Language
        from support import ROOT

        en = Language("en")
        exceptions = {
            "가",
            "힣",
            "한국어",
            "활성 미디어 세션 ",
            "개가 있습니다. iPhone에서 연결 기록을 확인하세요.",
            "GitHub 요청 한도에 도달했습니다. ",
            " 이후 다시 시도하세요.",
        }
        # Korean in these files is matched in chat text, part of an AI prompt or the catalog itself.
        internal = {
            "iphonedesk/memory_text.py",
            "iphonedesk/chat.py",
            "iphonedesk/chat_context.py",
            "iphonedesk/commands/chat.py",
            "iphonedesk/ui/chat_text.py",
            "iphonedesk/ui/language.py",
        }
        for path in sorted(ROOT.rglob("*.py")):
            file = path.relative_to(ROOT).as_posix()
            if file in internal:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                    continue
                text = node.value
                if re.search("[가-힣]", text) and text not in exceptions:
                    self.assertNotEqual(en(text), text, (file, node.lineno, text))
        self.assertEqual(
            en("USB 연결을 확인해 주세요. (TimeoutError)"), "Check the USB connection. (TimeoutError)"
        )
        self.assertEqual(
            en("10:03:01  ·  활성 미디어 세션 2개가 있습니다. iPhone에서 연결 기록을 확인하세요."),
            "10:03:01  ·  2 active media sessions. Check your iPhone’s connection history.",
        )
        self.assertEqual(
            en("GitHub 요청 한도에 도달했습니다. 10:03:01 이후 다시 시도하세요."),
            "GitHub request limit reached. Try again after 10:03:01.",
        )
        self.assertEqual(en("iPhone에 이미지 복사 완료"), "Image copied to iPhone")

    def test_border_hit(self):
        for y, row in ((0, (13, 12, 14)), (200, (10, None, 11)), (499, (16, 15, 17))):
            self.assertEqual(tuple(border_hit(x, y, 400, 500, 6) for x in (2, 60, 396)), row)
        self.assertIsNone(border_hit(-1, 20, 400, 500, 6))
        self.assertIsNone(border_hit(200, 500, 400, 500, 6))
        for edge in (8, 10, 12, 16):
            self.assertEqual(border_hit(edge + 1, edge + 1, 400, 500, edge), 13)
            self.assertEqual(border_hit(399 - 2 * edge, 499, 400, 500, edge), 17)
            self.assertEqual(border_hit(edge - 1, 200, 400, 500, edge), 10)
            self.assertIsNone(border_hit(edge, 200, 400, 500, edge))
            self.assertIsNone(border_hit(399 - 2 * edge, 2 * edge, 400, 500, edge))

    def test_windows_ime_completes_only_the_expected_hangul(self):
        from unittest.mock import Mock

        from iphonedesk.ui.keyboard import finish_hangul

        native = Mock()
        native.ImmGetContext.return_value = 123
        native.ImmNotifyIME.return_value = True

        def composition(context, flag, buffer, length):
            self.assertEqual((context, flag), (123, 8))
            if buffer is not None:
                self.assertEqual(length, 2)
                buffer.raw = "울".encode("utf-16-le")
            return 2

        native.ImmGetCompositionStringW.side_effect = composition
        for draft in ("", "ㅇ", "ᄋ", "A", "a울"):
            self.assertFalse(finish_hangul(456, draft, native))
        native.ImmGetContext.assert_not_called()
        self.assertFalse(finish_hangul(456, "운", native))
        self.assertFalse(finish_hangul(456, "서울", native))
        self.assertTrue(finish_hangul(456, "울", native))
        native.ImmNotifyIME.assert_called_once_with(123, 0x15, 1, 0)
        self.assertEqual(native.ImmReleaseContext.call_count, 3)
        native.ImmReleaseContext.assert_called_with(456, 123)
        native.ImmNotifyIME.side_effect = OSError()
        with self.assertRaises(OSError):
            finish_hangul(456, "울", native)
        self.assertEqual(native.ImmReleaseContext.call_count, 4)

    def test_rotate(self):
        self.assertEqual(hid(0, 0, 90), (0, 65535))
        self.assertEqual(hid(0.25, 0.75, 180), (49151, 16384))
        self.assertEqual(hid(0.11, 0.18, -90), hid(0.82, 0.11))
        self.assertEqual(hid(1.1, -0.1), (65535, 0))

    def test_annex(self):
        self.assertEqual(annex_b(b"\0\0\0\x02ab\0\0\0\x03xyz"), b"\0\0\0\x01ab\0\0\0\x01xyz")
        with self.assertRaises(ValueError):
            annex_b(b"\0\0\0\xffab")

    def test_key(self):
        self.assertEqual(key_usages(K.Key_Escape, Qt.KeyboardModifier.NoModifier, ""), (41,))
        self.assertEqual(key_usages(K.Key_A, CTRL, "a"), (227, 4))
        self.assertEqual(key_usages(K.Key_A, SHIFT, "A"), (225, 4))
        self.assertEqual(key_usages(K.Key_At, SHIFT, "@"), (225, 31))
        self.assertEqual(key_usages(K.Key_Hangul, Qt.KeyboardModifier.NoModifier, ""), ())

    def test_paste_restore(self):
        from pymobiledevice3.remote.core_device.pasteboard_service import text_item

        def snap(text, n):
            return {"pasteboard": {"items": [text_item(text)], "metadata": {"nonce": 1, "changeCount": n}}}

        for changed in [False, True]:
            phone = SimpleNamespace(_ensure_keyboard=AsyncMock(), _rsd=None)
            monitor = object.__new__(Mirror)
            monitor.s = phone
            monitor.cover = app_screen()
            monitor.paste_keys = AsyncMock()
            ctx = AsyncMock()
            pb = ctx.__aenter__.return_value
            pb.get.side_effect = [
                snap("previous", 1),
                snap("previous", 1),
                snap("테스트", 2),
                snap("new", 3) if changed else snap("테스트", 2),
            ]
            pb.set_text.return_value = snap("테스트", 2)
            with patch("iphonedesk.device.link.PasteboardService", return_value=ctx):
                asyncio.run(Mirror.paste(monitor, "테스트"))
            monitor.paste_keys.assert_awaited_once()
            if changed:
                pb.set.assert_not_awaited()
            else:
                pb.set.assert_awaited_once_with([text_item("previous")])


class GuiTests(InputWindowTestCase):
    def live(self):
        self.engine.running = self.engine.enabled = True
        self.window.status("live", "USB")
        self.view.frame(video_frame())
        self.app.processEvents()
        self.view.grab()

    def test_language_menu_switches_live_without_affecting_input_or_device(self):
        kb = self.pc_focus()
        self.ime("서", "울")
        state = (self.engine.generation, self.engine.target, self.window.pc_mode)
        menu = self.window.settings_actions()
        group = next(a.menu() for a in menu.actions() if "Language" in a.text())
        self.assertEqual([a.data() for a in group.actions() if a.isChecked()], ["auto"])
        next(a for a in group.actions() if a.data() == "en").trigger()
        menu.deleteLater()
        self.assertEqual(self.window.ui.code, "en")
        self.window.settings.setValue.assert_called_with("language", "en")
        self.assertEqual(self.window.bell_btn.accessibleName(), "Notification Center")
        self.assertEqual(self.window.min_btn.toolTip(), "Minimize  ·  Keep sharing")
        self.assertEqual(self.window.view.accessibleName(), "iPhone screen")
        self.assertEqual((kb.text(), kb.preedit), ("서", "울"))
        self.assertEqual((self.engine.generation, self.engine.target, self.window.pc_mode), state)
        self.assertEqual(self.events, [])
        self.window.toast("iPhone에 텍스트 복사 완료  ·  붙여넣기 키 전송")
        self.assertEqual(self.window.message.text(), "Text copied to iPhone  ·  Paste shortcut sent")
        menu = self.window.settings_actions()
        group = next(a.menu() for a in menu.actions() if "Language" in a.text())
        self.assertEqual([a.text() for a in group.actions() if a.isChecked()], ["English"])
        self.assertLessEqual(menu.sizeHint().width(), 322)
        next(a for a in group.actions() if a.data() == "ko").trigger()
        self.assertEqual(self.window.ui.code, "ko")
        self.assertEqual(self.window.message.text(), "iPhone에 텍스트 복사 완료  ·  붙여넣기 키 전송")
        self.assertEqual((kb.text(), kb.preedit), ("서", "울"))
        self.assertFalse(self.events)
        menu.deleteLater()

    def test_draft_accessible_name_follows_language_without_interrupting_editing(self):
        QTest.keyClick(self.pc_focus(), K.Key_K, CTRL)
        field = self.window.field
        field.setText("서울숲 Seoul Forest")
        self.assertEqual(field.accessibleName(), "iPhone에 입력할 텍스트")
        for lang, name in (("en", "Text to enter on iPhone"), ("ko", "iPhone에 입력할 텍스트")):
            with self.subTest(lang=lang):
                self.window.set_language(lang)
                self.app.processEvents()
                self.assertEqual(field.accessibleName(), name)
                self.assertEqual(field.text(), "서울숲 Seoul Forest")
                self.assertTrue(field.hasFocus())
                self.assertEqual(self.events, [])

    def test_compact_menus_and_picker_layout(self):
        for width, height in ((260, 442), (275, 595), (322, 442), (364, 652), (607, 445), (1100, 900)):
            self.window.resize(width, height)
            phones = [
                wireless.Phone(device_hash(str(i)), "Test " * 20, True, True, "192.168.0." + str(i))
                for i in range(1, 5)
            ]
            self.window.picker.show_phones(0, phones, "")
            self.window.picker.phones.setCurrentRow(0)
            self.app.processEvents()
            self.assertTrue(self.window.picker.phones.isVisible())
            self.assertLessEqual(
                abs(
                    self.window.picker.phones.mapTo(
                        self.window, self.window.picker.phones.rect().center()
                    ).x()
                    - self.window.picker.geometry().center().x()
                ),
                2,
            )
            self.assertLessEqual(
                self.window.picker.check_btn.mapTo(
                    self.window, self.window.picker.check_btn.rect().bottomRight()
                ).y(),
                height,
            )
            self.assertEqual(self.window.picker.phones.count(), 4)
        menu = self.window.make_menu()
        self.assertEqual(
            [a.text() for a in menu.actions() if not a.isSeparator()],
            ["Wi-Fi 관리", "설정\tCtrl+,"],
        )
        menu.deleteLater()
        self.live()
        menu = self.window.make_menu()
        labels = [a.text() for a in menu.actions() if not a.isSeparator()]
        self.assertEqual(
            labels,
            [
                "화면 캡처",
                "화면 녹화 시작",
                "iPhone 재생 오디오",
                "입력 및 제어",
                "화면 회전\tCtrl+R",
                "설정\tCtrl+,",
                "카메라·마이크 사용\tCtrl+Shift+C",
                "화면 공유 종료",
            ],
        )
        self.assertLessEqual(menu.sizeHint().width(), 322)
        menu.deleteLater()

    def test_settings_opens_directly_and_help_is_in_settings_only(self):
        self.live()
        for code, settings, help_label in (
            ("ko", "설정\tCtrl+,", "사용법과 단축키\tF1"),
            ("en", "Settings\tCtrl+,", "Help and shortcuts\tF1"),
        ):
            with self.subTest(code=code):
                self.window.set_language(code)
                menu = self.window.make_menu()
                self.addCleanup(menu.deleteLater)
                actions = {a.text(): a for a in menu.actions()}
                self.assertIsNone(actions[settings].menu())
                self.assertNotIn(help_label, actions)
                prefs = self.window.settings_actions()
                self.addCleanup(prefs.deleteLater)
                self.assertIn(help_label, [a.text() for a in prefs.actions()])

    def test_settings_shortcut_opens_one_modeless_window_without_phone_input(self):
        keyboard = self.pc_focus()
        before = self.window.geometry()
        QTest.keyClick(keyboard, K.Key_Comma, CTRL)
        self.app.processEvents()
        dialog = self.window.preferences
        self.assert_offscreen(dialog)
        self.assertFalse(dialog.isModal())
        self.assertTrue(self.engine.running and self.view.isVisible())
        self.assertEqual(self.events, [])
        self.assertEqual(self.window.geometry(), before)
        screen = self.window.screen().availableGeometry()
        self.assertTrue(screen.contains(dialog.frameGeometry()))
        if before.left() - screen.left() >= dialog.width() + 12:
            self.assertFalse(before.intersects(dialog.frameGeometry()))
        menu = self.window.make_menu()
        self.addCleanup(menu.deleteLater)
        next(a for a in menu.actions() if a.text().startswith("설정")).trigger()
        self.assertIs(self.window.preferences, dialog)
        tabs = dialog.tabs
        self.assertEqual(
            [tabs.tabText(i) for i in range(tabs.count())],
            ["일반", "캡처 및 녹화", "연결 설정", "하단 바", "입력", "AI"],
        )
        buttons = tabs.currentWidget().findChildren(QPushButton)
        self.assertIn("사용법과 단축키", [b.text() for b in buttons])
        language = tabs.currentWidget().findChild(QComboBox)
        language.activated.emit(language.findText("English"))
        self.app.processEvents()
        self.assertEqual(dialog.windowTitle(), "Settings")
        self.assertEqual(tabs.tabText(0), "General")
        self.assertEqual(tabs.tabText(3), "Bottom bar")
        tabs.setCurrentIndex(1)
        toggle = next(c for c in tabs.currentWidget().findChildren(QCheckBox) if "clipboard" in c.text())
        self.assertFalse(toggle.isChecked())
        toggle.click()
        self.app.processEvents()
        self.assertTrue(self.window.media_ui.copy_screenshots)
        self.assertEqual(tabs.currentIndex(), 1)
        self.assertTrue(dialog.isVisible())
        self.window.showMinimized()
        self.app.processEvents()
        self.assertFalse(dialog.isVisible())

    def test_settings_follow_share_and_recording_changes(self):
        from iphonedesk.media import State

        self.window.show_preferences()
        dialog = self.window.preferences
        tabs = dialog.tabs
        self.assertEqual(tabs.count(), 5)
        self.assertEqual(tabs.tabText(3), "하단 바")
        self.live()
        self.app.processEvents()
        self.assertEqual(tabs.count(), 6)
        tabs.setCurrentIndex(1)
        for recording in (True, False):
            self.engine.media_changed.emit(self.engine.generation, State(recording=recording))
            self.app.processEvents()
            options = {c.text(): c.isEnabled() for c in tabs.currentWidget().findChildren(QCheckBox)}
            self.assertEqual(options["진단 ZIP 함께 저장"], not recording)
            self.assertTrue(options["캡처 시 클립보드에 복사"])
        tabs.setCurrentIndex(4)
        stale = next(c for c in tabs.currentWidget().findChildren(QCheckBox) if "PC 키보드" in c.text())
        self.window.status("pause", "")
        stale.click()
        self.app.processEvents()
        self.assertTrue(self.window.pc_mode)
        self.assertEqual(tabs.count(), 5)
        QTest.keyClick(dialog, K.Key_Escape)
        self.assertFalse(dialog.isVisible())

    def choose_bottom_button(self, position, action):
        tabs = self.window.preferences.tabs
        tabs.setCurrentIndex(3)
        choices = tabs.currentWidget().findChildren(QComboBox)
        self.assertEqual(len(choices), 5)
        combo = choices[position]
        index = combo.findData(action)
        self.assertGreaterEqual(index, 0, action)
        combo.setCurrentIndex(index)
        combo.activated.emit(index)
        self.app.processEvents()

    def test_bottom_bar_swaps_live_and_remembers_changes_and_reset(self):
        w = self.window
        profile = str(Path(self.enterContext(TemporaryDirectory())) / "window.ini")
        w.settings = QSettings(profile, QSettings.Format.IniFormat)

        def restored_order():
            w.settings.sync()
            saved = QSettings(profile, QSettings.Format.IniFormat)
            with patch("iphonedesk.ui.window.QSettings", return_value=saved):
                restored = Window(Engine())
            self.addCleanup(restored.deleteLater)
            return restored.bottom_order

        self.live()
        w.show_preferences()
        defaults = ("notifications", "control_center", "home", "switcher", "compose")
        self.assertEqual(w.bottom_order, defaults)
        self.choose_bottom_button(0, "home")
        self.assertLess(w.home_btn.x(), w.control_center_btn.x())
        self.assertLess(w.control_center_btn.x(), w.bell_btn.x())
        self.choose_bottom_button(1, "fullscreen")
        self.assertFalse(w.isFullScreen() or w.control_center_btn.isVisible())
        self.choose_bottom_button(4, "hidden")
        self.assertFalse(w.text_btn.isVisible())
        self.assertEqual(restored_order(), ("home", "fullscreen", "notifications", "switcher", "hidden"))
        buttons = w.preferences.tabs.currentWidget().findChildren(QPushButton)
        next(b for b in buttons if b.text() == "기본 배치로 되돌리기").click()
        self.app.processEvents()
        self.assertEqual(restored_order(), defaults)
        self.assertTrue(w.control_center_btn.isVisible() and w.text_btn.isVisible())
        self.assertEqual(self.events, [])

    def test_bottom_bar_arrows_and_optional_actions(self):
        w = self.window
        self.live()
        w.show_preferences()
        self.choose_bottom_button(0, "back")
        page = w.preferences.tabs.currentWidget()
        moves = [b for b in page.findChildren(QPushButton) if b.toolTip() == "아래로 이동"]
        self.assertFalse(moves[-1].isEnabled())
        moves[0].click()
        self.assertEqual(w.bottom_order[:2], ("control_center", "back"))
        for pos, key in enumerate(("chat", "rotate", "fullscreen"), 2):
            self.choose_bottom_button(pos, key)
        self.assertFalse(self.events)
        w.preferences.close()
        controls = w.bottom_buttons
        with patch.object(self.view, "gesture") as gesture:
            controls["back"].click()
            gesture.assert_called_once()
        with patch.object(w, "chat", None), patch("iphonedesk.ui.window.ChatPanel") as panel:
            controls["chat"].click()
            panel.return_value.open_panel.assert_called_once()
        controls["rotate"].click()
        self.assertEqual(w.offset, 90)
        controls["fullscreen"].click()
        self.assertTrue(w.isFullScreen())
        self.assertEqual(controls["fullscreen"].accessibleName(), "전체 화면 종료")
        controls["fullscreen"].click()
        self.assertFalse(w.isFullScreen())

    def test_empty_bottom_bar_still_allows_reopening_the_sidebar(self):
        w = self.window
        w.show_preferences()
        for position in range(5):
            self.choose_bottom_button(position, "hidden")
        self.live()
        self.assertTrue(w.bottom.isHidden())
        w.hide_sidebar_btn.click()
        self.assertTrue(w.show_sidebar_btn.isVisible())
        self.assertFalse(w.navigation.isVisible())
        w.show_sidebar_btn.click()
        self.assertTrue(w.sidebar.isVisible() and w.bottom.isHidden())
        self.assertFalse(self.events)

    def test_invalid_bottom_button_preferences_restore_the_default_layout(self):
        for value in ("home", "home,home,back,rotate,compose", "unknown,hidden,home,switcher,compose"):
            with self.subTest(value=value):
                self.settings.value.side_effect = lambda key, default=None, saved=value, **_: (
                    saved if key == "bottomButtons" else default
                )
                restored = Window(Engine())
                self.addCleanup(restored.deleteLater)
                self.assertEqual(restored.bottom_order, self.window.bottom_order)

    def test_click_and_drag(self):
        self.window.resize(520, 969)
        self.live()
        r = self.view.rect_on_screen
        self.assertAlmostEqual(r.width() / r.height(), 402 / 874)
        mid = r.center().toPoint()
        QTest.mouseClick(self.view, LEFT, pos=mid)
        self.assertEqual([e[0] for e in self.events], ["down", "up"])
        self.assertLess(abs(self.events[0][1][0] - 32768), 100)
        QTest.mousePress(self.view, LEFT, pos=mid)
        QTest.mouseMove(self.view, mid + QPoint(60, 80))
        QTest.mouseRelease(self.view, LEFT, pos=mid + QPoint(60, 80))
        self.assertEqual([e[0] for e in self.events[-3:]], ["down", "move", "up"])
        self.assertGreater(self.events[-1][1][0], self.events[-3][1][0])
        self.assertGreater(self.events[-1][1][1], self.events[-3][1][1])
        n = len(self.events)
        self.assertGreater(r.left(), 1)
        QTest.mouseClick(self.view, LEFT, pos=QPoint(1, 51))
        self.assertEqual(n, len(self.events))

    def test_controls(self):
        self.live()
        pos = self.view.rect_on_screen.center().toPoint()
        QTest.mouseClick(self.view, RIGHT, pos=pos)
        QTest.mouseClick(self.view, MIDDLE, pos=pos)
        QTest.mouseClick(self.window.home_btn, LEFT)
        QTest.mouseClick(self.window.switch_btn, LEFT)
        QTest.mouseClick(self.window.text_btn, LEFT)
        self.window.field.setText("한글 테스트")
        QTest.keyClick(self.window.field, K.Key_Return)
        self.assertEqual([e[0] for e in self.events], ["gesture", "home", "home", "switcher", "paste"])
        self.assertEqual(self.events[-1][1], "한글 테스트")
        self.window.paste_ok()
        self.assertTrue(self.window.composer.isHidden())
        QTest.keyClick(self.view, K.Key_Escape)
        self.assertEqual(self.events[-1], ("key", 41))
        self.window.toggle()
        self.assertFalse(self.engine.enabled)
        self.assertIsNone(self.view.history)

    def pc_focus(self):
        self.live()
        # Assign focus inside Qt without asking Windows to activate a test window.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            self.app.setActiveWindow(self.window)
        self.view.setFocus()
        self.app.processEvents()
        self.assertEqual(self.app.focusWidget(), self.window.pc)
        return self.window.pc

    def ime(self, commit="", pre=""):
        ev = QInputMethodEvent(pre, [])
        ev.setCommitString(commit)
        self.app.sendEvent(self.window.pc, ev)

    def test_pc_mixed_composition(self):
        kb = self.pc_focus()
        self.ime(pre="ㅎ")
        self.assertFalse(kb.timer.isActive())
        self.ime(pre="하")
        self.ime(pre="한")
        self.ime("한", "ㄱ")
        self.ime(pre="글")
        self.assertEqual(self.events, [])
        self.ime("글")
        QTest.keyClicks(kb, " PC 123!")
        QTest.qWait(335)
        self.assertEqual(self.events, [("typing", "한글 PC 123!")])
        self.assertFalse(kb.text())
        self.engine.input_result.emit(self.engine.generation, "typing", True, "")
        self.assertFalse(kb.sent)
        self.assertTrue(self.window.composer.isHidden())

    def test_pc_switch_and_shortcuts(self):
        kb = self.pc_focus()
        QTest.keyClick(kb, K.Key_Hangul)
        self.assertTrue(self.window.composer.isHidden())
        QTest.keyClick(kb, K.Key_A, CTRL)
        QTest.keyClick(kb, K.Key_F5)
        QTest.keyClick(kb, K.Key_Up, CTRL)
        QTest.keyClick(kb, K.Key_Tab, SHIFT)
        self.assertEqual(self.events, [("key", 227, 4), ("reset",), ("switcher",), ("key", 225, 43)])
        self.window.set_pc_mode(False)
        self.assertIsNone(self.view.focusProxy())
        QTest.keyClick(self.view, K.Key_A)
        self.assertEqual(self.events[-1], ("key", 4))
        self.window.set_pc_mode(True)
        self.assertEqual(self.view.focusProxy(), kb)

    def test_pc_held_text_and_enter(self):
        kb = self.pc_focus()
        QTest.keyClicks(kb, "abc")
        QTest.keyClick(kb, K.Key_Backspace)
        QTest.keyClick(kb, K.Key_Return)
        QTest.keyClick(kb, K.Key_Return)
        self.assertEqual(self.events, [("typing", "ab")])
        self.engine.input_result.emit(self.engine.generation, "typing", True, "")
        QTest.keyClick(kb, K.Key_Return)
        self.assertEqual(self.events[-1], ("key", 40))
        QTest.keyClick(kb, K.Key_Backspace)
        self.assertEqual(self.events[-1], ("key", 42))
        QTest.keyClicks(kb, "drop")
        QTest.keyClick(kb, K.Key_Escape)
        QTest.qWait(310)
        self.assertEqual(len(self.events), 3)

    def test_pc_before_tap_and_clipboard(self):
        kb = self.pc_focus()
        self.ime("서울")
        QTest.mouseClick(self.view, LEFT, pos=self.view.rect_on_screen.center().toPoint())
        self.assertEqual([e[0] for e in self.events], ["typing", "down", "up"])
        self.engine.input_result.emit(self.engine.generation, "typing", True, "")
        mime = QMimeData()
        mime.setText("본문")
        with patch("iphonedesk.ui.window.QGuiApplication") as gui:
            gui.clipboard.return_value.mimeData.return_value = mime
            QTest.keyClick(kb, K.Key_V, CTRL)
            self.window.transfer_result(True, "ok")
            QTest.keyClick(kb, K.Key_V, CTRL | SHIFT)
            self.assertEqual(self.events[-2:], [("clipboard", "본문"), ("copy", "본문")])
            self.assertEqual(gui.clipboard.call_count, 2)

    def test_only_current_connection_can_acknowledge_typing_and_clear_a_draft(self):
        self.live()
        previous = self.engine.generation
        self.engine.change(True, "usb", device_hash("replacement"))
        self.engine.running = True
        self.window.pc.sent.append("second")
        self.window.field.setText("current draft")
        self.window.field.setReadOnly(True)
        self.window.transferring = True
        self.engine.input_result.emit(previous, "typing", False, "Old failure")
        self.engine.input_result.emit(previous, "paste", True, "Old success")
        self.assertEqual(list(self.window.pc.sent), ["second"])
        self.assertEqual(self.window.field.text(), "current draft")
        self.assertTrue(self.window.field.isReadOnly() and self.window.transferring)
        self.engine.input_result.emit(self.engine.generation, "typing", True, "")
        self.engine.input_result.emit(self.engine.generation, "paste", True, "OK")
        self.assertFalse(self.window.pc.sent)
        self.assertFalse(
            self.window.field.text() or self.window.field.isReadOnly() or self.window.transferring
        )

    def test_draft_after_error_never_replays(self):
        kb = self.pc_focus()
        self.ime("예약")
        QTest.keyClick(kb, K.Key_Return)
        self.engine.input_result.emit(self.engine.generation, "typing", False, "실패")
        self.assertTrue(self.window.composer.isVisible())
        self.assertEqual(self.window.field.text(), "예약")
        QTest.qWait(305)
        self.assertEqual(self.events, [("typing", "예약")])

    def test_busy_phone_keeps_typing_local_until_ready(self):
        kb = self.pc_focus()
        self.ime("서울")
        kb.auto_send()
        self.assertEqual(self.events, [("typing", "서울")])
        self.ime(" 하")
        QTest.qWait(290)
        self.ime("늘")
        self.assertEqual(kb.text(), " 하늘")
        self.assertEqual(len(self.events), 1)
        self.engine.input_result.emit(self.engine.generation, "typing", True, "")
        QTest.qWait(345)
        self.assertEqual(self.events, [("typing", "서울"), ("typing", " 하늘")])

    def test_paused_input_does_not_cross_focus(self):
        kb = self.pc_focus()
        self.ime("이전")
        self.window.composer.show()
        self.window.field.setFocus()
        self.app.processEvents()
        self.assertTrue(kb.paused)
        self.window.hide_editor()
        QTest.qWait(310)
        self.assertEqual(self.events, [])
        QTest.keyClick(kb, K.Key_Escape)
        self.assertFalse(kb.text())
        self.assertFalse(kb.paused)

    def test_pc_preedit_commit_once(self):
        kb = self.pc_focus()
        self.ime(pre="안")
        with patch("iphonedesk.ui.keyboard.QGuiApplication") as app:
            app.inputMethod.return_value.commit.side_effect = lambda: self.ime("안")
            kb.auto_send()
        QTest.qWait(310)
        self.assertEqual(self.events, [("typing", "안")])
        self.assertEqual(kb.preedit, "")

    def test_hangul_pause_finishes_the_last_syllable_once(self):
        kb = self.pc_focus()
        self.ime("서", "울")
        self.assertEqual(kb.timer.interval(), 420)
        with (
            patch("iphonedesk.ui.keyboard.QGuiApplication"),
            patch.object(kb, "request_hangul_commit") as ask,
        ):
            ask.side_effect = lambda syllable: self.ime(syllable)
            self.assertTrue(kb.timer.isActive())
            kb.timer.timeout.emit()
        ask.assert_called_once_with("울")
        self.assertEqual(self.events, [("typing", "서울")])
        self.assertTrue(self.window.brand.isVisible())
        self.assertTrue(self.window.message.isHidden())
        self.assertFalse(kb.timer.isActive())

    def test_delayed_ime_waits_for_confirmed_text_without_covering_the_phone(self):
        kb = self.pc_focus()
        self.ime("서", "울")
        with patch("iphonedesk.ui.keyboard.QGuiApplication"), patch.object(kb, "request_hangul_commit"):
            kb.auto_send()
        self.assertFalse(kb.timer.isActive())
        self.assertTrue(kb.waiting_commit)
        self.assertTrue(self.window.message.isHidden())
        self.assertEqual(self.events, [])
        self.ime("울")
        self.app.processEvents()
        self.assertFalse(kb.waiting_commit)
        self.assertEqual(self.events, [("typing", "서울")])
        self.engine.input_result.emit(self.engine.generation, "typing", True, "")
        kb.auto_send()
        self.assertEqual(len(self.events), 1)

    def test_ime_does_not_commit_isolated_initials_or_send_after_cancel(self):
        kb = self.pc_focus()
        for unfinished in ("ㅎ", "ᄒ", "ㅏ", "ㄱ"):
            self.ime(pre=unfinished)
            self.assertFalse(kb.timer.isActive())
        self.ime(pre="한")
        with patch("iphonedesk.ui.keyboard.QGuiApplication"), patch.object(kb, "request_hangul_commit"):
            kb.auto_send()
            QTest.keyClick(kb, K.Key_Escape)
        self.assertFalse(kb.waiting_commit)
        self.assertEqual(kb.preedit, "")
        self.assertFalse(kb.timer.isActive())
        self.assertEqual(self.events, [])

    def test_pc_cancel_after_disconnect(self):
        kb = self.pc_focus()
        self.ime("취소")
        self.window.deactivate()
        QTest.qWait(310)
        self.assertFalse(kb.text())
        self.assertFalse(kb.timer.isActive())
        self.assertEqual(self.events, [])

    def test_capture_loss_finishes_gesture(self):
        self.live()
        p = self.view.rect_on_screen.center().toPoint()
        QTest.mousePress(self.view, LEFT, pos=p)
        self.app.sendEvent(self.view, QEvent(QEvent.Type.UngrabMouse))
        QTest.mouseRelease(self.view, LEFT, pos=p)
        self.assertFalse(self.view.pressed)
        self.assertEqual([e[0] for e in self.events], ["down", "up"])

    def test_wheel(self):
        self.live()
        pos = self.view.rect_on_screen.center()
        for mod in [CTRL, SHIFT, Qt.KeyboardModifier.NoModifier]:
            wheel = QWheelEvent(
                pos,
                pos,
                QPoint(),
                QPoint(0, -120),
                Qt.MouseButton.NoButton,
                mod,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            self.app.sendEvent(self.view, wheel)
        self.assertEqual([len(e[1]) for e in self.events], [2, 1, 1])
        path = self.events[-1][1][0]
        self.assertGreater(path[1], path[3])

    def test_manual_home_switcher_cancel(self):
        self.live()
        rect = self.view.rect_on_screen
        p = QPoint(round(rect.center().x()), int(rect.bottom()) - 12)
        mid = p - QPoint(3, 220)
        QTest.mousePress(self.view, LEFT, pos=p)
        QTest.mouseMove(self.view, mid)
        self.assertEqual(self.view.edge_mode, "home")
        QTest.mouseRelease(self.view, LEFT, pos=mid)
        self.assertEqual(self.events, [("home",)])
        self.events.clear()
        QTest.mousePress(self.view, LEFT, pos=p)
        QTest.mouseMove(self.view, mid)
        hold = self.view.edge_rest
        self.assertEqual(hold.interval(), 170)
        self.assertTrue(QSignalSpy(hold.timeout).wait(2000))
        self.assertEqual(self.view.edge_mode, "switcher")
        self.view.grab()
        QTest.mouseRelease(self.view, LEFT, pos=mid)
        self.assertEqual(self.events, [("switcher",)])
        self.events.clear()
        QTest.mousePress(self.view, LEFT, pos=p)
        QTest.mouseMove(self.view, mid)
        QTest.mouseMove(self.view, p)
        QTest.mouseRelease(self.view, LEFT, pos=p)
        self.assertEqual(self.events, [])
        QTest.mouseClick(self.view, LEFT, pos=p)
        self.assertEqual([e[0] for e in self.events], ["down", "up"])
        self.events.clear()
        QTest.mousePress(self.view, LEFT, pos=p)
        QTest.mouseMove(self.view, p + QPoint(88, -1))
        QTest.mouseRelease(self.view, LEFT, pos=p + QPoint(96, -1))
        self.assertEqual([e[0] for e in self.events], ["down", "move", "up"])

    def test_paste_menu_and_ctrl_v(self):
        self.live()
        mime = QMimeData()
        mime.setText("테스트")
        with patch("iphonedesk.ui.window.QGuiApplication") as gui:
            gui.clipboard.return_value.mimeData.return_value = mime
            QTest.keyClick(self.view, K.Key_V, CTRL)
            self.assertEqual(self.events, [("clipboard", "테스트")])
            QTest.keyClick(self.view, K.Key_V, CTRL)
            self.assertEqual(len(self.events), 1)
            self.window.transfer_result(True, "ok")
            menu = self.window.make_menu()
            inputs = next(a.menu() for a in menu.actions() if a.menu())
            action = next(a for a in inputs.actions() if a.text().startswith("PC에서 붙여넣기"))
            action.trigger()
            menu.deleteLater()
            self.assertEqual(self.events[-1], ("clipboard", "테스트"))
            self.window.transfer_result(True, "ok")
            self.window.copy_only()
            self.assertEqual(self.events[-1], ("copy", "테스트"))

    def test_custom_caption_and_navigation(self):
        self.live()
        self.assertTrue(self.window.windowFlags() & Qt.WindowType.FramelessWindowHint)
        self.assertTrue(
            {16, 24, 32, 48, 64, 128, 256} <= {size.width() for size in icon("logo").availableSizes()}
        )
        for width in (322, 363, 364, 446, 500, 516, 517, 743, 920, 1920):
            self.window.resize(width, 620)
            self.app.processEvents()
            self.assertLessEqual(self.window.close_btn.geometry().right(), self.window.width())
            self.assertGreaterEqual(
                self.window.brand.width(), self.window.brand.fontMetrics().horizontalAdvance("iPhoneDesk")
            )
            buttons = (
                self.window.bell_btn,
                self.window.control_center_btn,
                self.window.home_btn,
                self.window.switch_btn,
                self.window.text_btn,
            )
            centers = [b.mapTo(self.window.bottom, b.rect().center()) for b in buttons]
            xs = [p.x() for p in centers]
            gaps = [right - left for left, right in pairwise(xs)]
            self.assertGreaterEqual(min(gaps), 48)
            self.assertLessEqual(max(gaps) - min(gaps), 1)
            self.assertLessEqual(max(gaps), 100)
            self.assertEqual(len({p.y() for p in centers}), 1)
            self.assertLessEqual(abs(xs[2] - self.window.bottom.rect().center().x()), 1)
        menu = self.window.make_menu()
        next(a for a in menu.actions() if a.text().startswith("화면 회전")).trigger()
        self.assertEqual(self.window.offset, 90)
        self.assertFalse(self.events)
        menu.deleteLater()

    def test_narrow_window_keeps_phone_proportions_and_reachable_controls(self):
        self.live()
        w = self.window
        w.resize(100, 100)
        self.assertEqual(w.size().toTuple(), (260, 442))
        buttons = (w.bell_btn, w.control_center_btn, w.home_btn, w.switch_btn, w.text_btn)
        for width, height in ((260, 442), (274, 596), (275, 595), (322, 595), (446, 969), (260, 442)):
            with self.subTest(width=width):
                w.resize(width, height)
                view, frame, _, taps = self.video_geometry()
                self.assertEqual(w.size().toTuple(), (width, height))
                self.assertLessEqual(w.minimumSizeHint().width(), width)
                self.assertEqual(view.width(), width - w.sidebar.width())
                self.assertAlmostEqual(frame.width() / frame.height(), 402 / 874)
                self.assertAlmostEqual(frame.width(), min(view.width(), view.height() * 402 / 874))
                self.assertEqual(taps[1], hid(0.5, 0.5, 0))
                self.assertTrue(w.mark.isVisible())
                self.assertFalse(w.mark.pixmap().isNull())
                self.assertLess(w.mark.geometry().right(), w.brand.x())
                self.assertLess(w.brand.geometry().right(), w.dot.x())
                self.assertLess(w.dot.geometry().right(), w.pin.x())
                self.assertGreaterEqual(w.brand.width(), w.brand.sizeHint().width())
                sidebar = (
                    w.capture_btn, w.record_btn, *w.phone_buttons, w.stop_btn, w.ai_btn, w.hide_sidebar_btn
                )
                for group in (w.caption_buttons, buttons, sidebar):
                    for control in group:
                        self.assertTrue(control.isVisible() and control.isEnabled())
                        self.assertTrue(control.parentWidget().rect().contains(control.geometry()))
                        self.assertIs(w.childAt(control.mapTo(w, control.rect().center())), control)
                    for left, right in pairwise(group):
                        self.assertFalse(left.geometry().intersects(right.geometry()))
                for control in buttons:
                    self.assertGreaterEqual(control.width(), 36)
                    if width >= 322:
                        self.assertEqual(control.width(), 48)

    def test_native_window_resizes_and_can_snap(self):
        if self.app.platformName() != "windows":
            self.skipTest("Requires a Win32 window")
        import ctypes
        from ctypes import wintypes

        hwnd = ctypes.c_void_p(int(self.window.winId()))
        style = ctypes.windll.user32.GetWindowLongW(hwnd, -16)
        self.assertTrue(style & 0x40000)  # WS_THICKFRAME starts the native size loop.
        self.assertTrue(style & 0x30000)  # A min/max box also makes the popup eligible for FancyZones.
        bounds = (wintypes.POINT * 5)()  # MINMAXINFO.ptMinTrackSize is the fourth POINT.
        ctypes.windll.user32.SendMessageW(hwnd, 0x24, 0, ctypes.byref(bounds))  # WM_GETMINMAXINFO
        self.assertAlmostEqual(bounds[3].x, 260 * self.window.devicePixelRatioF(), delta=1)

    def test_bell_control(self):
        kb = self.pc_focus()
        self.assertEqual(self.window.bell_btn.accessibleName(), "알림 센터")
        QTest.mouseClick(self.window.bell_btn, LEFT)
        self.assertEqual(self.events, [("notifications",)])
        self.view.pressed = True
        QTest.mouseClick(self.window.bell_btn, LEFT)
        self.view.pressed = False
        self.assertEqual(self.events, [("notifications",)])
        menu = self.window.make_menu()
        self.assertFalse(any(a.text().startswith("알림 센터") for a in menu.actions()))
        menu.deleteLater()
        QTest.keyClick(kb, K.Key_Down, CTRL)
        self.assertEqual(self.events, [("notifications",)] * 2)

    def test_control_center_is_separate_from_notifications(self):
        self.live()
        button = self.window.control_center_btn
        self.assertEqual(button.accessibleName(), "제어 센터")
        QTest.mouseClick(button, LEFT)
        self.assertFalse(self.window.isFullScreen())
        self.window.set_language("en")
        self.assertEqual(button.accessibleName(), "Control Center")
        self.view.pressed = True
        QTest.mouseClick(button, LEFT)
        self.view.pressed = False
        self.assertEqual(self.events, [("control_center",)])

    def video_geometry(self):
        self.app.processEvents()
        self.view.grab()  # Force paintEvent to refresh the video and hit-test rectangles.
        rect = self.view.rect_on_screen
        self.assertFalse(rect.isEmpty())
        taps = tuple(
            self.view.local(pos)
            for pos in (rect.topLeft() + QPoint(9, 12), rect.center(), rect.bottomRight() - QPoint(17, 38))
        )
        return self.view.geometry(), rect, self.view.turn, taps

    def assert_overlay(self):
        bar = self.window.input_bar.geometry()
        area = self.view.geometry()
        self.assertTrue(area.contains(bar))
        self.assertGreater(bar.height(), 0)
        self.assertLessEqual(bar.width(), 516)
        self.assertLessEqual(abs(area.center().x() - bar.center().x()), 1)
        self.assertTrue(12 <= area.bottom() - bar.bottom() <= 28)
        self.assertIs(self.window.childAt(QPoint(bar.center().x(), area.bottom() - 5)), self.view)
        self.assertFalse(bar.intersects(self.window.bottom.geometry()))

    def test_ime_overlay_preserves_video_touch_coordinates_title_and_controls(self):
        kb = self.pc_focus()
        for width, height in ((322, 442), (364, 720), (446, 969), (920, 620)):
            with self.subTest(width=width):
                self.window.resize(width, height)
                before = self.video_geometry()
                self.assertEqual(self.window.input_bar.height(), 0)
                header = self.window.head.grab().toImage()
                buttons = self.window.bottom.geometry()
                self.ime(pre="한")
                self.assertEqual(self.video_geometry(), before)
                self.assert_overlay()
                self.assertEqual(self.window.head.grab().toImage(), header)
                self.assertTrue(self.window.brand.isVisible() and self.window.dot.isVisible())
                self.assertEqual(self.window.bottom.geometry(), buttons)
                self.assertGreater(kb.width(), 200)
                self.assertTrue(kb.hasFocus())
                self.ime("한")
                self.assertTrue(kb.flush())
                self.assertEqual(self.events.pop(), ("typing", "한"))
                # No empty field over the phone while a paste is in flight.
                self.assertEqual(self.window.input_bar.height(), 0)
                self.assertEqual(self.video_geometry(), before)
                kb.result(True, "")
                self.assertEqual(self.video_geometry(), before)
                self.assertTrue(kb.hasFocus())
        self.assertEqual(self.events, [])

    def test_preview_and_manual_editor_use_the_same_overlay_without_reflow(self):
        kb = self.pc_focus()
        before = self.video_geometry()
        QTest.keyClicks(kb, "Seoul")
        self.assertEqual(self.video_geometry(), before)
        self.assert_overlay()
        overlay = self.window.input_bar.geometry()
        self.assertTrue(kb.flush())
        self.engine.input_result.emit(self.engine.generation, "typing", True, "")
        self.assertEqual(self.window.input_bar.height(), 0)
        self.ime(pre="ㅅ")
        self.assertEqual(self.window.input_bar.geometry(), overlay)
        self.assertEqual(self.video_geometry(), before)
        QTest.keyClick(kb, K.Key_Escape)
        self.assertEqual(self.window.input_bar.height(), 0)
        QTest.keyClicks(kb, "hi")
        QTest.keyClick(kb, K.Key_K, CTRL)
        self.assertEqual(self.video_geometry(), before)
        self.assertEqual(self.window.input_bar.geometry(), overlay)
        self.assertTrue(kb.isHidden() and self.window.field.hasFocus())
        self.assertIs(self.view.focusProxy(), self.window.field)
        self.assertEqual(self.events, [("typing", "Seoul"), ("typing", "hi")])
        self.engine.input_result.emit(self.engine.generation, "typing", True, "")
        QTest.keyClicks(self.window.field, "draft")
        QTest.keyClick(self.window.field, K.Key_Escape)
        self.assertEqual(self.video_geometry(), before)
        self.assertTrue(kb.hasFocus())
        self.assertEqual(self.window.input_bar.height(), 0)
        self.assertIs(self.view.focusProxy(), kb)
        self.assertEqual(self.window.field.text(), "draft")
        self.assertEqual(len(self.events), 2)

    def test_overlay_clicks_do_not_reach_the_phone_and_clear_area_is_restored(self):
        kb = self.pc_focus()
        before = self.video_geometry()
        QTest.keyClicks(kb, "hello")
        self.app.processEvents()
        pos = self.window.input_bar.geometry().center()
        self.assertIs(self.window.childAt(pos), kb)
        QTest.mouseClick(self.window.childAt(pos), LEFT)
        self.assertFalse(self.events)
        QTest.keyClick(kb, K.Key_Escape)
        self.assertEqual(self.video_geometry(), before)
        self.assertIs(self.window.childAt(pos), self.view)
        QTest.mouseClick(self.window.text_btn, LEFT)
        self.app.processEvents()
        self.assertIs(self.window.childAt(pos), self.window.field)
        QTest.mouseClick(self.window.childAt(pos), LEFT)
        self.assertFalse(self.events)
        QTest.keyClick(self.window.field, K.Key_Escape)
        self.assertEqual(self.video_geometry(), before)
        self.assertIs(self.window.childAt(pos), self.view)
        local = self.view.mapFrom(self.window, pos)
        QTest.mouseClick(self.view, LEFT, pos=local)
        self.assertEqual(self.events, [("down", self.view.local(local)), ("up", self.view.local(local))])

    def test_overlay_during_drag_does_not_shift_the_contact_or_cancel_the_gesture(self):
        kb = self.pc_focus()
        before = self.video_geometry()
        pos = self.view.rect_on_screen.center().toPoint()
        QTest.mousePress(self.view, LEFT, pos=pos)
        self.ime(pre="ㅎ")
        self.assertTrue(self.view.pressed)
        self.assertEqual(self.video_geometry(), before)
        self.assert_overlay()
        QTest.keyClick(kb, K.Key_Escape)
        self.assertEqual(self.window.input_bar.height(), 0)
        self.assertEqual(self.video_geometry(), before)
        QTest.mouseRelease(self.view, LEFT, pos=pos)
        self.assertEqual(self.events, [("down", self.view.local(pos)), ("up", self.view.local(pos))])

    def test_overlay_follows_real_resizes_and_does_not_change_rotation(self):
        kb = self.pc_focus()
        for angle, width, height in ((90, 950, 490), (270, 424, 725), (180, 322, 442), (0, 800, 670)):
            with self.subTest(angle=angle):
                self.ime(pre="ㄱ")
                self.window.offset = angle
                self.window.resize(width, height)
                self.view.update()
                current = self.video_geometry()
                self.assertEqual(self.view.turn, angle)
                self.assert_overlay()
                QTest.keyClick(kb, K.Key_Escape)
                self.assertEqual(self.window.input_bar.height(), 0)
                self.assertEqual(self.video_geometry(), current)
                self.window.compose()
                self.assertEqual(self.video_geometry(), current)
                self.assert_overlay()
                self.window.hide_editor()
                self.assertEqual(self.video_geometry(), current)
        self.assertFalse(self.events)

    def test_end_sharing_has_no_shortcut_and_still_works_in_both_languages(self):
        self.assertNotIn("Ctrl+Shift+Space", {s.key().toString() for s in self.window.shortcuts})
        self.window.picker.show_phones(0, [wireless.Phone(device_hash("test"), "Example", True)], "")
        QTest.keyClick(self.window, K.Key_Space, CTRL | SHIFT)
        self.assertFalse(self.engine.enabled)
        kb = self.pc_focus()
        gen = self.engine.generation
        for code, label in (("ko", "화면 공유 종료"), ("en", "Stop sharing")):
            self.window.set_language(code)
            menu = self.window.make_menu()
            stop = next(a for a in menu.actions() if a.text() == label)
            self.assertTrue(stop.shortcut().isEmpty())
            menu.deleteLater()
            QTest.keyClick(kb, K.Key_Space, CTRL | SHIFT)
            self.assertTrue(self.engine.enabled and self.engine.running)
            self.assertEqual(self.engine.generation, gen)

    def test_disconnecting_clears_overlay_and_pending_composition(self):
        kb = self.pc_focus()
        self.ime("서", "울")
        self.app.processEvents()
        self.assert_overlay()
        self.window.toggle()
        self.app.processEvents()
        self.assertEqual(self.window.input_bar.height(), 0)
        self.assertTrue(kb.isHidden() and self.window.composer.isHidden())
        self.assertFalse(kb.sent)
        self.assertFalse(kb.text() or kb.preedit)
        self.assertFalse(self.events)

    def test_explicit_menu_stop_disconnects(self):
        self.live()
        menu = self.window.make_menu()
        stop = next(a for a in menu.actions() if a.text().startswith("화면 공유 종료"))
        stop.trigger()
        menu.deleteLater()
        self.assertFalse(self.engine.enabled)
        self.assertIsNone(self.view.history)

    def test_closing_to_the_tray_ends_share_and_restore_does_not_replay_frames(self):
        self.live()
        gen = self.engine.generation
        self.assertIsNotNone(self.view.history)
        self.engine.frames.append(video_frame())
        self.send_to_tray()
        self.app.processEvents()
        self.assertTrue(self.engine.minimized)
        self.assertFalse(self.engine.enabled or self.engine.running)
        self.assertNotEqual(self.engine.generation, gen)
        self.assertFalse(self.engine.frames)
        self.assertIsNone(self.view.history)
        self.assertFalse(self.window.tick.isActive())
        self.engine.status.emit(self.engine.generation, "pause", "Stopped")
        self.window.restore_window()
        self.app.processEvents()
        self.assertFalse(self.engine.minimized)
        self.assertFalse(self.engine.enabled or self.engine.running)
        self.assertIsNone(self.window.started)
        self.assertTrue(self.window.picker.isVisible())
        self.assertFalse(self.window.tick.isActive())
        self.assertIsNone(self.view.history)

    def test_minimize_keeps_the_share_until_it_ends_by_itself(self):
        self.live()
        self.assertEqual(self.window.min_btn.toolTip(), "최소화  ·  공유 유지")
        gen = self.engine.generation
        QTest.mouseClick(self.window.min_btn, LEFT)
        self.app.processEvents()
        self.assertTrue(self.engine.enabled and self.engine.running)
        self.assertFalse(self.engine.minimized)
        self.assertEqual((self.engine.generation, self.window.state), (gen, "live"))
        self.window.tick.stop()  # As after a reconnection behind a minimized window.
        self.window.toast("녹화를 저장했습니다.")
        self.assertFalse(self.window.toast_timer.isActive())
        self.engine.frames.append(video_frame())
        with patch.object(self.window.view, "frame") as shown:
            self.window.showNormal()
            shown.assert_called_once()  # Before any approval can copy the picture.
        self.assertTrue(self.window.toast_timer.isActive())
        self.app.processEvents()
        self.assertTrue(self.window.tick.isActive() and self.engine.running)
        # A Windows lock still ends the share, and nothing scans until the window is back.
        self.window.showMinimized()
        self.app.processEvents()
        self.window.revoke_session()
        self.assertFalse(self.engine.enabled)
        self.engine.status.emit(self.engine.generation, "pause", "Stopped")
        self.assertTrue(self.engine.minimized)
        self.window.showNormal()
        self.app.processEvents()
        self.assertFalse(self.engine.minimized)

    def test_maximize_and_fullscreen(self):
        self.pc_focus()
        QTest.mouseClick(self.window.max_btn, LEFT)
        self.app.processEvents()
        self.assertTrue(self.window.isMaximized())
        QTest.keyClick(self.window, K.Key_F11)
        self.app.processEvents()
        self.assertTrue(self.window.isFullScreen())
        self.assert_offscreen(self.window)
        # WA_DontShowOnScreen has no native placement. Check Qt's requested
        # restore state before the platform processes its hidden-window events.
        QTest.keyClick(self.window, K.Key_F11)
        self.assertTrue(self.window.isMaximized())
        QTest.mouseDClick(self.window.head, LEFT)
        self.app.processEvents()
        self.assertFalse(self.window.isMaximized())
        self.assertTrue(self.engine.enabled)

    def test_closing_to_the_tray_cancels_connection_and_retries_even_if_live_status_is_queued(self):
        self.engine.auto_reconnect = True
        for retry in (0, 1):
            with self.subTest(retry=retry):
                self.engine.change(True, "wifi", device_hash("test"))
                self.engine.retry = retry
                gen = self.engine.generation
                self.window.status("loading", "Wi-Fi")
                self.send_to_tray()
                self.app.processEvents()
                self.assertTrue(self.engine.minimized)
                self.assertFalse(self.engine.enabled or self.engine.running)
                self.assertEqual(self.engine.retry, 0)
                self.engine.status.emit(gen, "live", "Wi-Fi")
                self.assertNotEqual(self.window.state, "live")
                self.assertFalse(self.window.tick.isActive())
                self.assertIsNone(self.view.history)
                self.window.revoke_session()  # A Windows lock during shutdown is harmless.
                self.window.restore_window()
                self.app.processEvents()
                self.assertFalse(self.engine.enabled or self.engine.running)
                self.assertTrue(self.engine.auto_reconnect)

    def test_minimize_blocks_shortcuts_and_discards_drafts(self):
        kb = self.pc_focus()
        self.ime("서울", "ㅅ")
        self.assertTrue(kb.text() and kb.preedit)
        self.window.showMinimized()
        self.app.processEvents()
        with patch("iphonedesk.ui.window.QGuiApplication") as gui:
            self.window.home()
            self.window.paste()
            self.window.switcher()
            self.window.notifications()
            self.window.control_center()
            self.window.reset_input()
            kb.auto_send()
            gui.clipboard.assert_not_called()
        self.assertFalse(kb.text() or kb.preedit)
        self.assertFalse(kb.timer.isActive())
        self.window.showNormal()
        self.app.processEvents()
        kb.auto_send()
        self.assertFalse(kb.text() or kb.preedit)
        self.assertEqual(self.events, [])
        self.assertTrue(self.engine.enabled)


if __name__ == "__main__":
    unittest.main(verbosity=2)
