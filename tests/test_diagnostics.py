"""Use synthetic connections and off-screen windows. Never open a real issue or clipboard."""

import asyncio
import unittest
from unittest.mock import Mock, patch

from pymobiledevice3.exceptions import (
    InvalidHostIDError,
    LockdownError,
    NotTrustedError,
    PasswordRequiredError,
)
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QDialog, QLabel

from iphonedesk import connection, metrics
from iphonedesk.device import wireless
from iphonedesk.device.link import LinkLost, NotReady
from iphonedesk.diagnostics import Code, ConnectionLog, Scan, Stage
from iphonedesk.engine import Engine, failure_code, status_for
from iphonedesk.ui import diagnostics as ui
from iphonedesk.ui.language import Language
from tests.fixtures import WindowTestCase

PRIVATE = "private-phone 192.168.0.87 C:/Users/test 1234-ABCD typed-text clipboard"


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_a_missing_pairing_gets_the_trust_hint(self):
        self.enterContext(patch.object(wireless, "usb_devices", return_value={PRIVATE: PRIVATE}))
        self.enterContext(patch.object(wireless, "wifi_listing", return_value=(set(), {}, {})))
        self.enterContext(patch.object(wireless, "allowed_phones", return_value=None))
        tunnel = self.enterContext(patch.object(wireless, "UserspaceRsdTunnel"))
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
        self.engine.sharing.enable(True)
        self.permission = self.engine.sharing.permission
        self.submit = self.enterContext(patch.object(self.engine.sharing, "submit"))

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
        self.submit.assert_called_once_with(self.permission, "wifi", "ok")

        async def retry(request):
            self.frame(request.generation)

        with (
            patch.object(connection.ConnectionAttempt, "run", retry),
            patch("iphonedesk.engine.RETRY_DELAYS", (0,)),
        ):
            await e._run_session(e.generation)
        self.submit.assert_called_once()
        report = e.connection_report()
        self.assertIn("Wi-Fi: ok 1  fail 0  cancel 0", report)
        self.assertIn("Last: wifi / first_frame / ok", report)
        self.assertNotIn(PRIVATE, report)

    async def test_failure_records_stage_but_shares_only_route_and_result(self):
        e = self.engine
        e.change(True, "usb", PRIVATE)
        with (
            patch.object(connection, "find_phone", return_value=PRIVATE),
            patch.object(connection, "check_phone", side_effect=NotReady(PRIVATE, code=Code.DEVELOPER_MODE)),
        ):
            await e._run_session(e.generation)
        self.submit.assert_called_once_with(self.permission, "usb", "fail")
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
        self.submit.assert_called_once_with(self.permission, "wifi", "fail")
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

        for mode in ("allow", "register", "check_usb", "check_wifi", "address"):
            await self.attempt(mode, setup)
        self.submit.assert_not_called()
        report = self.engine.connection_report()
        self.assertIn("USB: ok 0  fail 0  cancel 1", report)
        self.assertIn("Wi-Fi: ok 0  fail 0  cancel 1", report)
        self.assertNotIn(PRIVATE, report)

    async def test_consent_during_an_attempt_does_not_backfill(self):
        self.engine.sharing.enable(False)

        async def connect(request):
            self.engine.sharing.enable(True)
            self.frame(request.generation)

        await self.attempt("wifi", connect)
        self.submit.assert_not_called()

    def test_report_cannot_format_unknown_codes(self):
        log = ConnectionLog()
        log.scan = Scan(PRIVATE, PRIVATE)
        log.select(1, PRIVATE, None)
        log.select(2, "usb", None)
        log.stage(2, PRIVATE)
        log.finish(2, PRIVATE)
        self.assertNotIn(PRIVATE, log.report())
        self.assertIn("usb / find / error", log.report())


class DiagnosticMenuTests(WindowTestCase):
    def actions(self):
        menu = self.window.make_menu()
        self.addCleanup(menu.deleteLater)
        settings = next(a.menu() for a in menu.actions() if a.text() == self.window.ui("연결 설정"))
        self.assertLessEqual(settings.sizeHint().width(), 322)
        return {a.text(): a for a in settings.actions()}

    def configure(self):
        self.enterContext(patch.object(metrics, "COLLECTOR_HOST", "test.invalid"))
        self.engine = Engine()
        self.settings.status.return_value = QSettings.Status.NoError
        self.open_window((322, 442))

    def test_unconfigured_build_has_report_but_cannot_opt_in(self):
        self.open_window((322, 442))
        self.assertTrue(self.actions()["연결 진단 요약…"].isEnabled())
        self.assertFalse(self.actions()["통계 전송 꺼짐 (서버 미설정)"].isEnabled())
        self.engine.sharing.enable(True)
        self.assertIsNone(self.engine.sharing.permission)

    def test_enable_requires_approval_and_disable_revokes_before_writing(self):
        self.configure()
        self.settings.reset_mock()
        action = self.actions()["연결 통계 공유"]
        self.assertFalse(action.isChecked())
        with patch.object(ui.DeskDialog, "exec", return_value=QDialog.DialogCode.Rejected):
            action.trigger()
        self.assertFalse(action.isChecked())
        self.settings.setValue.assert_not_called()
        with patch.object(ui.DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            action.trigger()
        self.assertTrue(action.isChecked())
        self.assertIsNotNone(self.engine.sharing.permission)
        self.settings.setValue.assert_called_once_with(ui.CONSENT, "https://test.invalid/v1/connections")
        observed = []
        self.settings.remove.side_effect = lambda key: observed.append(self.engine.sharing.permission)
        action.trigger()
        self.assertEqual(observed, [None])
        self.assertFalse(action.isChecked())

    def test_local_trial_never_reads_or_persists_consent(self):
        self.engine = Engine(local_stats_port=12345)
        self.open_window((322, 442))
        self.assertNotIn(ui.CONSENT, [c.args[0] for c in self.settings.value.call_args_list])
        self.settings.reset_mock()
        action = self.actions()["연결 통계 공유"]
        self.assertFalse(action.isChecked())
        with patch.object(ui.DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            action.trigger()
        self.assertIsNotNone(self.engine.sharing.permission)
        action.trigger()
        self.assertIsNone(self.engine.sharing.permission)
        self.settings.setValue.assert_not_called()
        self.settings.remove.assert_not_called()

    def test_scope_change_and_settings_errors_fail_closed(self):
        self.configure()
        sharing = self.engine.sharing
        for value in (True, "true", "https://different.invalid/v1/connections", sharing.scope):
            self.settings.value.return_value = value
            ui.restore(self.window)
            self.assertEqual(sharing.permission is not None, value == sharing.scope)
        self.settings.status.return_value = QSettings.Status.AccessError
        ui.restore(self.window)
        self.assertIsNone(sharing.permission)
        with patch.object(ui.DeskDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            self.actions()["연결 통계 공유"].trigger()
        self.assertIsNone(sharing.permission)
        self.assertIn("저장하지 못했습니다", self.window.message.text())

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
