"""Run against a real, never-shown Windows HWND. No desktop automation."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import win32gui
from PySide6.QtGui import QIcon, QImage
from PySide6.QtWidgets import QApplication, QWidget
from win32com.propsys import propsys, pscon

from iphonedesk.ui import taskbar
from support import APP_NAME, LAUNCHER, LEGACY_LAUNCHER


@unittest.skipUnless(os.name == "nt", "Windows shell")
class TaskbarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_app_icon_and_relaunch_identity_survive_refresh_and_cleanup(self):
        if self.app.platformName() != "windows":
            self.skipTest("Needs the Windows Qt backend")
        w = QWidget()
        w.setWindowIcon(QIcon(str(taskbar.ROOT / "iPhoneDesk.ico")))
        hwnd = int(w.winId())

        # Windows can synthesize a fresh small HICON from the original large icon.
        def pixels():
            return [
                QImage.fromHICON(taskbar.API.GetClassLongPtrW(hwnd, key)) for key, _ in taskbar.CLASS_ICONS
            ]

        before = pixels()
        identity = taskbar.WindowIdentity(hwnd)
        shell = propsys.SHGetPropertyStoreForWindow(hwnd, propsys.IID_IPropertyStore)
        try:
            for _ in range(2):
                self.assertEqual(len(identity.icons), 2)
                self.assertEqual(shell.GetValue(pscon.PKEY_AppUserModel_ID).GetValue(), taskbar.APP_ID)
                self.assertEqual(
                    shell.GetValue(pscon.PKEY_AppUserModel_RelaunchIconResource).GetValue(),
                    taskbar.relaunch()[1],
                )
                for key, _ in taskbar.CLASS_ICONS:
                    handle = taskbar.API.GetClassLongPtrW(hwnd, key)
                    self.assertEqual(handle, identity.icons[key][1])
                    icon = QImage.fromHICON(handle)
                    self.assertFalse(icon.isNull())
                    width, height = icon.width(), icon.height()
                    self.assertEqual(icon.pixelColor(0, 0).alpha(), 0)
                    self.assertEqual(icon.pixelColor(width * 2 // 5, height * 2 // 5).alpha(), 0)
                    cursor = icon.pixelColor(width * 3 // 5, height * 3 // 5)
                    self.assertGreater(cursor.alpha(), 200)
                    self.assertGreater(cursor.blue(), cursor.green() + 40)
                identity.refresh()
        finally:
            identity.close()
            w.deleteLater()
        self.assertEqual(before, pixels())
        for key in taskbar.KEYS:
            self.assertIsNone(shell.GetValue(key).GetValue())

    def test_shortcut_and_window_share_the_same_identity(self):
        with tempfile.TemporaryDirectory(prefix="App path ") as tmp:
            exe = Path(tmp) / "iPhoneDesk.exe"
            exe.touch()
            link = exe.with_suffix(".lnk")
            taskbar.shortcut(link, exe)
            store = propsys.SHGetPropertyStoreFromParsingName(str(link), None, 0, propsys.IID_IPropertyStore)
            self.assertEqual(store.GetValue(pscon.PKEY_AppUserModel_ID).GetValue(), taskbar.APP_ID)
            del store
            with patch.object(taskbar, "INSTALL", exe.parent), patch.object(taskbar, "PORTABLE", True):
                command, icon = taskbar.relaunch()
                self.assertEqual(command, f'"{exe}"')
                self.assertEqual(icon, f"{exe},0")

    def test_start_menu_upgrade_only_replaces_our_own_legacy_shortcut(self):
        self.assertEqual(APP_NAME, "iPhoneDesk")
        self.assertEqual(taskbar.TITLE, APP_NAME)
        self.assertEqual(taskbar.LINK, "iPhoneDesk.lnk")
        self.assertEqual(LAUNCHER, "iPhoneDesk.exe")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "iPhone Desk"
            home.mkdir()
            old = home / LEGACY_LAUNCHER
            current = home / LAUNCHER
            old.touch()
            current.touch()
            legacy_link = root / old.with_suffix(".lnk").name
            with patch.object(taskbar, "LAUNCHER", old.name), patch.object(taskbar, "LINK", legacy_link.name):
                taskbar.shortcut(legacy_link, old)
            taskbar.retire_legacy_shortcut(root, home)
            self.assertTrue(legacy_link.is_file())
            taskbar.start_menu_shortcut(root, home)
            self.assertTrue(taskbar.registered(root / taskbar.LINK, current))
            taskbar.retire_legacy_shortcut(root, home)
            self.assertFalse(legacy_link.exists())
            self.assertTrue(old.exists())
            other = root / LEGACY_LAUNCHER
            other.touch()
            with patch.object(taskbar, "LAUNCHER", old.name), patch.object(taskbar, "LINK", legacy_link.name):
                taskbar.shortcut(legacy_link, other)
            before = legacy_link.read_bytes()
            taskbar.retire_legacy_shortcut(root, home)
            self.assertEqual(legacy_link.read_bytes(), before)

    def test_start_menu_does_not_overwrite_an_unrelated_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / APP_NAME
            home.mkdir()
            (home / LAUNCHER).touch()
            other = root / LAUNCHER
            other.touch()
            taskbar.shortcut(root / taskbar.LINK, other)
            with self.assertRaises(ValueError):
                taskbar.start_menu_shortcut(root, home)
            self.assertTrue(taskbar.registered(root / taskbar.LINK, other))

    def test_cannot_replace_an_unrelated_window_identity(self):
        with self.assertRaises(ValueError):
            taskbar.WindowIdentity(win32gui.GetDesktopWindow())
