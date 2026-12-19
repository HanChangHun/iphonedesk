"""Test the update menus and a disposable Windows Startup folder, never the user's."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import pythoncom
from win32com.shell import shell

from iphonedesk import updates
from iphonedesk.ui import startup, taskbar
from iphonedesk.updates import available as list_available
from tests.fixtures import WindowTestCase


class PreferenceTests(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.tmp = Path(self.enterContext(TemporaryDirectory()))
        self.startup = self.tmp / "시작 프로그램"
        self.startup.mkdir()
        self.link = self.startup / "iPhone Desk.lnk"
        self.home = self.tmp / "iPhone Desk"
        self.home.mkdir()
        self.exe = self.home / "iPhone Desk.exe"
        self.exe.touch()
        self.folder = self.enterContext(patch.object(startup, "startup_folder", return_value=self.startup))
        self.enterContext(patch.object(startup, "INSTALL", self.home))
        self.active = self.enterContext(patch.object(updates, "installed", return_value=True))
        self.enterContext(patch.object(updates.QTimer, "singleShot"))
        self.open_window((322, 442))
        self.settings.value.side_effect = lambda name, default=None, **_: default
        self.auto = self.enterContext(patch.object(updates, "check", return_value=""))
        self.lookup = self.enterContext(patch.object(updates, "available", return_value="1.2.0"))
        self.launch = self.enterContext(patch.object(updates, "launch"))
        self.browser = self.enterContext(patch.object(updates.QDesktopServices, "openUrl", return_value=True))

    def controller(self, *, portable=False):
        self.window.updater = updates.Updates(self.window, portable=portable)
        return self.window.updater

    def actions(self, name="업데이트"):
        menu = self.window.make_menu()
        self.addCleanup(menu.deleteLater)
        top = {a.text(): a for a in menu.actions()}
        box = top[name].menu()
        self.assertLessEqual(menu.sizeHint().width(), 322)
        self.assertLessEqual(box.sizeHint().width(), 322)
        return top, {a.text(): a for a in box.actions()}

    def test_start_with_windows_defaults_off_and_targets_stable_launcher(self):
        self.controller()
        top, options = self.actions()
        self.assertTrue(options["자동 업데이트"].isChecked())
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
        other = self.tmp / "iPhone Desk.exe"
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
        self.assertNotIn("자동 업데이트", options)
        self.assertIn("지금 확인", options)
        self.assertIn("GitHub에서 보기", options)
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
        self.lookup.assert_called_once_with()
        self.browser.assert_not_called()
        self.window.set_language("en")
        _, options = self.actions("Updates")
        options["View on GitHub  v1.2.0"].trigger()
        self.assertEqual(
            self.browser.call_args.args[0].toString(),
            "https://github.com/HanChangHun/iphonedesk/releases/tag/v1.2.0",
        )
        u.apply_on_exit()
        self.auto.assert_not_called()
        self.launch.assert_not_called()
        self.assertFalse(u.ready or u.requested)
        self.assertNotIn("updates/last", [c.args[0] for c in self.settings.setValue.call_args_list])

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
        self.assertEqual(
            self.browser.call_args.args[0].toString(),
            "https://github.com/HanChangHun/iphonedesk/releases/latest",
        )
        self.window.closing = True
        u.open_release()
        self.browser.assert_called_once()
        self.window.closing = False

    def test_portable_query_uses_only_the_release_list(self):
        get = Mock(
            return_value=json.dumps(
                [
                    {"tag_name": "v1.2.0", "draft": False},
                    {"tag_name": "v2.0.0", "draft": False, "prerelease": True},
                    {"tag_name": "v3.0.0", "draft": True},
                ]
            ).encode()
        )
        with patch.object(updates, "stage") as stage:
            self.assertEqual(list_available("1.1.0", get), "1.2.0")
            get.assert_called_once_with(updates.LIST, 512 * 1024)
            stage.assert_not_called()

    def test_installed_check_still_verifies_stages_and_applies_on_exit(self):
        u = self.controller()
        self.auto.return_value = "1.2.0"
        with patch.object(updates.threading, "Thread") as thread:
            self.actions()[1]["지금 확인"].trigger()
            thread.call_args.kwargs["target"]()
        self.app.processEvents()
        self.auto.assert_called_once_with()
        self.lookup.assert_not_called()
        self.assertTrue(u.requested)
        self.assertIn("종료 시 설치 예정", self.actions()[1])
        u.apply_on_exit()
        self.launch.assert_called_once()
