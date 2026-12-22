"""Use synthetic connections and off-screen windows. Never open a real issue or clipboard."""

import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pymobiledevice3.exceptions import (
    InvalidHostIDError,
    LockdownError,
    NotTrustedError,
    PasswordRequiredError,
)
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QLabel, QPushButton, QScrollArea

from iphonedesk import connection, metrics
from iphonedesk.device import wireless
from iphonedesk.device.link import CoverState, LinkLost, NotReady
from iphonedesk.diagnostics import Code, ConnectionLog, Scan, Stage
from iphonedesk.engine import Engine, failure_code, status_for
from iphonedesk.media.session import MediaSession
from iphonedesk.ui import diagnostics as ui
from iphonedesk.ui.language import Language
from tests.fixtures import WindowTestCase, app_screen, video_frame

PRIVATE = "private-phone 192.168.0.87 C:/Users/test 1234-ABCD typed-text clipboard"


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_a_missing_pairing_gets_the_trust_hint(self):
        self.enterContext(patch.object(wireless, "usb_devices", return_value={PRIVATE: PRIVATE}))
        self.enterContext(patch.object(wireless, "wifi_listing", return_value=(set(), {}, {})))
        self.enterContext(patch.object(wireless, "allowed_phones", return_value=None))
        tunnel = self.enterContext(patch("pymobiledevice3.remote.userspace_tunnel.UserspaceRsdTunnel"))
        save = self.enterContext(patch.object(wireless, "remember"))
        for error, code in [
            (TimeoutError(PRIVATE), Code.TIMEOUT),
            (OSError(PRIVATE), Code.USB_READ),
            (LockdownError(PRIVATE, "device-id", "27.0"), Code.USB_READ),
            (NotTrustedError(PRIVATE), Code.TRUST),
            (InvalidHostIDError(PRIVATE), Code.PAIRING),
            (PasswordRequiredError(PRIVATE), Code.LOCKED),
            (NotReady(PRIVATE), Code.USB_READ),
            (NotReady(PRIVATE, code=Code.TRUST), Code.TRUST),
            (NotReady(PRIVATE, code=Code.IDENTITY), Code.IDENTITY),
            (NotReady(PRIVATE, code=Code.DEVICE_TYPE), Code.DEVICE_TYPE),
        ]:
            with self.subTest(code=code), patch.object(wireless, "usb_name", side_effect=error):
                engine = Engine()
                received = []
                engine.discovered.connect(lambda *args, seen=received: seen.append(args))
                await engine.scan(0)
                self.assertEqual(received, [(0, [], wireless.USB_HINTS[code])])
                hint = Language("en")(received[0][2])
                self.assertTrue(hint.isascii() or hint.replace("’", "'").isascii())
                self.assertEqual("trust" in hint.lower(), code == Code.TRUST)
                report = engine.connection_report()
                self.assertIn(f"USB scan: {code}", report)
                self.assertIn("USB: ok 0  fail 0  cancel 0", report)
                self.assertNotIn(PRIVATE, report)
        tunnel.assert_not_called()
        save.assert_not_called()

    def test_connection_failures_are_not_inferred_from_words_in_a_message(self):
        for error in (
            LockdownError(PRIVATE, "device-id", "27.0"),
            OSError("pairing trust lockdown password"),
        ):
            self.assertEqual(failure_code(error), Code.ERROR)
            self.assertNotIn("신뢰", status_for(error))
        for error, code in (
            (PasswordRequiredError(PRIVATE), Code.LOCKED),
            (InvalidHostIDError(PRIVATE), Code.PAIRING),
            (NotTrustedError(PRIVATE), Code.TRUST),
        ):
            self.assertEqual(failure_code(error), code)
            self.assertEqual(status_for(error), wireless.USB_HINTS[code])

    async def test_early_usb_selection_does_not_report_an_old_search_or_wait_for_wifi(self):
        engine = Engine()

        async def early(on_usb):
            on_usb(wireless.Phone(PRIVATE, usb=True))
            engine.change(True, "usb", PRIVATE)
            return [], "", Scan(Code.TIMEOUT, Code.OFFLINE)

        with patch.object(wireless, "discover", early):
            await engine.scan(0)
        self.assertIn("USB scan: ok", engine.connection_report())
        self.assertIn("Wi-Fi scan: not_checked", engine.connection_report())

    async def test_partial_scan_keeps_trusted_phone_without_auto_selecting_or_leaking_names(self):
        with (
            patch.object(wireless, "usb_devices", return_value={"a": "a", "b": "b", "c": "c"}),
            patch.object(
                wireless,
                "usb_name",
                side_effect=[PRIVATE, NotReady(PRIVATE, code=Code.TRUST), TimeoutError()],
            ),
            patch.object(wireless, "allowed_phones", return_value=None),
            patch.object(wireless, "wifi_listing", return_value=({"a"}, {}, {"a": wireless.PAIRING_MISSING})),
        ):
            early = Mock()
            phones, _, scan = await wireless.discover(on_usb=early)
        early.assert_not_called()
        self.assertEqual([p.name for p in phones], [PRIVATE])
        self.assertEqual(scan, Scan(Code.USB_READ, Code.PAIRING))

    async def test_cancelled_scan_does_not_replace_a_newer_result(self):
        engine = Engine()

        async def stale(on_usb):
            engine.change(True, "wifi", PRIVATE)
            return [], PRIVATE, Scan(Code.TRUST, Code.OFFLINE)

        with patch.object(wireless, "discover", stale):
            await engine.scan(0)
        self.assertIn("USB scan: not_checked", engine.connection_report())


class AttemptTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.object(metrics, "COLLECTOR_HOST", "test.invalid"))
        self.engine = Engine()
        self.engine.wakeup = asyncio.Event()
        self.submit = self.enterContext(patch.object(metrics.Sharing, "submit"))

    def frame(self, gen):
        self.engine._publish_frame(gen, PRIVATE, Mock(), object(), 0, 0)

    async def attempt(self, transport, run):
        self.engine.change(True, transport, PRIVATE, address=PRIVATE, view_only=True)
        with patch.object(connection.ConnectionAttempt, "run", run):
            await asyncio.wait_for(self.engine._run_session(self.engine.generation), 2)

    async def test_only_first_frame_succeeds_and_auto_reconnect_does_not_add_attempts(self):
        e = self.engine
        e.auto_reconnect = True

        async def first(request):
            self.submit.assert_not_called()
            self.frame(request.generation)
            self.frame(request.generation)
            raise LinkLost(PRIVATE)

        await self.attempt("wifi", first)
        self.assertEqual(e.retry, 1)
        self.submit.assert_not_called()

        async def retry(request):
            self.frame(request.generation)

        with (
            patch.object(connection.ConnectionAttempt, "run", retry),
            patch("iphonedesk.recovery.RETRY_DELAYS", (0,)),
        ):
            await e._run_session(e.generation)
        self.submit.assert_not_called()
        report = e.connection_report()
        self.assertIn("Wi-Fi: ok 1  fail 0  cancel 0", report)
        self.assertIn("Last: wifi / first_frame / ok", report)
        self.assertNotIn(PRIVATE, report)

    async def test_failure_records_stage_and_stays_in_the_local_summary(self):
        e = self.engine
        e.change(True, "usb", PRIVATE)
        with (
            patch.object(connection, "find_phone", return_value=PRIVATE),
            patch.object(connection, "check_phone", side_effect=NotReady(PRIVATE, code=Code.DEVELOPER_MODE)),
        ):
            await e._run_session(e.generation)
        self.submit.assert_not_called()
        self.assertIn("Last: usb / check / developer_mode_off", e.connection_report())

        async def success(request):
            self.frame(request.generation)

        await self.attempt("usb", success)
        report = e.connection_report()
        self.assertIn("USB: ok 1  fail 1  cancel 0", report)
        self.assertIn("Last error: usb / check / developer_mode_off", report)
        self.assertNotIn(PRIVATE, report)

    async def test_stream_open_without_frame_is_not_success(self):
        async def empty(request):
            self.engine.connection_stage(request.generation, Stage.FRAME)

        await self.attempt("wifi", empty)
        self.submit.assert_not_called()
        self.assertIn("first_frame / no_frame", self.engine.connection_report())

    async def test_superseded_frame_cancel_and_registration_are_never_submitted(self):
        async def replaced(request):
            self.engine.change(True, "wifi", "replacement")
            self.frame(request.generation)
            raise TimeoutError(PRIVATE)

        await self.attempt("usb", replaced)
        self.engine.change(False)

        async def setup(request):
            return PRIVATE

        for mode in ("allow", "register", "pair", "check_usb", "check_wifi", "address"):
            await self.attempt(mode, setup)
        self.submit.assert_not_called()
        report = self.engine.connection_report()
        self.assertIn("USB: ok 0  fail 0  cancel 1", report)
        self.assertIn("Wi-Fi: ok 0  fail 0  cancel 1", report)
        self.assertNotIn(PRIVATE, report)

    async def test_repeated_successful_connections_never_trigger_sharing(self):
        async def connect(request):
            self.frame(request.generation)

        for _ in range(10):
            await self.attempt("wifi", connect)
        self.assertIn("Wi-Fi: ok 10  fail 0  cancel 0", self.engine.connection_report())
        self.submit.assert_not_called()

    def test_report_cannot_format_unknown_codes(self):
        log = ConnectionLog()
        log.scan = Scan(PRIVATE, PRIVATE)
        log.select(1, PRIVATE)
        log.select(2, "usb")
        log.stage(2, PRIVATE)
        log.finish(2, PRIVATE)
        self.assertNotIn(PRIVATE, log.report())
        self.assertIn("usb / find / error", log.report())


class DiagnosticMenuTests(WindowTestCase):
    def actions(self):
        menu = self.window.settings_actions()
        self.addCleanup(menu.deleteLater)
        settings = next(a.menu() for a in menu.actions() if a.text() == self.window.ui("연결 설정"))
        self.assertLessEqual(settings.sizeHint().width(), 322)
        return {a.text(): a for a in settings.actions()}

    def configure(self):
        self.enterContext(patch.object(metrics, "COLLECTOR_HOST", "test.invalid"))
        self.settings.status.return_value = QSettings.Status.NoError
        self.open_window((322, 442))

    def test_unconfigured_build_has_report_but_cannot_opt_in(self):
        self.enterContext(patch.object(metrics, "COLLECTOR_HOST", ""))
        self.open_window((322, 442))
        self.assertIsNone(self.window.activity.offer_timer)
        self.assertTrue(self.actions()["연결 진단 요약…"].isEnabled())
        self.assertFalse(self.actions()["사용 통계 공유 꺼짐"].isEnabled())
        self.window.activity.sharing.enable(True)
        self.assertIsNone(self.window.activity.sharing.permission)

    def test_enable_requires_approval_and_disable_revokes_before_writing(self):
        self.configure()
        self.settings.reset_mock()
        action = self.actions()["사용 통계 공유"]
        self.assertFalse(action.isChecked())
        with patch.object(ui.DeskDialog, "exec", return_value=QDialog.DialogCode.Rejected):
            action.trigger()
        self.assertFalse(action.isChecked())
        self.settings.setValue.assert_called_once_with(ui.PROMPTED, True)
        self.assertIsNone(self.window.activity.offer_timer)
        with patch.object(ui.DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            action.trigger()
        self.assertTrue(action.isChecked())
        self.assertIsNotNone(self.window.activity.sharing.permission)
        self.settings.setValue.assert_called_once_with(ui.PROMPTED, True)
        observed = []
        self.settings.remove.side_effect = lambda key: observed.append(
            self.window.activity.sharing.permission
        )
        action.trigger()
        self.assertEqual(observed, [None, None])
        self.assertIsNone(self.window.activity.history)
        self.assertFalse(self.window.activity.timer.isActive())
        self.assertEqual(
            [c.args[0] for c in self.settings.remove.call_args_list[-2:]],
            [self.window.activity.key, ui.CONSENT],
        )
        self.assertFalse(action.isChecked())

    def test_local_trial_never_reads_or_persists_consent(self):
        self.enterContext(patch.object(metrics, "COLLECTOR_HOST", "test.invalid"))
        self.settings.status.return_value = QSettings.Status.NoError
        self.open_window((322, 442), local_stats_port=12345)
        self.assertIsNone(self.window.activity.offer_timer)
        self.assertNotIn(ui.CONSENT, [c.args[0] for c in self.settings.value.call_args_list])
        self.settings.reset_mock()
        action = self.actions()["사용 통계 공유"]
        self.assertFalse(action.isChecked())
        with patch.object(ui.DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            action.trigger()
        self.assertIsNotNone(self.window.activity.sharing.permission)
        action.trigger()
        self.assertIsNone(self.window.activity.sharing.permission)
        self.settings.setValue.assert_not_called()
        self.settings.remove.assert_called_once_with(self.window.activity.key)

    def test_failed_opt_out_write_cannot_restore_consent_after_restart(self):
        self.configure()
        profile = Path(self.enterContext(TemporaryDirectory())) / "profile.ini"

        def reopen():
            self.window.settings = QSettings(str(profile), QSettings.Format.IniFormat)
            self.window.activity = ui.Activity(self.window, None)
            return self.window.activity

        first = reopen()
        with patch.object(ui.DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            first.toggle(True)
        self.assertIsNotNone(first.sharing.permission)
        self.assertFalse(self.window.settings.contains(ui.CONSENT))
        first.close()
        grant = self.window.settings.value(ui.CONSENT)
        self.assertEqual(grant[0], first.sharing.scope)
        marker = ui._resume_file(grant[1])
        self.assertEqual(marker.read_bytes(), b"")
        resumed = reopen()
        self.assertIsNotNone(resumed.sharing.permission)
        self.assertFalse(marker.exists())
        self.assertFalse(self.window.settings.contains(ui.CONSENT))
        self.assertNotIn(resumed.sharing.scope, profile.read_text(encoding="utf-8"))
        # Simulate a profile that becomes unwritable. Preserve its last on-disk state.
        self.window.settings = self.settings
        self.settings.status.return_value = QSettings.Status.AccessError
        resumed.toggle(False)
        self.assertIsNone(resumed.sharing.permission)
        self.assertFalse(resumed.timer.isActive())
        resumed.close()
        self.assertIsNone(reopen().sharing.permission)

    def test_failed_startup_consumption_cannot_resume_from_an_unchanged_profile(self):
        self.configure()
        profile = Path(self.enterContext(TemporaryDirectory())) / "window.ini"
        self.window.settings = QSettings(str(profile), QSettings.Format.IniFormat)
        first = ui.Activity(self.window, None)
        with patch.object(ui.DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            first.toggle(True)
        first.close()
        grant = self.window.settings.value(ui.CONSENT)
        self.assertTrue(grant)
        before = profile.read_bytes()
        # Simulate an INI that is readable but rejects replacement during startup.
        self.window.settings = self.settings
        self.settings.value.return_value = grant
        self.settings.status.return_value = QSettings.Status.AccessError
        failed = ui.Activity(self.window, None)
        self.assertIsNone(failed.sharing.permission)
        self.assertFalse(failed.timer.isActive())
        failed.close()
        self.assertEqual(profile.read_bytes(), before)
        self.window.settings = QSettings(str(profile), QSettings.Format.IniFormat)
        reopened = ui.Activity(self.window, None)
        self.assertIsNone(reopened.sharing.permission)
        self.assertFalse(reopened.timer.isActive())
        self.assertFalse(self.window.settings.contains(ui.CONSENT))

    def test_activity_cannot_be_enabled_without_lock_notifications_but_can_be_stopped(self):
        self.configure()
        self.window.wts = False
        current = self.window.activity
        with patch.object(self.window, "monitor_session"), patch.object(ui.DeskDialog, "exec") as prompt:
            current.toggle(True)
            prompt.assert_not_called()
            self.assertIsNone(current.sharing.permission)
            current.start()
            current.toggle(False)
            self.assertIsNone(current.sharing.permission)
            self.assertFalse(current.timer.isActive())

    def test_abrupt_exit_and_old_consent_cannot_start_counting(self):
        self.configure()
        profile = Path(self.enterContext(TemporaryDirectory())) / "profile.ini"
        self.window.settings = settings = QSettings(str(profile), QSettings.Format.IniFormat)
        scope = self.window.activity.sharing.scope
        settings.setValue("activityConsentV1/" + ui.EDITION, scope)
        settings.sync()
        current = ui.Activity(self.window, None)
        self.assertIsNone(current.sharing.permission)
        with patch.object(ui.DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            current.toggle(True)
        self.assertIsNotNone(current.sharing.permission)
        current.stop()  # No normal close callback ran.
        self.window.settings = QSettings(str(profile), QSettings.Format.IniFormat)
        self.assertIsNone(ui.Activity(self.window, None).sharing.permission)

    def test_lock_during_activity_consent_discards_the_response(self):
        self.configure()

        def locked():
            self.window.revoke_session()
            return QDialog.DialogCode.Accepted

        with patch.object(ui.DeskDialog, "exec", side_effect=locked):
            self.window.activity.toggle(True)
        self.assertIsNone(self.window.activity.sharing.permission)
        self.settings.setValue.assert_called_once_with(ui.PROMPTED, True)

    def test_no_automatic_upgrade_from_connection_consent_and_no_history_without_permission(self):
        self.configure()
        scope = self.window.activity.sharing.scope
        for value in (
            True,
            "true",
            "https://different.invalid/v1/activity",
            "https://test.invalid/v1/connections",
            scope,
        ):
            self.settings.value.reset_mock()
            self.settings.value.return_value = value
            activity = ui.Activity(self.window, None)
            # A bare endpoint from an earlier release cannot grant access by itself.
            self.assertIsNone(activity.sharing.permission)
            self.assertFalse(activity.timer.isActive())
            self.assertEqual(self.settings.value.call_args_list[0].args[0], ui.CONSENT)
            self.assertEqual(self.settings.value.call_count, 1)
            activity.stop()

    def test_unavailable_marker_changed_destination_and_malformed_grants_keep_sharing_off(self):
        self.configure()
        scope = self.window.activity.sharing.scope
        folder = Path(self.enterContext(TemporaryDirectory()))
        marker = folder / "once"
        token = "a" * 32
        for value in ([scope, "../other"], [scope, 123], [scope], True):
            with patch.object(ui, "_resume_file") as lookup:
                self.settings.value.return_value = value
                self.assertIsNone(ui.Activity(self.window, None).sharing.permission)
                lookup.assert_not_called()
        with patch.object(ui, "_resume_file", return_value=marker):
            self.settings.value.return_value = [scope, token]
            self.assertIsNone(ui.Activity(self.window, None).sharing.permission)
            marker.touch()
            self.settings.value.return_value = ["https://other.invalid/v1/activity", token]
            self.assertIsNone(ui.Activity(self.window, None).sharing.permission)
            self.assertFalse(marker.exists())
            self.settings.value.return_value = [scope, token]
            marker.touch()
            same = ui.Activity(self.window, None)
            self.assertIsNotNone(same.sharing.permission)
            self.assertTrue(same.timer.isActive())
            self.assertFalse(marker.exists())
            same.stop()

    def test_only_an_empty_regular_file_can_resume_sharing(self):
        self.configure()
        scope = self.window.activity.sharing.scope
        folder = Path(self.enterContext(TemporaryDirectory()))
        unexpected = folder / "once"
        unexpected.write_bytes(b"unrelated content")
        self.settings.value.return_value = [scope, "a" * 32]
        for path in (folder, unexpected):
            with patch.object(ui, "_resume_file", return_value=path):
                self.assertIsNone(ui.Activity(self.window, None).sharing.permission)
        self.assertEqual(unexpected.read_bytes(), b"unrelated content")

    def test_failed_exit_write_disarms_the_resume_marker(self):
        self.configure()
        activity = self.window.activity
        activity.start()
        marker = Path(self.enterContext(TemporaryDirectory())) / "once"
        with patch.object(ui, "_resume_file", return_value=marker):
            self.settings.status.return_value = QSettings.Status.AccessError
            activity.close()
            self.assertIsNone(activity.sharing.permission)
            self.assertFalse(marker.exists())
        with patch.object(ui, "_resume_file", side_effect=PermissionError):
            self.settings.status.return_value = QSettings.Status.NoError
            self.settings.reset_mock()
            activity.start()
            activity.close()
            self.settings.setValue.assert_not_called()
            self.assertIsNone(activity.sharing.permission)

    def test_settings_errors_fail_closed(self):
        self.configure()
        sharing = self.window.activity.sharing
        self.settings.value.return_value = sharing.scope
        self.settings.status.return_value = QSettings.Status.AccessError
        self.assertIsNone(ui.Activity(self.window, None).sharing.permission)
        with patch.object(ui.DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            self.actions()["사용 통계 공유"].trigger()
        self.assertIsNone(sharing.permission)
        self.assertIn("저장하지 못했습니다", self.window.message.text())

    def check_consent(self, *, local):
        win = self.window
        sharing = win.activity.sharing

        def review(dialog):
            dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
            dialog.show()
            self.app.processEvents()
            area = dialog.findChild(QScrollArea)
            toggle = dialog.findChild(QPushButton, "detailsToggle")
            compact = dialog.size()
            initial = area.widget().height()
            labels = dialog.findChildren(QLabel, "description")
            summary = [label.text() for label in labels if label.isVisible()]
            self.assertEqual(len(summary), 2)
            ko = win.ui.code == "ko"
            self.assertIn(("이 PC에서만" if ko else "this PC") if local else "iPhoneDesk", summary[0])
            self.assertIn("기기 식별자" if ko else "device IDs", summary[1])
            self.assertIn("동의하지 않아도" if ko else "without sharing", summary[1])
            self.assertNotIn(sharing.scope, " ".join(summary))
            self.assertEqual(toggle.text(), win.ui("자세히 보기"))
            self.assertEqual(dialog.approve.text(), "동의함" if ko else "Agree")
            decline = next(b for b in dialog.findChildren(QPushButton) if b.isDefault())
            self.assertEqual(decline.text(), "동의 안함" if ko else "Decline")
            self.assertEqual(decline.size(), dialog.approve.size())
            self.assertLess(decline.geometry().right(), dialog.approve.geometry().left())

            QTest.keyClick(toggle, Qt.Key.Key_Space)
            self.app.processEvents()
            self.assertTrue(dialog.isVisible())
            self.assertEqual(toggle.text(), win.ui("접기"))
            self.assertGreater(area.widget().height(), initial)
            self.assertFalse(dialog.approve.isDefault())
            self.assertIsNone(sharing.permission)
            text = " ".join(label.text() for label in labels if label.isVisible())
            thresholds = ("5분", "최근 7일 중 3일") if ko else ("5 minutes", "3 of the last 7")
            for phrase in (*thresholds, "UTC", sharing.scope):
                self.assertIn(phrase, text)
            self.assertEqual("30일" in text if ko else "30 days" in text, not local)
            self.assertEqual("IP" in text, not local)
            self.assertEqual("Cloudflare" in text, not local)
            self.assertEqual(("백업에 최대 7일" if ko else "backups for up to 7 days") in text, not local)
            for label in labels:
                self.assertTrue(label.isVisible())
                self.assertGreaterEqual(label.height(), label.heightForWidth(label.width()))

            QTest.mouseClick(toggle, Qt.MouseButton.LeftButton)
            self.app.processEvents()
            self.assertEqual(dialog.size(), compact)
            self.assertEqual([label.text() for label in labels if label.isVisible()], summary)
            self.assertTrue(dialog.isVisible())
            QTest.keyClick(dialog, Qt.Key.Key_Escape)
            return dialog.result()

        for language in ("ko", "en"):
            win.set_language(language)
            with patch.object(ui.DeskDialog, "exec", review):
                win.activity.toggle(True)
            self.assertFalse(self.actions()[win.ui("사용 통계 공유")].isChecked())
            self.assertIsNone(sharing.permission)
            self.assertIsNone(win.activity.history)

    def test_local_trial_keeps_destination_and_thresholds_available_before_consent(self):
        self.open_window((322, 442), local_stats_port=12345)
        self.assertEqual(self.window.activity.sharing.scope, "http://127.0.0.1:12345/v1/activity")
        self.check_consent(local=True)

    def test_server_consent_includes_retention_and_ip_disclosures_without_opt_in(self):
        self.configure()
        self.assertEqual(self.window.activity.sharing.scope, "https://test.invalid/v1/activity")
        self.check_consent(local=False)

    def test_review_copies_the_visible_snapshot_only_and_opens_an_empty_form(self):
        self.open_window((322, 442))
        self.engine.change(True, "wifi", PRIVATE)
        self.open_form = self.enterContext(patch.object(ui.QDesktopServices, "openUrl", return_value=True))
        clipboard = self.enterContext(patch.object(ui.QGuiApplication, "clipboard"))
        for language in ("ko", "en"):
            self.window.set_language(language)
            self.open_form.reset_mock()
            clipboard.reset_mock()
            dialogs = []
            with patch.object(ui.DeskDialog, "exec", lambda dialog, seen=dialogs: seen.append(dialog)):
                self.actions()[self.window.ui("연결 진단 요약…")].trigger()
            (dialog,) = dialogs
            panel = dialog.findChild(ui.ReportPanel)
            preview = panel.findChild(QLabel, "connectionReport")
            self.assertEqual(preview.textFormat(), Qt.TextFormat.PlainText)
            self.assertNotIn(PRIVATE, preview.text())
            self.assertEqual(preview.text(), self.engine.connection_report())
            self.open_form.assert_not_called()
            clipboard.assert_not_called()
            self.engine.change(True, "usb", PRIVATE)
            panel.copy.click()
            clipboard.return_value.setText.assert_called_once_with(preview.text())
            clipboard.return_value.text.assert_not_called()
            self.open_form.assert_not_called()
            panel.bug.click()
            self.assertEqual(self.open_form.call_args.args[0].toString(), ui.BUG_FORM)


class ActivityOfferTests(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(metrics, "COLLECTOR_HOST", "test.invalid"))
        self.submit = self.enterContext(patch.object(metrics.Sharing, "submit"))
        self.open_window((322, 442))
        self.activity = self.window.activity
        path = Path(self.enterContext(TemporaryDirectory())) / "profile.ini"
        self.window.settings = QSettings(str(path), QSettings.Format.IniFormat)
        self.active = self.enterContext(patch.object(self.window, "isActiveWindow", return_value=True))
        self.enterContext(patch.object(ui.QApplication, "mouseButtons", return_value=Qt.MouseButton.NoButton))
        self.prompt = self.enterContext(
            patch.object(ui.DeskDialog, "exec", return_value=QDialog.DialogCode.Rejected)
        )

    def connect(self):
        engine = self.engine
        engine.change(True, "wifi", PRIVATE, view_only=True)
        engine.running = True
        self.cover = app_screen()
        engine.media = MediaSession(engine, SimpleNamespace(cover=self.cover), engine.generation)
        engine.media.latest = video_frame()
        engine.status.emit(engine.generation, "live", "Wi-Fi")
        self.window.view.frame(engine.media.latest)

    def test_offer_waits_for_displayed_unlocked_video_and_uninterrupted_foreground(self):
        self.engine.status.emit(self.engine.generation + 1, "live", "stale")
        self.assertFalse(self.activity.offer_timer.isActive())
        self.connect()
        self.assertTrue(self.activity.offer_timer.isActive())
        self.window.view.lost()
        self.activity.offer()
        self.window.view.frame(self.engine.media.latest)
        self.cover.update({"lockScreenVisible": True})
        self.activity.offer()
        self.cover.update({"lockScreenVisible": False})
        self.engine.media.latest = video_frame()
        self.engine.paused = True
        self.activity.offer()
        self.engine.paused = False
        self.window.wts = False
        self.activity.offer()
        self.window.wts = True
        self.active.return_value = False
        self.activity.offer()
        self.active.return_value = True
        for blocked in ("activeModalWidget", "activePopupWidget", "mouseButtons"):
            with patch.object(ui.QApplication, blocked, return_value=object()):
                self.activity.offer()
        self.prompt.assert_not_called()
        self.assertFalse(self.window.settings.contains(ui.PROMPTED))
        self.assertIsNone(self.activity.history)
        self.activity.offer_timer.timeout.emit()
        self.prompt.assert_called_once()
        self.assertIsNone(self.activity.sharing.permission)
        self.submit.assert_not_called()

    def test_decline_survives_reconnect_and_restart_without_granting_consent(self):
        self.connect()
        self.activity.offer()
        self.connect()
        self.activity.offer()
        self.prompt.assert_called_once()
        self.assertEqual(self.window.settings.allKeys(), [ui.PROMPTED])
        self.assertIsNone(self.activity.history)
        self.assertFalse(self.activity.timer.isActive())
        self.window.settings = QSettings(self.window.settings.fileName(), QSettings.Format.IniFormat)
        reopened = ui.Activity(self.window, None)
        self.connect()
        self.assertIsNone(reopened.offer_timer)
        self.assertIsNone(reopened.sharing.permission)
        self.prompt.return_value = QDialog.DialogCode.Accepted
        reopened.toggle(True)
        self.assertIsNotNone(reopened.sharing.permission)
        reopened.toggle(False)
        self.assertEqual(self.window.settings.allKeys(), [ui.PROMPTED])
        self.assertIsNone(ui.Activity(self.window, None).offer_timer)
        self.submit.assert_not_called()

    def test_explicit_acceptance_starts_counting_once_after_dialog_returns(self):
        self.connect()

        def accept():
            self.assertIsNone(self.activity.history)
            self.assertIsNone(self.activity.sharing.permission)
            self.activity.offer()
            self.activity.toggle(True)
            return QDialog.DialogCode.Accepted

        self.prompt.side_effect = accept
        self.activity.offer()
        self.prompt.assert_called_once()
        self.assertIsNotNone(self.activity.sharing.permission)
        self.assertTrue(self.activity.timer.isActive())
        self.assertEqual(self.activity.history.elapsed, 0)
        self.submit.assert_not_called()
        self.activity.toggle(False)
        self.connect()
        self.activity.offer()
        self.prompt.assert_called_once()

    def test_close_button_declines_and_never_prompts_again(self):
        self.connect()

        def dismiss():
            dialog = self.activity.prompt
            dialog.show()
            dialog.findChild(QPushButton, "close").click()
            self.assertFalse(dialog.isVisible())
            return dialog.result()

        self.prompt.side_effect = dismiss
        self.activity.offer()
        self.connect()
        self.activity.offer()
        self.prompt.assert_called_once()
        self.assertIsNone(self.activity.sharing.permission)
        self.assertEqual(self.window.settings.allKeys(), [ui.PROMPTED])

    def test_reconnecting_during_invitation_invalidates_acceptance(self):
        self.connect()

        def reconnect():
            self.connect()
            return QDialog.DialogCode.Accepted

        self.prompt.side_effect = reconnect
        self.activity.offer()
        self.assertIsNone(self.activity.sharing.permission)
        self.assertIsNone(self.activity.offer_timer)

    def test_lock_during_invitation_invalidates_acceptance_even_after_unlock(self):
        self.connect()

        def lock():
            self.cover.update({"lockScreenVisible": True})
            self.cover.update({"lockScreenVisible": False})
            self.engine.media.latest = video_frame()
            return QDialog.DialogCode.Accepted

        self.prompt.side_effect = lock
        self.activity.offer()
        self.assertIsNone(self.activity.sharing.permission)
        self.assertIsNone(self.activity.offer_timer)

    def test_disabling_sharing_during_invitation_cancels_positive_result(self):
        self.connect()

        def disable():
            self.activity.toggle(False)
            return QDialog.DialogCode.Accepted

        self.prompt.side_effect = disable
        self.activity.offer()
        self.assertIsNone(self.activity.sharing.permission)
        self.assertEqual(self.window.settings.allKeys(), [ui.PROMPTED])

    def test_unwritable_preferences_never_open_an_automatic_prompt(self):
        self.connect()
        self.window.settings = self.settings
        self.settings.status.return_value = QSettings.Status.AccessError
        self.activity.offer()
        self.prompt.assert_not_called()
        self.assertIsNone(self.activity.sharing.permission)
        self.assertIsNone(self.activity.offer_timer)


class ActivityWindowTests(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.settings.status.return_value = QSettings.Status.NoError
        self.open_window((322, 442), local_stats_port=12345)
        self.activity = self.window.activity
        self.day = metrics.utc_day()
        self.enterContext(patch.object(ui, "utc_day", side_effect=lambda: self.day))
        self.submit = self.enterContext(patch.object(self.activity.sharing, "submit"))
        self.enterContext(patch.object(ui.DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted))
        self.engine.change(True, "wifi", PRIVATE, view_only=True)
        self.engine.running = True
        self.window.state = "live"
        self.cover = CoverState()
        self.cover.update({"lockScreenVisible": False})
        self.engine.media = MediaSession(
            self.engine, SimpleNamespace(cover=self.cover), self.engine.generation
        )
        self.engine.media.latest = object()
        self.now = 0

    def seconds(self, seconds):
        for _ in range(seconds):
            self.now += 1000
            self.activity.observe(self.day, self.now)

    def test_only_opted_in_visible_video_counts_even_in_view_only_mode(self):
        self.seconds(301)
        self.assertIsNone(self.activity.history)
        self.activity.toggle(True)
        self.assertTrue(self.engine.view_only)
        self.seconds(121)
        self.window.hide()
        self.seconds(300)
        self.window.show()
        self.seconds(61)
        self.cover.update({"lockScreenVisible": True})
        self.seconds(300)
        self.cover.update({"lockScreenVisible": False})
        self.engine.media.latest = object()
        self.seconds(61)
        self.engine.paused = True
        self.seconds(300)
        self.engine.paused = False
        self.engine.minimized = True
        self.seconds(300)
        self.engine.minimized = False
        with patch.object(self.engine, "picture_current", return_value=False):
            self.seconds(300)
        self.seconds(60)
        self.assertEqual(self.activity.history.elapsed, 299000)
        self.submit.assert_not_called()
        self.seconds(1)
        self.seconds(300)
        self.submit.assert_called_once_with(self.activity.sharing.permission, False)
        self.settings.setValue.assert_called_with(self.activity.key, f"{self.day}:300000:1")
        self.activity.close()
        self.assertIsNone(self.activity.sharing.permission)
        self.assertIsNone(self.activity.history)

    def test_pause_and_lock_between_timer_ticks_break_the_interval(self):
        self.activity.toggle(True)
        self.seconds(2)
        self.engine.video_changed.emit(self.engine.generation, True)
        self.engine.video_changed.emit(self.engine.generation, False)
        self.seconds(1)
        self.cover.update({"lockScreenVisible": True})
        self.cover.update({"lockScreenVisible": False})
        self.engine.media.latest = object()
        self.seconds(1)
        self.assertEqual(self.activity.history.elapsed, 1000)
        self.activity.toggle(False)
        self.seconds(310)
        self.assertIsNone(self.activity.history)
        self.submit.assert_not_called()

    def test_no_send_without_persisting_the_daily_marker(self):
        self.activity.toggle(True)
        self.seconds(300)
        self.settings.status.return_value = QSettings.Status.AccessError
        self.seconds(1)
        self.assertIsNone(self.activity.sharing.permission)
        self.assertFalse(self.activity.timer.isActive())
        self.submit.assert_not_called()

    def test_consent_alone_does_not_leave_an_activity_date_on_disk(self):
        self.activity.toggle(True)
        self.settings.reset_mock()
        self.engine.paused = True
        self.seconds(310)
        self.activity.close()
        self.settings.setValue.assert_not_called()
        self.settings.remove.assert_called_once_with(self.activity.key)
        self.submit.assert_not_called()

    def test_real_preferences_restore_minutes_and_daily_marker_only_after_fresh_trial_consent(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "trial.ini"
        self.window.settings = QSettings(str(path), QSettings.Format.IniFormat)
        self.activity.toggle(True)
        self.seconds(121)
        self.activity.close()

        def reopen():
            self.window.settings = QSettings(str(path), QSettings.Format.IniFormat)
            self.activity = ui.Activity(self.window, 12346)
            self.assertIsNone(self.activity.history)
            self.assertFalse(self.activity.timer.isActive())
            self.activity.sharing.submit = self.submit
            self.seconds(301)
            self.activity.toggle(True)

        reopen()
        self.assertEqual(self.activity.history.elapsed, 120000)
        self.seconds(181)
        self.activity.close()
        reopen()
        self.seconds(301)
        self.assertEqual(self.submit.call_count, 1)
        for _ in range(2):
            self.day += 1
            self.seconds(301)
        self.assertEqual([call.args[1] for call in self.submit.call_args_list], [False, False, True])
        self.assertEqual(self.window.settings.allKeys(), [self.activity.key])
        self.assertEqual(self.window.settings.value(self.activity.key), f"{self.day}:300000:7")
        self.activity.toggle(False)
        self.assertEqual(self.window.settings.allKeys(), [])
        self.assertNotIn(PRIVATE, path.read_text(encoding="utf-8"))
