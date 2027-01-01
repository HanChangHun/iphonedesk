"""Test menu preferences and startup with disposable profiles and shortcuts."""

import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError

import pythoncom
from PySide6.QtCore import QSettings
from win32com.shell import shell

from iphonedesk import updates
from iphonedesk.engine import Engine
from iphonedesk.ui import startup, taskbar
from iphonedesk.ui.window import Window
from tests.fixtures import WindowTestCase


class KeyboardPreferenceTests(WindowTestCase):
    def test_pc_keyboard_defaults_on_and_remembers_the_menu_choice(self):
        profile = str(Path(self.enterContext(TemporaryDirectory())) / "window.ini")
        self.open_window()
        self.window.settings = QSettings(profile, QSettings.Format.IniFormat)
        self.engine.enabled = self.engine.running = True
        self.window.status("live", "USB")
        settings = self.window.settings_actions()
        self.addCleanup(settings.deleteLater)
        keyboard = next(a for a in settings.actions() if a.text() == "PC 키보드로 입력")
        self.assertTrue(keyboard.isChecked())
        keyboard.trigger()
        self.assertFalse(self.window.pc_mode)
        self.window.settings.sync()
        saved = QSettings(profile, QSettings.Format.IniFormat)
        with patch("iphonedesk.ui.window.QSettings", return_value=saved):
            restored = Window(Engine())
        self.addCleanup(restored.deleteLater)
        self.assertFalse(restored.pc_mode)


class PreferenceTests(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.tmp = Path(self.enterContext(TemporaryDirectory()))
        self.startup = self.tmp / "시작 프로그램"
        self.startup.mkdir()
        self.link = self.startup / "iPhoneDesk.lnk"
        self.home = self.tmp / "iPhoneDesk"
        self.home.mkdir()
        self.exe = self.home / "iPhoneDesk.exe"
        self.exe.touch()
        self.folder = self.enterContext(patch.object(startup, "startup_folder", return_value=self.startup))
        self.enterContext(patch.object(startup, "INSTALL", self.home))
        self.active = self.enterContext(patch.object(updates, "installed", return_value=True))
        self.enterContext(patch.object(updates.QTimer, "singleShot"))
        self.open_window((322, 442))
        self.settings.value.side_effect = lambda name, default=None, **_: default
        self.enterContext(patch.object(updates, "VERSION", "1.2.0"))
        self.auto = self.enterContext(patch.object(updates, "offer", return_value="1.3.0"))
        self.download = self.enterContext(patch.object(updates, "check", return_value="1.3.0"))
        self.lookup = self.enterContext(patch.object(updates, "portable_offer", return_value="2.0.1"))
        self.launch = self.enterContext(patch.object(updates, "launch"))
        self.browser = self.enterContext(patch.object(updates.QDesktopServices, "openUrl", return_value=True))

    def controller(self, *, portable=False):
        self.window.updater = updates.Updates(self.window, portable=portable)
        return self.window.updater

    def actions(self, name="업데이트"):
        menu = self.window.settings_actions()
        self.addCleanup(menu.deleteLater)
        top = {a.text(): a for a in menu.actions()}
        box = top[name].menu()
        self.assertLessEqual(menu.sizeHint().width(), 322)
        self.assertLessEqual(box.sizeHint().width(), 322)
        return top, {a.text(): a for a in box.actions()}

    def test_start_with_windows_defaults_off_and_targets_stable_launcher(self):
        self.controller()
        top, options = self.actions()
        self.assertTrue(options["업데이트 자동 확인"].isChecked())
        self.assertIn("지금 확인", options)
        self.assertFalse(top["Windows 로그인 시 실행"].isChecked())
        self.assertFalse(self.link.exists())
        top["Windows 로그인 시 실행"].trigger()
        self.assertTrue(startup.setting())
        shell_link = pythoncom.CoCreateInstance(
            shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink
        )
        shell_link.QueryInterface(pythoncom.IID_IPersistFile).Load(str(self.link))
        self.assertEqual(Path(shell_link.GetPath(shell.SLGP_RAWPATH)[0]), self.exe)
        self.assertEqual(shell_link.GetArguments(), "")
        del shell_link
        self.window.set_language("en")
        self.engine.enabled = self.engine.running = True
        self.window.status("live", "Wi-Fi")
        top, options = self.actions("Updates")
        self.assertTrue(top["Start with Windows"].isChecked())
        self.assertIn("Check now", options)
        top["Start with Windows"].trigger()
        self.assertFalse(self.link.exists())
        self.assertFalse(self.engine.thread.is_alive())

    def test_startup_refuses_existing_foreign_links_and_inactive_versions(self):
        other = self.tmp / "iPhoneDesk.exe"
        other.touch()
        taskbar.shortcut(self.link, other)
        original = self.link.read_bytes()
        for enabled in (None, True, False):
            with self.assertRaises(ValueError):
                startup.setting(enabled)
        self.assertEqual(self.link.read_bytes(), original)
        self.controller()
        self.assertFalse(self.actions()[0]["자동 실행 설정 불가"].isEnabled())
        self.link.unlink()
        self.active.return_value = False
        with self.assertRaises(ValueError):
            startup.setting(True)
        self.assertFalse(self.link.exists())

    def test_startup_error_restores_the_previous_checkbox_state(self):
        self.controller()
        top, _ = self.actions()
        item = top["Windows 로그인 시 실행"]
        with patch.object(taskbar, "shortcut", side_effect=OSError):
            item.trigger()
        self.assertFalse(item.isChecked())
        self.assertEqual(list(self.startup.iterdir()), [])
        self.assertIn("변경할 수 없습니다", self.window.message.text())

    def test_existing_startup_choice_survives_the_launcher_rename(self):
        legacy = self.home / taskbar.LEGACY_LAUNCHER
        legacy.touch()
        old = self.startup / legacy.with_suffix(".lnk").name
        with patch.object(taskbar, "LAUNCHER", legacy.name), patch.object(taskbar, "LINK", old.name):
            taskbar.shortcut(old, legacy)
        self.assertTrue(startup.setting())
        self.assertTrue(startup.setting(True))
        self.assertFalse(self.link.exists())
        self.assertFalse(startup.setting(False))
        self.assertFalse(old.exists())
        self.assertTrue(startup.setting(True))
        self.assertTrue(taskbar.registered(self.link, self.exe))
        self.assertEqual(list(self.startup.iterdir()), [self.link])

    def test_portable_is_manual_and_never_changes_installed_preferences(self):
        self.active.return_value = False
        u = self.controller(portable=True)
        self.settings.reset_mock()
        u.due()
        u.start()
        u.toggle(True)
        self.assertFalse(u.enabled)
        self.assertFalse(hasattr(u, "timer"))
        self.lookup.assert_not_called()
        top, options = self.actions()
        self.assertNotIn("Windows 로그인 시 실행", top)
        self.assertNotIn("업데이트 자동 확인", options)
        self.assertIn("지금 확인", options)
        self.assertFalse(options["GitHub에서 보기"].isEnabled())
        self.assertTrue(any("포터블" in name for name in options))
        self.folder.assert_not_called()
        with patch.object(updates.threading, "Thread") as thread:
            options["지금 확인"].trigger()
            self.assertTrue(u.busy)
            self.assertFalse(self.actions()[1]["확인 중…"].isEnabled())
            u.start(True)
            thread.assert_called_once()
            thread.call_args.kwargs["target"]()
        self.app.processEvents()
        self.assertFalse(u.busy)
        self.lookup.assert_called_once_with(previews=False)
        self.browser.assert_not_called()
        self.window.set_language("en")
        _, options = self.actions("Updates")
        options["View on GitHub  v2.0.1"].trigger()
        self.assertEqual(
            self.browser.call_args.args[0].toString(),
            "https://github.com/HanChangHun/iphonedesk/releases/tag/v2.0.1",
        )
        u.install()
        self.download.assert_not_called()
        self.auto.assert_not_called()
        self.launch.assert_not_called()
        self.assertIsNone(u.banner)
        self.assertNotIn("updates/last", [c.args[0] for c in self.settings.setValue.call_args_list])

    def test_previews_are_off_until_the_user_turns_them_on_or_installs_one(self):
        self.window.settings = QSettings(str(self.tmp / "previews.ini"), QSettings.Format.IniFormat)
        u = self.controller()
        self.assertFalse(self.actions()[1]["시험판도 받기"].isChecked())
        self.assertFalse(self.window.settings.contains("updates/previews"))
        u.complete("1.3.0", True, False, 0)
        with patch.object(updates.threading, "Thread") as thread:
            self.actions()[1]["시험판도 받기"].trigger()
            self.assertEqual((u.previews, u.offered), (True, ""))
            thread.call_args.kwargs["target"]()  # Look again at once.
        self.app.processEvents()
        self.auto.assert_called_once_with(previews=True)
        self.assertEqual(u.offered, "1.3.0")
        with patch.object(updates.threading, "Thread") as thread:
            u.install()
            thread.call_args.kwargs["target"]()
            self.app.processEvents()
        self.launch.assert_called_once_with("1.2.0", updates.CACHE, updates.INSTALL, "1.3.0", True)
        u.timer.stop()
        self.assertTrue(self.controller().previews)
        with patch.object(updates.threading, "Thread"):
            self.window.updater.toggle_previews(False)
        # A preview installed by hand never overrides that choice, but counts as one without it.
        with patch.object(updates, "VERSION", "1.3.0-rc.1"):
            self.assertFalse(self.controller().previews)
            self.window.settings.remove("updates/previews")
            self.assertTrue(self.controller().previews)
        self.assertTrue(self.controller().previews)  # The final version keeps it.

    def test_portable_handles_no_new_version_and_failure(self):
        u = self.controller(portable=True)
        for ok, expected in [
            (True, "새 버전이 없습니다."),
            (False, "업데이트를 확인하지 못했습니다. 잠시 후 다시 시도하세요."),
        ]:
            for language in ("ko", "en"):
                self.window.set_language(language)
                u.complete("", ok, True, 0)
                self.assertEqual(self.window.message.text(), self.window.ui(expected))
        u.offered = "../../unexpected"
        u.open_release()
        self.browser.assert_not_called()
        u.offered = "2.0.1"
        self.window.closing = True
        u.open_release()
        self.browser.assert_not_called()
        self.window.closing = False

    def test_failed_portable_recheck_clears_the_previous_offer_and_never_opens_latest(self):
        u = self.controller(portable=True)
        u.offered = "2.0.1"
        previous = self.actions()[1]["GitHub에서 보기  v2.0.1"]
        self.lookup.side_effect = updates.InvalidSignature
        with patch.object(updates.threading, "Thread") as thread:
            u.start(True)
            previous.trigger()
            self.browser.assert_not_called()
            thread.call_args.kwargs["target"]()
        self.app.processEvents()
        self.assertFalse(u.offered)
        self.assertFalse(self.actions()[1]["GitHub에서 보기"].isEnabled())
        self.assertIn("확인하지 못했습니다", self.window.message.text())
        previous.trigger()
        self.browser.assert_not_called()
        self.download.assert_not_called()
        self.launch.assert_not_called()

    def test_portable_recheck_cannot_redirect_a_previous_menu_action(self):
        u = self.controller(portable=True)
        u.offered = "2.0.1"
        previous = self.actions()[1]["GitHub에서 보기  v2.0.1"]
        self.lookup.return_value = "2.0.2"
        with patch.object(updates.threading, "Thread") as thread:
            u.start(True)
            thread.call_args.kwargs["target"]()
        self.app.processEvents()
        previous.trigger()
        self.browser.assert_not_called()
        self.actions()[1]["GitHub에서 보기  v2.0.2"].trigger()
        self.browser.assert_called_once()
        self.assertTrue(self.browser.call_args.args[0].toString().endswith("/releases/tag/v2.0.2"))

    def test_portable_rate_limit_blocks_old_offer_and_retries_only_on_request(self):
        u = self.controller(portable=True)
        u.offered = "2.0.1"
        previous = self.actions()[1]["GitHub에서 보기  v2.0.1"]
        self.lookup.side_effect = [HTTPError(updates.LIST, 429, "Limited", {}, None), "2.0.2"]
        with (
            patch.object(updates.time, "time", return_value=1_800_000_000) as clock,
            patch.object(updates.threading, "Thread") as thread,
        ):
            u.start(True)
            thread.call_args.kwargs["target"]()
            self.app.processEvents()
            self.assertFalse(u.busy or u.installing or u.offered)
            self.assertIn("잠시 후", self.window.message.text())
            previous.trigger()
            self.browser.assert_not_called()
            self.assertFalse(self.actions()[1]["GitHub에서 보기"].isEnabled())
            u.start(True)
            clock.return_value += 60
            u.due()
            thread.assert_called_once()
            self.lookup.assert_called_once_with(previews=False)
            u.start(True)
            self.assertEqual(thread.call_count, 2)
            thread.call_args.kwargs["target"]()
            self.app.processEvents()
            self.assertEqual(u.offered, "2.0.2")
            self.assertEqual(self.lookup.call_count, 2)
        self.auto.assert_not_called()
        self.download.assert_not_called()
        self.launch.assert_not_called()

    def test_manual_check_only_offers_and_normal_close_never_installs(self):
        u = self.controller()
        u.toggle(False)
        with patch.object(updates.threading, "Thread") as thread:
            self.actions()[1]["지금 확인"].trigger()
            thread.call_args.kwargs["target"]()
        self.app.processEvents()
        self.auto.assert_called_once_with(previews=False)
        self.lookup.assert_not_called()
        self.assertTrue(u.banner.isVisible())
        self.assertIn("v1.3.0", u.banner.version.text())
        self.assertEqual(u.banner.install.text(), "설치 및 다시 시작")
        self.assertIn("설치 및 다시 시작  v1.3.0", self.actions()[1])
        self.window.wts = False
        self.window.close()
        self.assertTrue(self.window.closing)
        u.install()
        self.download.assert_not_called()
        self.launch.assert_not_called()

    def test_tray_checks_retry_after_failure_and_stop_on_opt_out(self):
        u = self.controller()
        self.window.engine.set_minimized(True)
        self.window.hide()
        self.assertTrue(u.timer.isActive())
        self.assertEqual(u.timer.interval(), 15 * 60 * 1000)
        self.auto.side_effect = [OSError("offline"), "1.4.2"]
        with patch.object(updates.threading, "Thread") as thread:
            u.timer.timeout.emit()
            thread.call_args.kwargs["target"]()
            self.app.processEvents()
            self.assertFalse(u.busy)
            self.assertNotIn("updates/last", [c.args[0] for c in self.settings.setValue.call_args_list])
            u.timer.timeout.emit()
            thread.call_args.kwargs["target"]()
            self.app.processEvents()
            self.assertEqual(u.offered, "1.4.2")
            u.toggle(False)
            self.assertFalse(u.timer.isActive())
            u.due()
            self.assertEqual(thread.call_count, 2)
        self.assertTrue(self.window.isHidden())
        self.download.assert_not_called()
        self.launch.assert_not_called()

    def test_exhausted_quota_is_silent_automatically_and_survives_a_restart(self):
        profile = str(self.tmp / "window.ini")
        self.window.settings = QSettings(profile, QSettings.Format.IniFormat)
        reset = 1_800_000_123
        headers = {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(reset)}
        self.auto.side_effect = [HTTPError(updates.LIST, 403, "Forbidden", headers, None), "1.3.0"]
        with (
            patch.object(updates.time, "time", return_value=reset - 123) as clock,
            patch.object(updates.threading, "Thread") as thread,
        ):
            u = self.controller()
            with patch.object(self.window, "toast") as toast:
                u.due()
                thread.call_args.kwargs["target"]()
                self.app.processEvents()
                u.due()
                toast.assert_not_called()
            self.assertFalse(u.busy or u.installing or u.offered)
            u.timer.stop()
            self.window.settings = QSettings(profile, QSettings.Format.IniFormat)
            self.assertFalse(self.window.settings.contains("updates/last"))
            restored = self.controller()
            clock.return_value = reset - 1
            restored.due()
            self.actions()[1]["지금 확인"].trigger()
            message = self.window.message.text()
            self.assertIn("GitHub", message)
            self.assertIn("한도", message)
            self.assertIn(time.strftime("%H:%M:%S", time.localtime(reset)), message)
            thread.assert_called_once()
            self.auto.assert_called_once_with(previews=False)
            clock.return_value = reset
            restored.due()
            self.assertEqual(thread.call_count, 2)
            thread.call_args.kwargs["target"]()
            self.app.processEvents()
            self.assertEqual(self.auto.call_count, 2)
            self.assertEqual(restored.offered, "1.3.0")
            self.assertEqual(self.window.settings.value("updates/last", type=int), reset)
        self.download.assert_not_called()
        self.launch.assert_not_called()

    def test_install_retry_after_blocks_checks_and_clicks_until_the_deadline(self):
        u = self.controller()
        u.complete("1.3.0", True, False, 0)
        self.download.side_effect = [
            HTTPError(updates.LIST, 429, "Limited", {"Retry-After": "30"}, None),
            "1.3.0",
        ]
        reset = 1_800_000_030
        with (
            patch.object(updates.time, "time", return_value=reset - 30) as clock,
            patch.object(updates.threading, "Thread") as thread,
            patch.object(self.window, "quit_app") as quit_app,
        ):
            u.banner.install.click()
            thread.call_args.kwargs["target"]()
            self.app.processEvents()
            self.assertFalse(u.busy or u.installing)
            self.assertIn(time.strftime("%H:%M:%S", time.localtime(reset)), self.window.message.text())
            clock.return_value = reset - 1
            self.window.set_language("en")
            u.banner.install.click()
            self.assertFalse(u.busy or u.installing)
            self.assertIn("GitHub", self.window.message.text())
            self.assertIn(time.strftime("%H:%M:%S", time.localtime(reset)), self.window.message.text())
            self.assertNotIn("한도", self.window.message.text())
            u.due()
            u.start(True)
            thread.assert_called_once()
            self.auto.assert_not_called()
            self.download.assert_called_once_with(expected="1.3.0", previews=False)
            self.launch.assert_not_called()
            quit_app.assert_not_called()
            clock.return_value = reset
            u.banner.install.click()
            self.assertTrue(u.busy and u.installing)
            thread.call_args.kwargs["target"]()
            self.app.processEvents()
            self.assertEqual(self.download.call_count, 2)
            self.launch.assert_called_once_with(
                updates.VERSION, updates.CACHE, updates.INSTALL, "1.3.0", False
            )
            quit_app.assert_called_once_with()

    def test_periodic_check_does_not_redisplay_a_dismissed_version(self):
        u = self.controller()
        u.complete("1.4.2", True, False, 0)
        u.dismiss()
        u.complete("1.4.2", True, False, 0)
        self.assertTrue(u.banner.isHidden())
        u.complete("1.4.2", True, True, 0)
        self.assertTrue(u.banner.isVisible())
        u.dismiss()
        u.complete("1.4.3", True, False, 0)
        self.assertTrue(u.banner.isVisible())
        self.download.assert_not_called()

    def test_setup_steps_fit_with_an_update_banner_and_either_sidebar_setting(self):
        from iphonedesk.device import wireless
        from iphonedesk.diagnostics import Code

        w = self.window
        w.resize(260, 442)
        u = self.controller()
        u.complete("1.3.0-rc.2", True, False, 0)
        w.set_language("en")
        w.picker.show_phones(0, [], wireless.USB_HINTS[Code.TRUST])
        for hidden in (False, True, False):
            self.app.processEvents()
            self.assertTrue(u.banner.isVisible() and w.picker.intro.isVisible())
            version = u.banner.version
            self.assertGreaterEqual(version.height(), version.heightForWidth(version.width()))
            self.assertEqual(w.sidebar.isHidden(), hidden)
            for label in (*w.picker.intro.steps, w.picker.intro.usb_help, w.picker.description):
                self.assertGreaterEqual(label.height(), label.heightForWidth(label.width()))
            button = w.picker.find_btn
            self.assertTrue(w.picker.rect().contains(button.mapTo(w.picker, button.rect().bottomRight())))
            w.toggle_sidebar()

    def test_automatic_offer_dismiss_and_menu_install_quits_instead_of_hiding_to_tray(self):
        u = self.controller()
        with patch.object(updates.threading, "Thread") as thread:
            u.due()
            thread.call_args.kwargs["target"]()
        self.app.processEvents()
        self.download.assert_not_called()
        self.assertTrue(u.banner.isVisible())
        self.window.set_language("en")
        self.app.processEvents()
        self.assertEqual(u.banner.install.text(), "Install && restart")
        self.assertLessEqual(u.banner.install.geometry().right(), u.banner.dismiss.geometry().left())
        self.assertLessEqual(u.banner.dismiss.geometry().right(), self.window.width())
        u.banner.dismiss.click()
        self.assertTrue(u.banner.isHidden())
        self.window.set_language("ko")
        with (
            patch.object(updates.threading, "Thread") as thread,
            patch.object(self.window, "close") as close,
            patch.object(self.window, "quit_app") as quit_app,
        ):
            self.actions()[1]["설치 및 다시 시작  v1.3.0"].trigger()
            self.assertTrue(u.installing and u.busy)
            self.assertFalse(u.banner.install.isEnabled())
            self.assertFalse(self.actions()[1]["다운로드 중…  v1.3.0"].isEnabled())
            u.install()
            thread.assert_called_once()
            quit_app.assert_not_called()
            thread.call_args.kwargs["target"]()
            self.app.processEvents()
            self.download.assert_called_once_with(expected="1.3.0", previews=False)
            self.launch.assert_called_once_with(
                updates.VERSION, updates.CACHE, updates.INSTALL, "1.3.0", False
            )
            close.assert_not_called()
            quit_app.assert_called_once_with()

    def test_active_session_or_pending_export_prevents_restart(self):
        u = self.controller()
        u.complete("1.3.0", True, False, 0)
        self.engine.enabled = self.engine.running = True
        self.window.status("live", "Wi-Fi")
        self.assertTrue(u.banner.isHidden())
        with patch.object(updates.threading, "Thread") as thread:
            u.install()
            self.engine.enabled = self.engine.running = False
            self.window.status("pause", "")
            self.assertTrue(u.banner.isVisible())
            with patch.object(self.engine.saves, "pending", return_value=True):
                u.install()
            thread.assert_not_called()
            u.banner.install.click()
            self.engine.generation += 1
            thread.call_args.kwargs["target"]()
        self.app.processEvents()
        self.launch.assert_not_called()
        self.assertFalse(self.window.closing)

    def test_download_after_close_never_restarts(self):
        u = self.controller()
        u.complete("1.3.0", True, False, 0)
        with patch.object(updates.threading, "Thread") as thread:
            u.banner.install.click()
            self.window.closing = True
            thread.call_args.kwargs["target"]()
        self.app.processEvents()
        self.launch.assert_not_called()

    def test_failed_install_keeps_window_open_and_allows_retry(self):
        u = self.controller()
        u.complete("1.3.0", True, False, 0)
        self.download.side_effect = [ValueError(), "1.3.0", "1.3.0"]
        self.launch.side_effect = [OSError(), True]
        with (
            patch.object(updates.threading, "Thread") as thread,
            patch.object(self.window, "quit_app") as quit_app,
        ):
            for message in ("검증", "설치 프로그램", None):
                u.banner.install.click()
                thread.call_args.kwargs["target"]()
                self.app.processEvents()
                if message:
                    quit_app.assert_not_called()
                    self.assertIn(message, self.window.message.text())
                    self.assertTrue(u.banner.install.isEnabled())
            quit_app.assert_called_once_with()
