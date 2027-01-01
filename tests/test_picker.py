"""Offline checks for the device picker, connection choices and view-only mode."""

import unittest
import warnings
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from PySide6.QtCore import QByteArray, QPoint, QRect, QSettings, QSize, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QScrollArea

from iphonedesk import engine
from iphonedesk.device import link, profile, wireless
from iphonedesk.device.link import device_hash
from iphonedesk.diagnostics import Code
from iphonedesk.engine import Engine
from iphonedesk.ui import window as desk
from iphonedesk.ui.keyboard import CTRL, SHIFT, K
from iphonedesk.ui.screen import LEFT, MIDDLE, RIGHT
from iphonedesk.ui.window import Window
from tests.fixtures import InputWindowTestCase, WindowTestCase, video_frame


class SidebarPreferenceTests(WindowTestCase):
    def test_saved_hidden_sidebar_can_be_reopened_before_connecting(self):
        self.settings.value.side_effect = lambda name, default=None, **_: (
            True if name == "sidebarHidden" else default
        )
        self.open_window()
        w = self.window
        self.assertTrue(w.sidebar.isHidden() and w.show_sidebar_btn.isVisible())
        self.assertEqual(w.picker.width(), w.width())
        self.assertFalse(w.home_btn.isVisible())
        self.assertEqual(w.show_sidebar_btn.accessibleName(), "사이드바 열기")
        w.set_language("en")
        self.assertEqual(w.show_sidebar_btn.toolTip(), "Show sidebar")
        QTest.mouseClick(w.show_sidebar_btn, LEFT)
        self.app.processEvents()
        self.assertTrue(w.sidebar.isVisible() and w.bottom.isHidden())
        self.assertEqual(w.hide_sidebar_btn.accessibleName(), "Hide sidebar")
        self.settings.setValue.assert_called_with("sidebarHidden", False)
        self.assertFalse(self.engine.enabled)


class FirstWindowTests(WindowTestCase):
    def setUp(self):
        super().setUp()
        screen = Mock()
        screen.availableGeometry.return_value = QRect(0, 0, 1920, 1032)
        self.enterContext(patch.object(desk.QApplication, "primaryScreen", return_value=screen))
        self.open_window()
        self.enterContext(patch.object(self.window, "screen", return_value=screen))

    def connect(self):
        self.engine.running = self.engine.enabled = True
        self.window.status("live", "USB")
        self.app.processEvents()

    def test_first_connection_keeps_the_picker_footprint(self):
        win = self.window
        self.assertEqual(win.size(), QSize(374 + win.sidebar.width(), 897))
        before = win.geometry()
        self.assertEqual(win.picker.width(), 374)
        win.status("loading", "USB")
        self.app.processEvents()
        self.assertEqual(win.geometry(), before)
        self.connect()
        self.assertEqual(win.geometry(), before)
        self.assertEqual(win.view.width(), 374)
        win.resize(342, 580)
        win.status("pause", engine.READY)
        self.connect()
        self.assertEqual(win.size(), QSize(342, 580))

    def test_saved_and_manually_placed_windows_keep_their_geometry(self):
        win = self.window
        win.resize(352, 542)
        win.move(30, 30)
        placed = win.geometry()
        saved = win.saveGeometry()
        self.connect()
        self.assertEqual(win.geometry(), placed)
        self.settings.contains.return_value = True
        self.settings.value.return_value = saved
        win.resize(420, 610)
        win._restore_geometry()
        self.assertEqual(win.size(), placed.size())
        restored = win.geometry()
        self.connect()
        self.assertEqual(win.geometry(), restored)


class PlacementTests(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.ini = str(Path(self.enterContext(TemporaryDirectory())) / "window.ini")
        self.open_window()
        self.window.settings = QSettings(self.ini, QSettings.Format.IniFormat)

    def reopen(self):
        saved = QSettings(self.ini, QSettings.Format.IniFormat)
        with patch.object(desk, "QSettings", return_value=saved):
            restored = Window(Engine())
        self.addCleanup(restored.deleteLater)
        return restored

    def test_move_and_resize_survive_restart_without_quitting(self):
        w = self.window
        area = w.screen().availableGeometry()
        target = QRect(area.left(), area.bottom() + 1 - 596, 274, 596)
        w.setGeometry(target.adjusted(10, 0, 45, 0))
        w.move(target.topLeft())
        w.resize(target.size())
        self.assertTrue(w.placement_timer.isActive())
        self.assertFalse(w.settings.contains("normalGeometry"))
        self.assertTrue(QSignalSpy(w.placement_timer.timeout).wait(2000))
        self.assertTrue(Path(self.ini).is_file())
        self.assertIsInstance(w.settings.value("geometry"), QByteArray)
        self.assertEqual(self.reopen().geometry(), target)

    def test_moving_alone_then_closing_to_tray_flushes_before_the_timer(self):
        w = self.window
        w.setGeometry(8, 8, 274, 596)
        w._save_placement()
        w.move(28, 3)
        w.toggle_sidebar()
        self.send_to_tray()
        self.assertFalse(w.placement_timer.isActive())
        restored = self.reopen()
        self.assertEqual(restored.geometry(), QRect(28, 3, 274, 596))
        self.assertTrue(restored.sidebar.isHidden())

    def test_temporary_states_keep_the_pending_normal_rectangle(self):
        w = self.window
        for n, change in enumerate((w.showMinimized, w.showMaximized, w.showFullScreen)):
            w.showNormal()
            rect = QRect(n + 12, 2, 274, 596)
            w.setGeometry(rect)
            change()
            self.app.processEvents()
            w._save_placement()
            self.assertEqual(w.settings.value("normalGeometry"), rect)
            self.assert_offscreen(w)

    def test_monitor_reordered_moved_resized_and_unplugged(self):
        primary, portrait = Mock(), Mock()
        primary.serialNumber.return_value = "desktop"
        primary.availableGeometry.return_value = QRect(0, 0, 1920, 1040)
        portrait.serialNumber.return_value = "portrait"
        old = QRect(-1080, -420, 1080, 1880)
        portrait.availableGeometry.return_value = old
        rect = QRect(-1080, 864, 274, 596)
        screens = [portrait, primary]
        with (
            patch.object(desk.QApplication, "screens", return_value=screens),
            patch.object(desk.QApplication, "primaryScreen", return_value=primary),
            patch.object(desk.QApplication, "screenAt", return_value=portrait) as at,
        ):
            self.window.setGeometry(rect)
            self.window._save_placement()
            screens.reverse()
            self.assertEqual(self.reopen().geometry(), rect)
            portrait.availableGeometry.return_value = QRect(1920, 0, 1080, 1880)
            self.assertEqual(self.reopen().geometry(), QRect(1920, 1284, 274, 596))
            portrait.availableGeometry.return_value = QRect(1920, 0, 960, 1000)
            self.assertEqual(self.reopen().geometry(), QRect(1920, 404, 274, 596))
            screens.remove(portrait)
            at.return_value = None
            self.assertEqual(self.reopen().geometry(), QRect(0, 444, 274, 596))


class PickerTests(InputWindowTestCase):
    def test_hidden_sidebar_survives_connecting_and_stopping_in_both_modes(self):
        w, e = self.window, self.engine
        w.resize(322, 442)
        w.hide_sidebar_btn.click()
        for preview in (False, True):
            with self.subTest(view_only=preview):
                w.picker.view_check.setChecked(preview)
                self.app.processEvents()
                area = w.picker.geometry()
                self.assertEqual(area.width(), w.width())
                self.assertTrue(w.show_sidebar_btn.isVisible())
                self.assertFalse(w.home_btn.isVisible())
                e.change(True, "usb", "phone", view_only=preview)
                w.status("loading", "USB")
                self.app.processEvents()
                self.assertEqual(w.picker.geometry(), area)
                self.assertTrue(w.show_sidebar_btn.isVisible())
                e.running = True
                w.status("live", "USB")
                self.app.processEvents()
                self.assertEqual(w.view.geometry(), area)
                self.assertEqual(w.home_btn.isVisible(), not preview)
                self.assertTrue(w.sidebar.isHidden() and w.show_sidebar_btn.isVisible())
                QTest.mouseClick(w.show_sidebar_btn, LEFT)
                self.assertTrue(w.capture_btn.isVisible() and w.stop_btn.isVisible())
                self.assertEqual(w.lock_btn.isVisible(), not preview)
                w.hide_sidebar_btn.click()
                w.deactivate()
                w.status("pause", engine.READY)
                self.app.processEvents()
                self.assertEqual(w.picker.geometry(), area)
                self.assertTrue(w.sidebar.isHidden() and w.show_sidebar_btn.isVisible())
                self.assertFalse(w.home_btn.isVisible())
        self.assertFalse(self.events)

    def test_picker_reserves_the_sidebar_and_video_area_throughout_a_share(self):
        w, e = self.window, self.engine
        for width, height in ((522, 898), (322, 442), (270, 595), (260, 442)):
            for preview in (False, True):
                with self.subTest(width=width, preview=preview):
                    w.resize(width, height)
                    w.picker.view_check.setChecked(preview)
                    self.app.processEvents()
                    window, area, sidebar = w.geometry(), w.picker.geometry(), w.sidebar.geometry()
                    self.assertEqual(area.right() + 1, sidebar.left())
                    self.assertEqual(sidebar.right(), width - 1)
                    self.assertEqual(sidebar.width(), 52)
                    self.assertTrue(w.sidebar.isVisible())
                    for item in (w.capture_btn, w.record_btn, *w.phone_buttons, w.stop_divider, w.stop_btn):
                        self.assertFalse(item.isVisible())
                    e.change(True, "usb", "phone", view_only=preview)
                    w.status("loading", "USB")
                    self.app.processEvents()
                    self.assertEqual(w.picker.geometry(), area)
                    self.assertEqual(w.sidebar.geometry(), sidebar)
                    e.running = True
                    w.status("live", "USB")
                    self.app.processEvents()
                    self.assertEqual(w.geometry(), window)
                    self.assertEqual(w.view.geometry(), area)
                    self.assertEqual(w.sidebar.geometry(), sidebar)
                    self.assertTrue(w.capture_btn.isVisible() and w.stop_btn.isVisible())
                    self.assertTrue(w.record_btn.isVisible())
                    self.assertEqual(w.lock_btn.isVisible(), not preview)
                    w.stop_btn.click()
                    w.status("pause", engine.READY)
                    self.app.processEvents()
                    self.assertEqual(w.picker.geometry(), area)
                    self.assertEqual(w.sidebar.geometry(), sidebar)

    def test_initial(self):
        self.assertFalse(self.engine.enabled)
        self.assertTrue(self.window.view.isHidden())
        self.assertEqual(self.events, [])

    def test_worker_preparation_blocks_refresh_until_the_first_pause(self):
        picker = self.window.picker
        picker.prepare_search()
        self.assertFalse(picker.find_btn.isEnabled())
        with patch.object(self.engine, "request_scan", return_value=True) as scan:
            self.window.reset_input()
            scan.assert_not_called()
            self.engine.status.emit(self.engine.generation, "pause", engine.READY)
            scan.assert_called_once()
            self.assertTrue(picker.scanning)
            self.engine.discovered.emit(self.engine.generation, [], "")
            self.assertTrue(picker.find_btn.isEnabled())

    def test_rebuilding_the_list_preserves_an_existing_signal_block(self):
        phones = self.window.picker.phones
        phones.blockSignals(True)
        try:
            phone = wireless.Phone(device_hash("phone"), "Phone", True, False)
            self.window.picker.show_phones(0, [phone], "")
            self.assertTrue(phones.signalsBlocked())
            self.assertEqual(self.window.picker.selected_phone(), phone)
        finally:
            phones.blockSignals(False)

    def test_tab_visibly_focuses_the_selected_phone_without_connecting(self):
        picker = self.window.picker
        phone = wireless.Phone(device_hash("phone"), "Phone", True, False)
        picker.show_phones(0, [phone], "")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            self.app.setActiveWindow(self.window)
        picker.scan_btn.setFocus()
        self.app.processEvents()
        before = picker.phones.viewport().grab().toImage()
        QTest.keyClick(picker.scan_btn, K.Key_Tab)
        self.app.processEvents()
        self.assertTrue(picker.phones.hasFocus())
        self.assertNotEqual(before, picker.phones.viewport().grab().toImage())
        self.assertEqual(picker.selected_phone(), phone)
        self.assertFalse(self.engine.enabled)

    def test_trust_prompt_highlights_usb_and_fits_the_smallest_window(self):
        self.window.resize(260, 442)
        picker = self.window.picker
        for lang in ("ko", "en"):
            self.window.set_language(lang)
            picker.show_phones(0, [], wireless.USB_HINTS[Code.TRUST])
            self.app.processEvents()
            self.app.processEvents()  # Newly wrapped steps settle on the next layout pass.
            self.assertTrue(picker.find_btn.property("primary"))
            self.assertIn(picker.find_btn.text(), picker.intro.steps[-1].text())
            self.assertIn("F5", picker.description.text())
            for label in (*picker.intro.steps, picker.intro.usb_help, picker.description):
                self.assertGreaterEqual(label.height(), label.heightForWidth(label.width()))
            self.assertTrue(
                self.window.rect().contains(
                    picker.find_btn.mapTo(self.window, picker.find_btn.rect().bottomRight())
                )
            )
            self.assertFalse(self.engine.enabled)

    def test_first_use_starts_with_usb(self):
        with patch("iphonedesk.device.profile.registered", return_value=False):
            for lang in ("ko", "en"):
                self.window.set_language(lang)
                self.window.picker.show_phones(0, [], "iPhone의 잠금을 풀고 USB로 연결해 주세요.")
                self.app.processEvents()
                self.assertTrue(self.window.picker.intro.isVisible())
                self.assertTrue(
                    self.window.picker.intro.testAttribute(Qt.WidgetAttribute.WA_StyledBackground)
                )
                self.assertIn("https://apps.microsoft.com/detail/", self.window.picker.intro.usb_help.text())
                self.assertIn("USB", self.window.picker.intro.usb_help.text())
                self.assertIn(self.window.picker.find_btn.text(), self.window.picker.intro.steps[2].text())
                self.assertTrue(self.window.picker.find_btn.property("primary"))
                self.assertTrue(
                    self.window.picker.connect_btn.isHidden() and self.window.picker.wifi_btn.isHidden()
                )
                with patch.object(self.engine, "request_scan", return_value=True) as scan:
                    self.window.picker.find_btn.click()
                    scan.assert_called_once()
                    self.assertFalse(self.window.picker.find_btn.isEnabled())
                self.window.picker.show_phones(
                    0, [wireless.Phone(device_hash("a"), "Phone", True, False)], ""
                )
                self.assertTrue(
                    self.window.picker.intro.isHidden() and self.window.picker.find_btn.isHidden()
                )
                self.assertTrue(
                    self.window.picker.connect_btn.isVisible() and self.window.picker.connect_btn.isEnabled()
                )
                self.assertFalse(self.engine.enabled)

    def test_picker_does_not_guess_or_switch_if_selected_phone_disappears(self):
        a = wireless.Phone(device_hash("a"), "iPhone", True, True, "192.168.0.3")
        b = wireless.Phone(device_hash("b"), "iPhone", True, True, "192.168.0.4")
        self.window.picker.show_phones(0, [a, b], "")
        self.app.processEvents()
        self.assertIsNone(self.window.picker.selected_phone())
        self.assertNotEqual(
            self.window.picker.phones.item(0).text().splitlines()[0],
            self.window.picker.phones.item(1).text().splitlines()[0],
        )
        self.window.toggle()
        self.assertFalse(self.engine.enabled)
        self.window.picker.phones.setCurrentRow(1)
        self.assertEqual(self.window.picker.selected_phone(), b)
        self.assertFalse(self.engine.enabled)
        self.window.picker.show_phones(0, [b, a], "")
        self.assertEqual(self.window.picker.selected_phone(), b)
        self.window.picker.show_phones(0, [a], "")
        self.assertIsNone(self.window.picker.selected_phone())
        self.assertFalse(self.window.picker.wifi_btn.isEnabled())
        self.window.toggle()
        self.assertFalse(self.engine.enabled)
        self.window.picker.phones.setCurrentRow(0)
        self.window.toggle("wifi")
        self.assertEqual(self.engine.target, a.digest)
        self.assertTrue(self.engine.enabled)
        self.window.picker.show_phones(0, [b], "")
        self.assertEqual(self.engine.target, a.digest)
        self.assertFalse(self.window.picker.phones.isVisible())

    def test_keyboard_and_picker_no_unavailable_routes(self):
        wifi = wireless.Phone(device_hash("b"), "Work", False, True, "192.168.0.4")
        self.window.picker.show_phones(0, [wifi], "")
        self.assertFalse(self.window.picker.connect_btn.isEnabled())
        self.assertTrue(self.window.picker.wifi_btn.isEnabled())
        self.window.toggle("usb")
        self.assertFalse(self.engine.enabled)
        self.window.picker.show_phones(0, [wireless.Phone(wifi.digest, "Work", False, True)], "No Wi-Fi")
        self.assertFalse(self.window.picker.wifi_btn.isEnabled())
        self.window.toggle()
        self.assertFalse(self.engine.enabled)
        with patch.object(self.engine, "request_scan", return_value=True) as scan:
            self.window.reset_input()
            scan.assert_called_once()
            self.assertFalse(self.window.picker.scan_btn.isEnabled())
            self.window.picker.show_phones(0, [wifi], "")
            self.assertTrue(self.window.picker.scan_btn.isEnabled())
        self.window.toggle()
        self.assertTrue(self.engine.enabled)
        self.assertEqual(self.engine.target, wifi.digest)
        self.assertEqual(self.engine.transport, "wifi")

    def test_only_confirmed_device_can_expand_usb_list(self):
        from iphonedesk.ui.window import DeskDialog, QDialog

        extra = wireless.Phone(device_hash("c"), "USB phone", True, False, "", False)
        self.window.picker.show_phones(0, [extra], "")
        self.window.picker.phones.setCurrentRow(0)
        self.window.toggle()
        self.assertFalse(self.engine.enabled)
        self.assertTrue(self.window.picker.wifi_btn.isHidden())
        with patch.object(DeskDialog, "exec") as ask:
            ask.return_value = QDialog.DialogCode.Rejected
            self.window.picker.usb_action()
            self.assertFalse(self.engine.enabled)
            ask.return_value = QDialog.DialogCode.Accepted
            self.window.picker.usb_action()
            self.assertEqual(self.engine.target, extra.digest)
            self.assertEqual(self.engine.transport, "allow")

    def test_dialog_escapes_names_and_defaults_to_cancel(self):
        from iphonedesk.ui.window import DeskDialog, QDialog, QLabel

        name = "<b>iPhone</b>"
        dlg = DeskDialog(self.window, "Wi-Fi 등록", ["Confirm"], device=name, accept="Wi-Fi 등록")
        dlg.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        dlg.show()
        self.app.processEvents()
        label = dlg.findChild(QLabel, "phoneName")
        self.assertEqual(label.textFormat(), Qt.TextFormat.PlainText)
        self.assertEqual(label.text(), name)
        self.assertFalse(dlg.approve.isDefault())
        QTest.keyClick(dlg, K.Key_Return)
        self.assertEqual(dlg.result(), QDialog.DialogCode.Rejected)
        self.assertFalse(dlg.isVisible())
        dlg.show()
        QTest.mouseClick(dlg.approve, LEFT)
        self.assertEqual(dlg.result(), QDialog.DialogCode.Accepted)
        dlg.deleteLater()

    def test_details_scroll_without_moving_decisions_off_a_short_screen(self):
        screen = Mock()
        bounds = QRect(0, 0, 342, 442)
        screen.availableGeometry.return_value = bounds
        with (
            patch.object(self.window, "screen", return_value=screen),
            patch.object(desk.DeskDialog, "screen", return_value=screen),
        ):
            for lang in ("ko", "en"):
                self.window.set_language(lang)
                dialog = desk.DeskDialog(
                    self.window,
                    "사용 통계 공유",
                    ["Summary"],
                    details=["More information"] * 15,
                    accept="동의함",
                    decline="동의 안함",
                )
                self.addCleanup(dialog.deleteLater)
                dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
                dialog.move(10, bounds.height() - dialog.height())
                dialog.show()
                self.app.processEvents()
                toggle = dialog.findChild(desk.QPushButton, "detailsToggle")
                area = dialog.findChild(QScrollArea)
                self.assertEqual(area.verticalScrollBar().maximum(), 0)
                toggle.click()
                self.app.processEvents()
                self.assertGreater(area.verticalScrollBar().maximum(), 0)
                self.assertTrue(bounds.contains(dialog.geometry()))
                for button in (
                    dialog.approve,
                    next(b for b in dialog.findChildren(desk.QPushButton) if b.isDefault()),
                ):
                    self.assertTrue(dialog.rect().contains(button.mapTo(dialog, button.rect().bottomRight())))
                    self.assertLessEqual(button.sizeHint().width(), button.width())
                QTest.keyClick(dialog, K.Key_Return)
                self.assertFalse(dialog.isVisible())
                self.assertEqual(dialog.result(), desk.QDialog.DialogCode.Rejected)

    def test_enter_on_the_disclosure_only_toggles_details(self):
        dialog = desk.DeskDialog(
            self.window,
            "사용 통계 공유",
            ["Summary"],
            details=["Details"],
            accept="동의함",
            decline="동의 안함",
        )
        self.addCleanup(dialog.deleteLater)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        dialog.show()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            self.app.setActiveWindow(dialog)
        toggle = dialog.findChild(desk.QPushButton, "detailsToggle")
        decline = next(b for b in dialog.findChildren(desk.QPushButton) if b.isDefault())
        self.assertEqual(decline.text(), "동의 안함")
        toggle.setFocus(Qt.FocusReason.TabFocusReason)
        for key, expanded in [(K.Key_Return, True), (K.Key_Enter, False)]:
            QTest.keyClick(toggle, key)
            self.app.processEvents()
            self.assertTrue(dialog.isVisible())
            self.assertEqual(toggle.isChecked(), expanded)
            self.assertFalse(dialog.approve.isDefault())
        decline.setFocus(Qt.FocusReason.TabFocusReason)
        QTest.keyClick(decline, K.Key_Return)
        self.assertFalse(dialog.isVisible())
        self.assertEqual(dialog.result(), desk.QDialog.DialogCode.Rejected)

    def test_picker_shows_cached_name_and_only_current_ip(self):
        from unittest.mock import MagicMock

        self.window.settings = MagicMock()
        self.window.settings.value.return_value = "Saved name"
        tag = device_hash("demo")
        self.window.picker.show_phones(0, [wireless.Phone(tag, "", False, True, "192.168.0.42")], "")
        self.assertIn("Saved name", self.window.picker.phones.item(0).text())
        self.assertIn("192.168.0.42", self.window.picker.phones.item(0).text())
        self.window.picker.show_phones(0, [wireless.Phone(tag, "", False, True, "192.168.1.5")], "")
        self.assertNotIn("192.168.0.42", self.window.picker.phones.item(0).text())
        self.window.settings.setValue.assert_not_called()
        self.window.picker.cache_name(tag, "Updated")
        self.window.settings.setValue.assert_called_once_with("phones/" + tag, "Updated")

    def test_narrow_picker_reflows_both_connections_and_options(self):
        w, picker = self.window, self.window.picker
        phone = wireless.Phone(device_hash("phone"), "Example", True, True, "192.168.1.5")
        picker.show_phones(0, [phone], "")
        for language in ("ko", "en"):
            w.set_language(language)
            for width in (260, 274, 275, 322, 446):
                w.resize(width, 595)
                self.app.processEvents()
                self.app.processEvents()  # The resized picker has changed its child layouts.
                with self.subTest(width=width, language=language):
                    self.assertEqual(w.width(), width)
                    self.assertEqual(picker.selected_phone(), phone)
                    self.assertLessEqual(w.minimumSizeHint().width(), width)
                    controls = (picker.connect_btn, picker.wifi_btn, picker.view_check, picker.check_btn)
                    self.assertFalse(picker.glyph.pixmap().isNull())
                    self.assertLess(picker.glyph.geometry().right(), picker.title.x())
                    with patch.object(picker.phones.itemDelegate(), "phone_icon") as phone_icon:
                        picker.phones.viewport().grab()
                        phone_icon.paint.assert_called()
                    for item in (picker.glyph, picker.title, picker.scan_btn, *controls):
                        self.assertTrue(item.isVisible())
                        self.assertGreaterEqual(item.width(), item.sizeHint().width())
                        self.assertTrue(picker.rect().contains(item.mapTo(picker, item.rect().bottomRight())))
                    for item in controls:
                        self.assertIs(w.childAt(item.mapTo(w, item.rect().center())), item)
                    self.assertEqual(picker.connect_btn.y() == picker.wifi_btn.y(), width >= 322)
        self.assertFalse(self.engine.enabled)

    def test_english_picker_preserves_names_selection_and_fits_small_window(self):
        phone = wireless.Phone(device_hash("first"), "보기 전용", True, True)
        self.window.picker.show_phones(self.engine.generation, [phone], "")
        self.window.picker.show_hint("iPhone의 잠금을 먼저 풀어 주세요.")
        self.window.resize(322, 442)
        self.window.set_language("en")
        self.app.processEvents()
        self.assertEqual(self.window.picker.title.text(), "Choose an iPhone")
        self.assertEqual(self.window.picker.description.text(), "Unlock your iPhone.")
        self.assertEqual(self.window.picker.connect_btn.text(), "Use USB")
        self.assertTrue(self.window.picker.wifi_btn.isHidden())
        self.assertEqual(self.window.picker.retry_btn.text(), "Retry Wi-Fi")
        self.assertEqual(self.window.picker.view_check.text(), "View only")
        self.assertEqual(self.window.picker.check_btn.text(), "Check sharing")
        self.assertEqual(self.window.picker.phones.item(0).text(), "보기 전용\nUSB")
        self.assertEqual(self.window.picker.selected_phone(), phone)
        self.assertLessEqual(self.window.width(), 322)
        for item in (
            self.window.picker.title,
            self.window.picker.check_btn,
            self.window.picker.view_check,
            self.window.picker.retry_btn,
        ):
            self.assertTrue(item.isVisible())
            self.assertLessEqual(item.fontMetrics().horizontalAdvance(item.text()), item.width())
            self.assertLessEqual(item.mapTo(self.window, item.rect().bottomRight()).x(), self.window.width())
        with patch("iphonedesk.ui.language.windows_language", return_value="ko"):
            self.window.set_language("auto")
        self.assertEqual(self.window.picker.view_check.text(), "보기 전용")
        self.assertEqual(self.window.picker.selected_phone(), phone)
        self.assertFalse(self.engine.enabled)

    def test_manual_language_survives_reopen(self):
        with (
            patch("iphonedesk.ui.window.QSettings") as saved,
            patch("iphonedesk.ui.language.windows_language", return_value="ko"),
        ):
            saved.return_value.value.side_effect = lambda key, *a, **kw: "en" if key == "language" else None
            saved.return_value.contains.return_value = False
            second = Window(Engine())
            self.assertEqual(second.ui.choice, "en")
            self.assertEqual(
                second.picker.title.text(),
                "Set up your iPhone" if not second.picker.intro.isHidden() else "Choose an iPhone",
            )
            self.assertFalse(second.engine.enabled)
            second.deleteLater()

    def test_network_choice_and_cancel(self):
        with patch("iphonedesk.device.profile.registered", return_value=True):
            self.window.status("pause", "Ready")
            phone = wireless.Phone(device_hash("test"), "Example", True, True, "192.168.0.21")
            self.window.picker.show_phones(self.engine.generation, [phone], "")
            self.assertEqual(self.window.picker.wifi_btn.text(), "Wi-Fi 연결")
            QTest.mouseClick(self.window.picker.wifi_btn, LEFT)
            self.assertTrue(self.engine.enabled)
            self.assertEqual(self.engine.transport, "wifi")
            self.assertTrue(self.window.picker.wifi_btn.isHidden())
            QTest.mouseClick(self.window.picker.connect_btn, LEFT)
            self.assertFalse(self.engine.enabled)
            self.window.status("pause", "Stopped")
            self.window.picker.show_phones(self.engine.generation, [phone], "")
            QTest.mouseClick(self.window.picker.connect_btn, LEFT)
            self.assertEqual(self.engine.transport, "usb")

    def test_wifi_needs_explicit_approval(self):
        from iphonedesk.ui.window import DeskDialog, QDialog

        with (
            patch("iphonedesk.device.profile.registered", return_value=False),
            patch.object(DeskDialog, "exec") as ask,
        ):
            self.window.status("pause", "Ready")
            self.window.picker.show_phones(0, [wireless.Phone(device_hash("test"), "Example", True)], "")
            self.assertEqual(self.window.picker.wifi_btn.text(), "Wi-Fi 등록")
            ask.return_value = QDialog.DialogCode.Rejected
            QTest.mouseClick(self.window.picker.wifi_btn, LEFT)
            self.assertFalse(self.engine.enabled)
            ask.return_value = QDialog.DialogCode.Accepted
            QTest.mouseClick(self.window.picker.wifi_btn, LEFT)
            self.assertEqual(self.engine.transport, "register")
            self.assertTrue(self.engine.enabled)


class PreviewTests(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.engine.send = Mock()
        self.settings.value.side_effect = lambda name, default=None, **_: default
        self.open_window((364, 700))
        self.phone = wireless.Phone(link.device_hash("sample"), "Example", True, True, "192.0.2.4")
        self.window.picker.show_phones(0, [self.phone], "")

    def live(self):
        self.window.picker.view_check.setChecked(True)
        QTest.mouseClick(self.window.picker.wifi_btn, LEFT)
        self.assertTrue(self.engine.view_only)
        self.engine.running = True
        self.window.status("live", "Wi-Fi")
        self.window.view.frame(video_frame())
        self.app.processEvents()
        self.window.view.grab()

    def test_checkbox_fits_smallest_window_and_both_transports(self):
        self.window.resize(322, 442)
        self.app.processEvents()
        self.assertTrue(self.window.picker.view_check.isVisible())
        self.assertTrue(
            self.window.picker.view_check.geometry().right() < self.window.picker.check_btn.geometry().left()
        )
        self.window.picker.view_check.setChecked(True)
        self.settings.setValue.assert_any_call("viewOnly", True)
        QTest.mouseClick(self.window.picker.connect_btn, LEFT)
        self.assertTrue(self.engine.view_only)
        self.assertEqual(self.engine.transport, "usb")
        self.assertEqual(self.engine.target, self.phone.digest)
        self.assertTrue(self.window.picker.view_check.isHidden())

    def test_unconfirmed_warning_persists_for_the_correct_device_only(self):
        phone = self.phone
        other = wireless.Phone(link.device_hash("other"), "Another", True)
        self.window.picker.mark_sharing(phone.digest, True)
        self.settings.setValue.assert_called_with("pending/" + phone.digest, True)
        self.window.picker.show_phones(0, [phone, other], "")
        self.assertIn("화면 공유 상태 확인", self.window.picker.description.text())
        self.window.picker.phones.setCurrentRow(1)
        self.assertFalse(self.window.picker.pending_notice())
        self.window.picker.mark_sharing(other.digest, False)
        self.window.picker.phones.setCurrentRow(0)
        self.assertTrue(self.window.picker.pending_notice())
        self.window.picker.mark_sharing(phone.digest, False)
        self.assertFalse(self.window.picker.pending_notice())
        self.settings.remove.assert_called_with("pending/" + phone.digest)
        self.assertFalse(self.engine.enabled)

    def test_reloaded_warning_does_not_autoconnect(self):
        self.settings.allKeys.return_value = ["pending/" + self.phone.digest]
        w = Window(self.engine)
        try:
            w.picker.show_phones(0, [self.phone], "")
            self.assertIn("이전 공유", w.picker.pending_notice())
            self.assertFalse(self.engine.enabled)
            self.engine.send.assert_not_called()
        finally:
            w.deleteLater()

    def offline(self, issue=""):
        phone = wireless.Phone(self.phone.digest, "Example", wifi=True, wifi_issue=issue)
        self.window.picker.show_phones(0, [phone], issue or wireless.OFFLINE)
        self.app.processEvents()
        return phone

    def test_offline_hint_and_unverified_close_stay_separate_in_both_languages(self):
        self.window.resize(322, 442)
        self.window.picker.mark_sharing(self.phone.digest, True)
        self.window.picker.notice = engine.STOP_UNCONFIRMED
        self.offline()
        self.assertTrue(self.window.picker.retry_btn.isVisible() and self.window.picker.retry_btn.isEnabled())
        self.assertTrue(self.window.picker.connect_btn.isHidden() and self.window.picker.wifi_btn.isHidden())
        self.assertFalse(self.window.picker.check_btn.isVisible())
        for lang, help_text, warning, detail in (
            ("ko", "같은 네트워크", "기기 허브", "저장된 기기"),
            ("en", "same network", "Device Hub", "Saved"),
        ):
            self.window.set_language(lang)
            self.app.processEvents()
            self.assertIn(help_text, self.window.picker.description.text())
            self.assertIn(warning, self.window.picker.sharing_note.text())
            self.assertTrue(self.window.picker.sharing_note.isVisible())
            self.assertIn(detail, self.window.picker.phones.item(0).text())
            self.assertNotIn(self.phone.ip, self.window.picker.phones.item(0).text())
            for label in (self.window.picker.description, self.window.picker.sharing_note):
                self.assertGreaterEqual(label.height(), label.heightForWidth(label.width()))
                self.assertLess(label.mapTo(self.window, label.rect().bottomRight()).y(), 442)
        self.assertIn(self.phone.digest, self.window.picker.unfinished)
        self.assertFalse(self.engine.enabled)

    def test_an_offline_phone_is_searched_for_only_on_request(self):
        phone = self.offline()
        picker = self.window.picker
        with patch.object(self.engine, "request_scan", return_value=True) as scan:
            QTest.qWait(50)
            scan.assert_not_called()
            self.assertFalse(picker.scan_delay.isActive())
            QTest.mouseClick(picker.retry_btn, LEFT)
            scan.assert_called_once_with()
            self.assertTrue(picker.scanning)
            self.assertEqual(picker.selected_phone(), phone)
            self.assertFalse(picker.retry_btn.isEnabled())
            self.window.toggle("wifi")
            self.offline()
            self.assertTrue(picker.retry_btn.isEnabled())
            scan.assert_called_once_with()
        self.assertFalse(self.engine.enabled)
        self.engine.send.assert_not_called()

    def test_a_failed_wifi_connection_waits_for_the_next_click(self):
        phone = wireless.Phone(self.phone.digest, "Example", wifi=True, ip="192.0.2.31")
        picker = self.window.picker
        with patch.object(self.engine, "request_scan", return_value=True) as scan:
            for usb_changed in ("", "before", "during"):
                picker.show_phones(self.engine.generation, [phone], "")
                self.assertFalse(picker.outdated)
                if usb_changed == "before":
                    picker.device_changed()
                    picker.scan_phones()  # A refresh that started too early to see the change.
                    picker.show_phones(self.engine.generation, [phone], "")
                self.engine.enabled = False
                scan.reset_mock()
                QTest.mouseClick(picker.wifi_btn, LEFT)
                self.assertEqual(self.engine.transport, "wifi")
                if usb_changed == "during":
                    picker.device_changed()
                self.window.status("pause", wireless.NO_ROUTE)
                with self.subTest(usb_changed=usb_changed):
                    self.assertEqual(scan.call_count, int(bool(usb_changed)))
                    self.assertEqual(picker.hint_source, wireless.NO_ROUTE)
                    self.assertEqual(picker.selected_phone(), phone)
                    self.assertTrue(picker.wifi_btn.isEnabled())
            # F5 says what it does instead of repeating the old failure.
            picker.show_phones(self.engine.generation, [phone], "")
            picker.scan_phones()
            self.assertEqual(picker.hint_source, "iPhone을 찾고 있습니다…")
            # The end of a share still refreshes the list.
            picker.show_phones(self.engine.generation, [phone], "")
            self.window.status("live", "Wi-Fi  ·  iOS 27")
            scan.reset_mock()
            self.window.status("pause", engine.READY)
            scan.assert_called_once_with()

    def test_a_phone_with_an_address_can_be_connected_while_the_list_refreshes(self):
        phone = wireless.Phone(self.phone.digest, "Example", wifi=True, ip="192.0.2.31")
        picker = self.window.picker
        picker.show_phones(0, [phone], "")
        with patch.object(self.engine, "request_scan", return_value=True):
            picker.scan_phones()
        self.assertTrue(picker.scanning)
        self.assertEqual(picker.hint_source, "iPhone을 찾고 있습니다…")
        self.assertFalse(picker.scan_btn.isEnabled())
        self.assertTrue(picker.wifi_btn.isVisible() and picker.wifi_btn.isEnabled())
        QTest.mouseClick(picker.wifi_btn, LEFT)
        self.assertEqual((self.engine.target, self.engine.transport), (phone.digest, "wifi"))
        self.assertTrue(self.engine.enabled)

    def test_usb_and_a_known_address_both_stay_usable_while_the_list_refreshes(self):
        both = wireless.Phone(self.phone.digest, "Example", usb=True, wifi=True, ip="192.0.2.31")
        wired = wireless.Phone(both.digest, "Example", usb=True, wifi=True)
        for start in (both, wireless.Phone(both.digest, "Example", wifi=True, ip=both.ip)):
            picker = self.window.picker
            picker.show_phones(0, [start], "")
            with self.subTest(usb=start.usb), patch.object(self.engine, "request_scan", return_value=True):
                picker.scan_phones()
                self.assertTrue(picker.wifi_btn.isEnabled())
                picker.show_usb(0, wired)
                self.assertEqual(picker.selected_phone(), both)
                self.assertTrue(picker.wifi_btn.isEnabled() and picker.connect_btn.isEnabled())
                picker.show_phones(0, [wired], "")
                self.assertFalse(picker.wifi_btn.isVisible() and picker.wifi_btn.isEnabled())
        self.assertFalse(self.engine.enabled)

    def test_wifi_reappearing_during_retry_requires_a_new_click_and_keeps_the_warning(self):
        self.window.picker.mark_sharing(self.phone.digest, True)
        self.offline()
        fresh = wireless.Phone(self.phone.digest, "Example", wifi=True, ip="192.0.2.31")
        QTest.mousePress(self.window.picker.retry_btn, LEFT)
        with patch.object(self.engine, "request_scan", return_value=True):
            self.window.picker.scan_phones()
            self.window.picker.show_phones(0, [fresh], "")
            self.app.processEvents()
            QTest.mouseRelease(self.window.picker.retry_btn, LEFT)
        self.assertFalse(self.engine.enabled)
        self.assertTrue(self.window.picker.retry_btn.isHidden())
        self.assertTrue(self.window.picker.sharing_note.isHidden())
        self.assertIn("화면 공유 상태 확인", self.window.picker.description.text())
        self.assertIn(self.phone.digest, self.window.picker.unfinished)
        self.assertTrue(self.window.picker.check_btn.isVisible())
        self.assertIn(fresh.ip, self.window.picker.phones.item(0).text())
        QTest.mouseClick(self.window.picker.wifi_btn, LEFT)
        self.assertTrue(self.engine.enabled)
        self.assertEqual((self.engine.target, self.engine.transport), (fresh.digest, "wifi"))

    def test_usable_usb_during_a_search_and_late_wifi_result_cannot_switch_transport(self):
        self.offline()
        with patch.object(self.engine, "request_scan", return_value=True):
            self.window.picker.scan_phones()
            wired = wireless.Phone(self.phone.digest, "Example", usb=True, wifi=True)
            self.window.picker.show_usb(0, wired)
            self.assertTrue(self.window.picker.scanning)
            self.assertTrue(
                self.window.picker.connect_btn.isEnabled() and self.window.picker.connect_btn.isVisible()
            )
            self.assertFalse(self.window.picker.retry_btn.isEnabled())
            QTest.mouseClick(self.window.picker.connect_btn, LEFT)
            self.window.picker.show_phones(0, [self.phone], "")
            self.window.picker.scan_phones()
            self.assertEqual(self.window.state, "loading")
            self.assertEqual((self.engine.target, self.engine.transport), (self.phone.digest, "usb"))
            self.assertTrue(self.engine.enabled)

    def test_pairing_repair_requires_missing_key_wired_phone_and_confirmation(self):
        self.offline(wireless.PAIRING_MISSING)
        usb = wireless.Phone(self.phone.digest, "Example", True, True, wifi_issue=wireless.PAIRING_MISSING)
        self.window.picker.show_phones(0, [usb], wireless.PAIRING_MISSING)
        self.assertEqual(self.window.picker.wifi_btn.text(), "Wi-Fi 재등록")
        self.assertTrue(self.window.picker.connect_btn.isEnabled())
        with patch.object(desk.DeskDialog, "exec", return_value=desk.QDialog.DialogCode.Rejected) as ask:
            QTest.mouseClick(self.window.picker.wifi_btn, LEFT)
            ask.assert_called_once()
        self.assertFalse(self.engine.enabled)

    def test_a_result_for_one_phone_is_not_shown_for_another(self):
        first = wireless.Phone(self.phone.digest, "Example", wifi=True, ip="192.0.2.31")
        second = wireless.Phone(link.device_hash("other"), "Another", wifi=True, ip="192.0.2.32")
        picker = self.window.picker
        for notice, kept in (("현재 기기 허브 화면 공유가 없습니다.", False), (profile.INTERRUPTED, True)):
            picker.chosen = first.digest
            picker.show_phones(0, [first, second], "")
            picker.notice = notice
            with self.subTest(notice=notice), patch.object(self.engine, "request_scan", return_value=True):
                picker.scan_phones()
                self.assertEqual(picker.hint_source, notice)
                picker.phones.setCurrentRow(1)
                self.assertEqual(picker.selected_phone(), second)
                picker.show_phones(0, [first, second], "")
                self.assertEqual(picker.hint_source, notice if kept else "")

    def test_a_refresh_that_ends_behind_the_dialog_does_not_undo_forgetting(self):
        phone = wireless.Phone(self.phone.digest, "Example", wifi=True, ip="192.0.2.31")
        picker = self.window.picker

        def answer(_dialog):
            picker.show_phones(0, [wireless.Phone(phone.digest, "Example", wifi=True)], wireless.OFFLINE)
            return desk.QDialog.DialogCode.Accepted

        picker.show_phones(0, [phone], "")
        with (
            patch.object(self.engine, "request_scan", return_value=True),
            patch.object(desk.DeskDialog, "exec", answer),
            patch.object(wireless, "forget_wifi") as forget,
        ):
            picker.scan_phones()
            picker.forget_wifi()
        forget.assert_called_once_with(phone.digest)

    def test_a_refresh_behind_the_dialog_does_not_undo_registering_unless_the_cable_is_gone(self):
        phone = wireless.Phone(self.phone.digest, "Example", usb=True, wifi=True, ip="192.0.2.31")
        picker = self.window.picker
        for usb in (False, True):

            def answer(_dialog, usb=usb):
                picker.show_phones(0, [wireless.Phone(phone.digest, "Example", usb=usb, wifi=True)], "")
                return desk.QDialog.DialogCode.Accepted

            picker.show_phones(0, [phone], "")
            with (
                self.subTest(usb=usb),
                patch.object(self.engine, "request_scan", return_value=True),
                patch.object(desk.DeskDialog, "exec", answer),
            ):
                picker.scan_phones()
                picker.register_wifi()
                self.assertEqual(self.engine.enabled, usb)
        self.assertEqual(self.engine.transport, "register")

    def test_a_usb_change_while_hidden_is_not_forgotten(self):
        phone = wireless.Phone(self.phone.digest, "Example", usb=True, wifi=True, ip="192.0.2.31")
        picker = self.window.picker
        picker.show_phones(self.engine.generation, [phone], "")
        with patch.object(self.engine, "request_scan", return_value=True) as scan:
            self.engine.minimized = True
            picker.device_changed()
            self.assertFalse(picker.scan_delay.isActive())
            self.engine.minimized = False
            picker.scan_phones()
            # The click ends that refresh before it could report the missing cable.
            QTest.mouseClick(picker.wifi_btn, LEFT)
            self.engine.enabled = False
            self.window.status("pause", wireless.NO_ROUTE)
            self.assertEqual(scan.call_count, 2)

    def test_a_usb_change_behind_a_dialog_refreshes_the_list_afterwards(self):
        phone = wireless.Phone(self.phone.digest, "Example", wifi=True, ip="192.0.2.31")
        picker = self.window.picker

        def plug_in(_dialog):
            picker.rescan_after_change()
            picker.show_phones(0, [phone], "")
            picker.scan_delay.stop()
            picker.rescan_after_change()
            self.assertTrue(picker.scan_btn.isEnabled())
            return desk.QDialog.DialogCode.Rejected

        picker.show_phones(0, [phone], "")
        with (
            patch.object(self.engine, "request_scan", return_value=True) as scan,
            patch.object(desk.DeskDialog, "exec", plug_in),
        ):
            picker.scan_phones()
            picker.forget_wifi()
            scan.assert_called_once_with()
            self.assertTrue(picker.scan_delay.isActive())
            picker.scan_delay.timeout.emit()
            self.assertEqual(scan.call_count, 2)

    def test_a_failure_while_minimized_is_shown_when_the_window_returns(self):
        phone = wireless.Phone(self.phone.digest, "Example", wifi=True, ip="192.0.2.31")
        picker = self.window.picker
        with patch.object(self.engine, "request_scan", return_value=True):
            picker.show_phones(self.engine.generation, [phone], "")
            QTest.mouseClick(picker.wifi_btn, LEFT)
            self.window.showMinimized()
            self.app.processEvents()
            self.engine.enabled = False
            self.window.status("pause", wireless.NO_ROUTE)
            self.window.showNormal()
            self.app.processEvents()
            picker.show_phones(self.engine.generation, [phone], "")
        self.assertEqual(picker.hint_source, wireless.NO_ROUTE)
        self.assertTrue(picker.wifi_btn.isEnabled())

    def test_forgetting_while_discovering_cannot_restore_the_forgotten_phone(self):
        self.offline()
        with (
            patch.object(self.engine, "request_scan", return_value=True),
            patch.object(desk.DeskDialog, "exec", return_value=desk.QDialog.DialogCode.Accepted),
            patch.object(wireless, "forget_wifi") as forget,
        ):
            self.window.picker.scan_phones()
            self.window.picker.forget_wifi()
            forget.assert_called_once_with(self.phone.digest)
            self.assertEqual(self.window.picker.phones.count(), 0)
            self.window.picker.show_usb(0, self.phone)
            self.window.picker.show_phones(0, [self.phone], "")
            self.assertEqual(self.window.picker.phones.count(), 0)
            self.assertTrue(self.window.picker.scan_delay.isActive())
            self.assertFalse(self.engine.enabled)

    def test_device_change_during_scan_schedules_one_refresh(self):
        self.window.picker.scanning = True
        for _ in range(12):
            self.window.picker.rescan_after_change()
        self.assertTrue(self.window.picker.refresh_on_complete)
        self.window.picker.show_phones(0, [self.phone], "")
        self.assertTrue(self.window.picker.scan_delay.isActive())
        self.assertFalse(self.window.picker.refresh_on_complete)
        self.assertFalse(self.engine.enabled)

    def test_preview_has_no_input_or_clipboard_actions(self):
        self.live()
        v = self.window.view
        self.assertTrue(self.window.pc.isHidden() and self.window.bottom.isHidden())
        self.assertIsNone(v.focusProxy())
        self.assertEqual(self.window.brand.text(), "보기 전용")
        menu = self.window.make_menu()
        labels = [a.text() for a in menu.actions() if not a.isSeparator()]
        self.assertEqual(
            labels,
            [
                "화면 캡처",
                "화면 녹화 시작",
                "iPhone 재생 오디오",
                "화면 회전\tCtrl+R",
                "전체 화면\tF11",
                "설정\tCtrl+,",
                "카메라·마이크 사용\tCtrl+Shift+C",
                "화면 공유 종료",
            ],
        )
        menu.deleteLater()
        prefs = self.window.settings_actions()
        self.addCleanup(prefs.deleteLater)
        self.assertFalse({"PC 키보드로 입력", "iPhone → PC 자동 복사"} & {a.text() for a in prefs.actions()})
        pos = v.rect_on_screen.center()
        with patch.object(desk.QGuiApplication, "clipboard") as clipboard_access:
            for button in (LEFT, MIDDLE, RIGHT):
                QTest.mouseClick(v, button, pos=pos.toPoint())
            QTest.mouseDClick(v, LEFT, pos=pos.toPoint())
            wheel = QWheelEvent(
                pos,
                pos,
                QPoint(),
                QPoint(0, -120),
                Qt.MouseButton.NoButton,
                CTRL,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            self.app.sendEvent(v, wheel)
            QTest.keyClick(v, K.Key_V, CTRL)
            QTest.keyClick(v, K.Key_V, CTRL | SHIFT)
            QTest.keyClick(v, K.Key_Tab)
            for fn in (
                self.window.home,
                self.window.back,
                self.window.switcher,
                self.window.notifications,
                self.window.control_center,
                self.window.compose,
                self.window.paste,
                self.window.copy_only,
                self.window.reset_input,
            ):
                fn()
            self.engine.send.assert_not_called()
            clipboard_access.assert_not_called()
            self.assertTrue(self.window.composer.isHidden())

    def test_offline_wifi_removal_is_explicit_and_never_starts_a_session(self):
        remote = wireless.Phone(self.phone.digest, "Sample", False, True)
        self.window.picker.show_phones(0, [remote], "")
        with (
            patch.object(desk.DeskDialog, "exec") as ask,
            patch("iphonedesk.device.wireless.forget_wifi") as forget,
        ):
            ask.return_value = desk.QDialog.DialogCode.Rejected
            self.window.picker.forget_wifi()
            forget.assert_not_called()
            ask.return_value = desk.QDialog.DialogCode.Accepted
            self.window.picker.forget_wifi()
            forget.assert_called_once_with(remote.digest)
        self.assertFalse(self.engine.enabled)
        self.assertIsNone(self.window.picker.selected_phone())
        self.settings.remove.assert_called_once_with("phones/" + remote.digest)

    def test_closing_to_the_tray_ends_view_only_share_and_keeps_preference_without_reconnecting(self):
        self.live()
        self.engine.frames.append(video_frame())
        self.send_to_tray()
        self.app.processEvents()
        self.assertTrue(self.engine.minimized)
        self.assertFalse(self.engine.enabled or self.engine.running)
        self.assertFalse(self.engine.frames)
        self.assertIsNone(self.window.view.history)
        self.engine.status.emit(self.engine.generation, "pause", "Stopped")
        self.window.restore_window()
        self.app.processEvents()
        self.assertFalse(self.engine.enabled or self.engine.running)
        self.assertTrue(self.window.picker.view_check.isChecked())
        self.assertTrue(self.window.picker.isVisible())
        self.assertFalse(self.engine.minimized)
        self.assertTrue(self.window.bottom.isHidden() and self.window.pc.isHidden())
        self.assertIsNone(self.window.view.focusProxy())
        self.engine.send.assert_not_called()

    def test_return_to_control_requires_new_connection(self):
        self.live()
        self.window.toggle()
        self.assertFalse(self.engine.running)
        self.window.status("pause", "Stopped")
        self.window.picker.show_phones(self.engine.generation, [self.phone], "")
        self.assertTrue(self.window.picker.view_check.isChecked())
        self.window.picker.view_check.setChecked(False)
        QTest.mouseClick(self.window.picker.connect_btn, LEFT)
        self.engine.running = True
        self.window.status("live", "USB")
        self.app.processEvents()
        self.assertFalse(self.engine.view_only)
        self.assertTrue(self.window.pc.isVisible() and self.window.bottom.isVisible())
        self.assertIs(self.window.view.focusProxy(), self.window.pc)
        self.assertEqual(self.window.brand.text(), "iPhoneDesk")


if __name__ == "__main__":
    unittest.main(verbosity=2)
