"""Offline checks for the compact, closable Release Notes popup."""

import stat
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel

from iphonedesk.ui.releases import (
    AUTO_KEY,
    CURRENT,
    EXISTING_KEYS,
    RELEASES,
    SEEN_KEY,
    _auto_enabled,
    should_show_after_update,
)
from support import VERSION
from tests.fixtures import WindowTestCase


class UpgradeTests(TestCase):
    """Use a real INI file, as the portable app does, reopened as on each launch."""

    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "window.ini"

    def profile(self, **saved):
        self.path.unlink(missing_ok=True)
        settings = self.reopen()
        for key, value in saved.items():
            settings.setValue(key, value)
        settings.sync()
        return self.reopen()

    def reopen(self):
        return QSettings(str(self.path), QSettings.Format.IniFormat)

    def assert_shows_once(self, settings, current="3.0.3"):
        self.assertTrue(should_show_after_update(settings, current))
        self.assertFalse(should_show_after_update(settings, current))
        self.assertFalse(should_show_after_update(self.reopen(), current))
        self.assertEqual(self.reopen().value(SEEN_KEY), current)

    def test_profile_from_before_this_feature_shows_the_window_once(self):
        for key in EXISTING_KEYS:
            with self.subTest(key=key):
                self.assert_shows_once(self.profile(**{key: "saved"}))
        with self.subTest("empty version"):
            self.assert_shows_once(self.profile(language="ko", **{SEEN_KEY: ""}))

    def test_fresh_profile_only_records_the_version(self):
        settings = self.profile()
        self.assertFalse(should_show_after_update(settings, "3.0.3"))
        self.assertEqual(self.reopen().value(SEEN_KEY), "3.0.3")
        # Saving the window position on exit must not look like an upgrade next time.
        settings.setValue("geometry", "saved")
        settings.sync()
        self.assertFalse(should_show_after_update(self.reopen(), "3.0.3"))

    def test_only_a_newer_version_shows_the_window(self):
        for seen, current in (("3.0.2", "3.0.3"), ("3.0.9", "3.0.10"), ("3.1.0-rc.1", "3.1.0")):
            with self.subTest(seen=seen, current=current):
                self.assert_shows_once(self.profile(geometry="saved", **{SEEN_KEY: seen}), current)
        for seen, current in (("3.1.0", "3.0.3"), ("3.0.10", "3.0.9"), ("3.0.3", "3.0.3")):
            with self.subTest(seen=seen, current=current):
                settings = self.profile(geometry="saved", **{SEEN_KEY: seen})
                self.assertFalse(should_show_after_update(settings, current))
                self.assertEqual(self.reopen().value(SEEN_KEY), current)

    def test_damaged_version_is_replaced_without_showing_the_window(self):
        for seen in ("not-a-semver", " ", "3.0", ["3.0.1", "3.0.2"]):
            with self.subTest(seen=seen):
                settings = self.profile(geometry="saved", **{SEEN_KEY: seen})
                self.assertFalse(should_show_after_update(settings, "3.0.3"))
                self.assertEqual(self.reopen().value(SEEN_KEY), "3.0.3")
        for seen in (["3.0.2"], None):
            with self.subTest(seen=seen):
                settings = Mock()
                settings.contains.return_value = False
                settings.value.side_effect = lambda key, default=None, seen=seen: (
                    seen if key == SEEN_KEY else default
                )
                self.assertFalse(should_show_after_update(settings, "3.0.3"))
                settings.setValue.assert_called_once_with(SEEN_KEY, "3.0.3")

    def test_only_an_explicit_off_disables_the_window(self):
        for saved in (False, 0, "false", "False", "FALSE", "0"):
            with self.subTest(saved=saved):
                settings = self.profile(**{AUTO_KEY: saved, SEEN_KEY: "3.0.2"})
                self.assertFalse(_auto_enabled(settings))
                self.assertFalse(should_show_after_update(settings, "3.0.3"))
                self.assertEqual(self.reopen().value(SEEN_KEY), "3.0.3")
        for saved in (True, 1, "true", "1", "", "damaged", ["false", "0"], None):
            with self.subTest(saved=saved):
                settings = self.profile(**{AUTO_KEY: saved, SEEN_KEY: "3.0.2"})
                self.assertTrue(_auto_enabled(settings))
                self.assertTrue(should_show_after_update(settings, "3.0.3"))
        self.assertTrue(_auto_enabled(self.profile()))

    def test_unsaved_version_never_shows_the_window_on_every_launch(self):
        self.profile(geometry="saved", **{SEEN_KEY: "3.0.2"})
        self.path.chmod(stat.S_IREAD)
        self.addCleanup(self.path.chmod, stat.S_IREAD | stat.S_IWRITE)
        for _ in range(2):
            settings = self.reopen()
            self.assertFalse(should_show_after_update(settings, "3.0.3"))
            self.assertEqual(settings.status(), QSettings.Status.AccessError)
        for status in (QSettings.Status.AccessError, QSettings.Status.FormatError):
            with self.subTest(status=status):
                settings = Mock()
                settings.value.side_effect = lambda key, default=None: "3.0.2" if key == SEEN_KEY else default
                settings.status.return_value = QSettings.Status.NoError
                self.assertTrue(should_show_after_update(settings, "3.0.3"))
                settings.status.return_value = status
                self.assertFalse(should_show_after_update(settings, "3.0.3"))


class ReleaseNotesTests(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.open_window((364, 652))
        self.settings.value.side_effect = lambda name, default=None, **_: default

    def test_release_catalog_covers_current_version_and_is_ordered_newest_first(self):
        versions = [r.version for r in RELEASES]
        self.assertEqual(versions[0], CURRENT)
        self.assertTrue(VERSION == CURRENT or VERSION.startswith(CURRENT + "-rc."))
        self.assertEqual(versions[-1], "1.0.0")
        self.assertEqual(len(versions), len(set(versions)))
        for release in RELEASES:
            self.assertTrue(release.items, release.version)

    def test_popup_opens_from_settings_filters_versions_and_closes_cleanly(self):
        menu = self.window.settings_actions()
        self.addCleanup(menu.deleteLater)
        action = next(a for a in menu.actions() if a.text() == "릴리즈 노트")
        self.assertLessEqual(menu.sizeHint().width(), 322)
        action.trigger()
        self.app.processEvents()
        dialog = self.window.release_notes
        self.assertIsNotNone(dialog)
        self.assertTrue(dialog.isVisible())
        self.assert_offscreen(dialog)
        self.assertLessEqual(dialog.width(), 422)
        self.assertLessEqual(dialog.height(), 460)
        self.assertEqual(dialog.selected, "all")
        self.assertTrue(dialog.auto_check.isChecked())
        labels = [item.text() for item in dialog.body_widget.findChildren(QLabel, "releaseVersion")]
        self.assertEqual(labels[0], f"v{CURRENT}")
        self.assertEqual(len(labels), len(RELEASES))
        index = dialog.picker.findData("1.0.0")
        self.assertGreater(index, 0)
        dialog.picker.activated.emit(index)
        self.app.processEvents()
        filtered = [item.text() for item in dialog.body_widget.findChildren(QLabel, "releaseVersion")]
        self.assertEqual(filtered, ["v1.0.0"])
        self.window.set_language("en")
        self.app.processEvents()
        self.assertEqual(dialog.windowTitle(), "Release notes")
        self.assertEqual(dialog.close_btn.text(), "Close")
        self.assertEqual(dialog.auto_check.text(), "Show this window after updates")
        self.assertEqual(dialog.picker.itemText(0), "All releases")
        self.assertEqual(dialog.selected, "1.0.0")
        QTest.keyClick(dialog, Qt.Key.Key_Escape)
        self.app.processEvents()
        self.assertFalse(dialog.isVisible())

    def test_checkbox_persists_and_auto_show_runs_only_after_a_real_upgrade(self):
        profile = str(Path(self.enterContext(TemporaryDirectory())) / "window.ini")
        self.window.settings = QSettings(profile, QSettings.Format.IniFormat)
        # First launch records the current version without interrupting startup.
        self.assertFalse(should_show_after_update(self.window.settings, VERSION))
        self.assertEqual(self.window.settings.value(SEEN_KEY), VERSION)
        # Same version never pops up again.
        self.assertFalse(should_show_after_update(self.window.settings, VERSION))
        # Upgrading from an older version shows once when enabled.
        self.window.settings.setValue(SEEN_KEY, "3.0.1")
        self.window.maybe_show_release_notes()
        self.app.processEvents()
        dialog = self.window.release_notes
        self.assertIsNotNone(dialog)
        self.assertTrue(dialog.isVisible())
        self.assertEqual(self.window.settings.value(SEEN_KEY), VERSION)
        # Unchecking disables future automatic popups.
        dialog.auto_check.setChecked(False)
        self.app.processEvents()
        self.assertFalse(self.window.settings.value(AUTO_KEY, True, type=bool))
        dialog.close_btn.click()
        self.app.processEvents()
        self.assertFalse(dialog.isVisible())
        # The checkbox reads a damaged value the same way as the automatic check.
        for saved, checked in (("damaged", True), ("False", False)):
            self.window.settings.setValue(AUTO_KEY, saved)
            self.window.show_release_notes()
            self.assertIs(dialog.auto_check.isChecked(), checked)
            dialog.close_btn.click()
        self.window.settings.setValue(SEEN_KEY, "3.0.1")
        self.window.maybe_show_release_notes()
        self.app.processEvents()
        self.assertFalse(dialog.isVisible())
        self.assertEqual(self.window.settings.value(SEEN_KEY), VERSION)
