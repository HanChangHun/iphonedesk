"""The only real sockets here use loopback, an ephemeral port and disposable TLS material."""

import io
import ipaddress
import json
import sqlite3
import ssl
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
from datetime import UTC, date, datetime, timedelta
from functools import partial
from http.client import HTTPSConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from iphonedesk import metrics
from tools import connection_stats as stats


def drain(sharing):
    with sharing._lock:
        thread = sharing._worker
    if thread:
        thread.join(5)
        if thread.is_alive():
            raise AssertionError("Metrics worker did not exit")


class ActiveDaysTests(unittest.TestCase):
    start = date(2026, 12, 19).toordinal()
    view = (9, 1)

    def setUp(self):
        self.usage = metrics.ActiveDays(self.start)

    def watch(self, offset, *, start=0, seconds=300, view=None):
        signals = []
        for i in range(seconds + 1):
            result = self.usage.sample(self.start + offset, (start + i) * 1000, view or self.view)
            if result is not None:
                signals.append(result)
        return signals

    def test_five_minutes_counts_once_even_after_restart_and_version_change(self):
        self.assertEqual(self.watch(0, seconds=299), [])
        self.assertIsNone(self.usage.sample(self.start, 299999, self.view))
        self.assertEqual(self.usage.elapsed, 299999)
        self.assertIs(self.usage.sample(self.start, 300000, self.view), False)
        self.assertEqual(self.watch(0, start=301), [])
        self.assertEqual(self.usage.saved(), f"{self.start}:300000:1")
        self.usage = metrics.ActiveDays(self.start, self.usage.saved())
        with patch.object(metrics, "VERSION", "2.0.0"):
            self.assertEqual(self.watch(0), [])
        self.assertEqual(self.watch(1), [False])

    def test_short_sessions_accumulate_without_counting_inactive_time(self):
        self.assertEqual(self.watch(0, seconds=90), [])
        self.usage = metrics.ActiveDays(self.start, self.usage.saved())
        self.assertEqual(self.watch(0, seconds=90, view=(1, 1)), [])
        self.assertEqual(self.watch(0, start=91, seconds=60), [])
        self.assertIsNone(self.usage.sample(self.start, 152000, None))
        self.assertEqual(self.watch(0, start=153, seconds=59), [])
        self.assertEqual(self.usage.elapsed, 299000)
        self.assertIsNone(self.usage.sample(self.start, 900000, self.view))
        self.assertIsNone(self.usage.sample(self.start, 901000, (9, 2)))
        self.assertIs(self.usage.sample(self.start, 902000, (9, 2)), False)

    def test_rolling_week_includes_today_and_expires_days_individually(self):
        for offset, regular in [(0, False), (1, False), (6, True), (7, True), (8, True), (14, False)]:
            with self.subTest(offset=offset):
                self.usage = metrics.ActiveDays(self.start + offset, self.usage.saved())
                self.assertEqual(self.watch(offset), [regular])
                self.assertEqual(self.watch(offset, start=300), [])
                self.assertLess(self.usage.days, 128)
        self.assertEqual(self.watch(999), [False])

    def test_a_day_seven_days_ago_and_short_visits_do_not_qualify(self):
        self.assertEqual(self.watch(0), [False])
        self.assertEqual(self.watch(1), [False])
        self.assertEqual(self.watch(4, seconds=299), [])
        self.assertEqual(self.watch(7), [False])
        self.assertEqual(self.watch(8), [False])
        self.assertEqual(self.watch(9), [True])

    def test_midnight_does_not_carry_seconds_or_allow_a_reversed_clock_to_repeat_a_day(self):
        self.assertEqual(self.watch(0, seconds=299), [])
        self.assertEqual(self.watch(1, start=300, seconds=1), [])
        self.assertEqual(self.usage.elapsed, 1000)
        self.assertEqual(self.watch(1, start=301, seconds=299), [False])
        self.usage = metrics.ActiveDays(self.start, self.usage.saved())
        self.assertEqual(self.watch(0), [])
        self.assertEqual(self.watch(1), [])
        self.assertEqual(self.watch(2), [False])

    def test_corrupt_settings_and_inconsistent_markers_are_ignored(self):
        for value in (
            None,
            True,
            b"private",
            "0:300000:1",
            "9999999:300000:1",
            "x" * 4096,
            f"{self.start}:300001:1",
            f"{self.start}:0:1",
            f"{self.start}:0:128",
            f"{self.start}:300000:0",
            f"{self.start}:-1:2",
            f"{self.start}:3:2:extra",
        ):
            with self.subTest(value=str(value)[:50]):
                usage = metrics.ActiveDays(self.start, value)
                self.assertEqual(usage.saved(), f"{self.start}:0:0")


class SharingTests(unittest.TestCase):
    def setUp(self):
        self.connection = self.enterContext(patch.object(metrics, "HTTPSConnection"))
        self.enterContext(patch.object(metrics, "COLLECTOR_HOST", "collector.invalid"))
        self.enterContext(patch.object(metrics, "VERSION", "1.2.3"))
        self.sharing = metrics.Sharing()
        self.addCleanup(drain, self.sharing)

    def test_no_opt_in_no_network_and_no_backfill(self):
        sharing = self.sharing
        sharing.submit(None, True)
        sharing.enable("true")
        self.assertIsNone(sharing.permission)
        sharing.enable(True)
        sharing.submit(None, False)
        sharing.submit(object(), False)
        self.connection.assert_not_called()

    def test_only_version_and_boolean_no_followup_or_redirect(self):
        self.sharing.enable(True)
        result = self.connection.return_value.getresponse.return_value
        result.status = 307
        result.getheader.return_value = "https://elsewhere.invalid/"
        self.sharing.submit(self.sharing.permission, False)
        drain(self.sharing)
        self.connection.assert_called_once_with("collector.invalid", timeout=4)
        self.connection.return_value.request.assert_called_once_with(
            "POST",
            "/v1/activity",
            b'{"version":"1.2.3","regular":false}',
            {"Content-Type": "application/json"},
        )
        self.connection.return_value.close.assert_called_once()
        result.getheader.assert_not_called()

    def test_invalid_versions_and_anything_other_than_a_boolean_never_leave(self):
        self.sharing.enable(True)
        for value in ("wifi", "fail", "device name", 1, 0, "true", None, {}, b"false"):
            self.sharing.submit(self.sharing.permission, value)
        with patch.object(metrics, "VERSION", "1.0.0+private-device"):
            self.sharing.submit(self.sharing.permission, True)
        self.connection.assert_not_called()

    def test_revocation_during_connect_drops_the_request_and_invalidates_prior_consent(self):
        started = threading.Event()
        resume = threading.Event()

        def slow_connect():
            started.set()
            resume.wait(5)

        self.connection.return_value.connect.side_effect = slow_connect
        self.sharing.enable(True)
        old = self.sharing.permission
        try:
            self.sharing.submit(old, False)
            self.assertTrue(started.wait(2))
            for _ in range(50):
                self.sharing.submit(old, True)
            self.connection.assert_called_once()
            self.sharing.enable(False)
            self.sharing.enable(True)
            self.assertIsNot(self.sharing.permission, old)
            self.sharing.submit(old, False)
        finally:
            resume.set()
            drain(self.sharing)
        self.connection.return_value.request.assert_not_called()
        self.sharing.submit(self.sharing.permission, True)
        drain(self.sharing)
        self.connection.return_value.request.assert_called_once()

    def test_collector_failure_or_thread_start_failure_does_not_interrupt_the_app(self):
        self.sharing.enable(True)
        with patch.object(threading.Thread, "start", side_effect=RuntimeError):
            self.sharing.submit(self.sharing.permission, True)
        self.assertIsNone(self.sharing._worker)
        self.connection.return_value.connect.side_effect = TimeoutError("private")
        self.sharing.submit(self.sharing.permission, False)
        drain(self.sharing)
        self.connection.assert_called_once()
        self.connection.return_value.request.assert_not_called()
        self.assertIsNone(self.sharing._worker)


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(stats, "today", return_value=date(2026, 12, 19)))
        self.path = Path(self.enterContext(TemporaryDirectory())) / "집계.sqlite"
        self.collector = stats.Collector(self.path, ["1.2.3", "1.3.0"])
        self.data = b'{"version":"1.2.3","regular":true}'

    def post(self, data=None, **options):
        data = self.data if data is None else data
        env = {
            "PATH_INFO": "/v1/activity",
            "CONTENT_TYPE": "application/json",
            "REQUEST_METHOD": "POST",
            "CONTENT_LENGTH": str(len(data)),
            "wsgi.input": io.BytesIO(data),
            "REMOTE_ADDR": "192.0.2.1",
            "HTTP_USER_AGENT": "private text",
            **options,
        }
        response = Mock()
        self.assertEqual(self.collector(env, response), [])
        return int(response.call_args.args[0][:3])

    def test_only_canonical_single_results_are_accepted_and_there_is_no_read_endpoint(self):
        for body in [
            b"",
            self.data + b" ",
            b"x" * 32768,
            b'{"version":"1.2.3","transport":"usb","result":"ok"}',
            self.data.replace(b"true", b"null"),
            self.data.replace(b"true", b"1"),
            self.data.replace(b"true", b'"true"'),
            self.data[:-1] + b',"day":123}',
            self.data[:-1] + b',"elapsed":300000}',
            self.data.replace(b"1.2.3", b"2.2.2"),
            self.data.replace(b"regular", b"private"),
            self.data.replace(b'"regular"', b'"regular":true,"regular"'),
            self.data[:-1] + b',"count":999}',
            self.data[:-1] + b',"ip":"192.0.2.1"}',
            self.data[:-1] + b',"device_name":"personal phone"}',
            self.data.replace(b"true", b"\xff\xff\xff\xff"),
        ]:
            self.assertEqual(self.post(body), 400)
        read = Mock()
        for options in [
            {"PATH_INFO": "/report"},
            {"PATH_INFO": "/v1/connections"},
            {"QUERY_STRING": "serial=private"},
            {"REQUEST_METHOD": "GET"},
            {"HTTP_TRANSFER_ENCODING": "chunked"},
            {"HTTP_CONTENT_ENCODING": "gzip"},
            {"CONTENT_TYPE": "text/plain"},
            {"CONTENT_LENGTH": "9999999999"},
        ]:
            self.assertGreaterEqual(self.post(**options, **{"wsgi.input": read}), 400)
        read.read.assert_not_called()
        self.assertEqual(self.post(data=b"", CONTENT_LENGTH=str(len(self.data))), 400)
        self.assertEqual(stats.totals(self.path), [])

    def test_daily_aggregate_only_and_simultaneous_updates(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(list(pool.map(self.post, [self.data] * 24)), [204] * 24)
        self.assertEqual(self.post(self.data.replace(b"true", b"false")), 204)
        with closing(sqlite3.connect(self.path)) as db:
            tables = db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            self.assertEqual(tables, [("activity_totals",)])
            rows = db.execute("SELECT * FROM activity_totals").fetchall()
            self.assertEqual(rows, [(stats.today().isoformat(), "1.2.3", 25, 24)])
            dump = "\n".join(db.iterdump())
            for unwanted in ("192.0.2.1", "private text", "user_agent", "session", "device"):
                self.assertNotIn(unwanted, dump)

    def test_offline_chart_distinguishes_a_missing_day_from_zero_regular_users(self):
        html = self.path.with_name("chart.html")
        self.assertEqual(self.post(self.data.replace(b"true", b"false")), 204)
        with redirect_stdout(io.StringIO()):
            stats.report(self.path, 7, html=html, language="ko")
        page = html.read_text(encoding="utf-8")
        self.assertIn('lang="ko"', page)
        self.assertIn("오늘 5분 이상 사용", page)
        self.assertIn("<b>0</b><small>0.0%</small>", page)
        self.assertEqual(page.count('<tr class="empty">'), 6)
        self.assertEqual(page.count("<td>-</td><td>-</td>"), 6)
        self.assertNotIn("가상 데이터", page)
        for text in ("http:", "https:", "<script", "192.0.2.1", "private text", str(self.path)):
            self.assertNotIn(text, page)
        with self.assertRaises(FileExistsError):
            stats.report(self.path, 7, html=html)
        with self.assertRaises(ValueError):
            stats.report(self.path, 7, html=self.path)
        self.assertEqual(html.read_text(encoding="utf-8"), page)
        self.assertEqual(stats.totals(self.path), [("2026-12-19", "All", 1, 0)])

    def test_chart_combines_versions_but_never_adds_different_days_together(self):
        html = self.path.with_name("daily.html")
        with patch.object(stats, "today", return_value=date(2026, 12, 18)):
            self.assertEqual(self.post(), 204)
        self.assertEqual(self.post(), 204)
        self.assertEqual(self.post(self.data.replace(b"true", b"false").replace(b"1.2.3", b"1.3.0")), 204)
        with redirect_stdout(io.StringIO()):
            stats.report(self.path, 2, by_version=True, html=html)
        page = html.read_text(encoding="utf-8")
        self.assertIn("<b>2</b>", page)
        self.assertIn("<b>1</b><small>50.0%</small>", page)
        self.assertNotIn("1.3.0", page)

    def test_previous_connection_totals_do_not_become_active_profiles(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DROP TABLE activity_totals")
            db.execute("CREATE TABLE connection_totals AS SELECT 9 AS ok, 3 AS fail")
        self.assertEqual(stats.totals(self.path), [])
        html = self.path.with_name("old.html")
        with redirect_stdout(io.StringIO()):
            stats.report(self.path, 30, html=html)
        self.assertIn("No reports received", html.read_text(encoding="utf-8"))
        stats.Collector(self.path, ["1.2.3"])
        self.assertEqual(stats.totals(self.path), [])
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT * FROM connection_totals").fetchall(), [(9, 3)])

    def test_utc_retention_cutoff_fresh_database_and_read_only_report(self):
        start = date(2026, 12, 1)
        with patch.object(stats, "today", return_value=start):
            self.assertEqual(self.post(), 204)
        with patch.object(stats, "today", return_value=start + timedelta(days=29)):
            self.assertEqual(self.post(self.data.replace(b"true", b"false")), 204)
            self.assertEqual(self.post(self.data.replace(b"1.2.3", b"1.3.0")), 204)
            self.assertEqual(stats.totals(self.path, 1), [("2026-12-30", "All", 2, 1)])
            self.assertEqual(
                stats.totals(self.path), [("2026-12-01", "All", 1, 1), ("2026-12-30", "All", 2, 1)]
            )
            self.assertEqual(
                stats.totals(self.path, by_version=True),
                [("2026-12-01", "1.2.3", 1, 1), ("2026-12-30", "1.2.3", 1, 0), ("2026-12-30", "1.3.0", 1, 1)],
            )
            with redirect_stdout(io.StringIO()) as stream:
                stats.report(self.path, 30)
            self.assertIn("50.0%", stream.getvalue())
            self.assertIn("2026-12-01", stream.getvalue())
            self.assertNotIn("66.7%", stream.getvalue())
        with patch.object(stats, "today", return_value=start + timedelta(days=30)):
            self.collector.prune()
            self.assertEqual(stats.totals(self.path), [("2026-12-30", "All", 2, 1)])
            with closing(sqlite3.connect(self.path)) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM activity_totals").fetchone(), (2,))
        with self.assertRaises(ValueError):
            stats.totals(self.path, 31)
        missing = self.path.with_name("missing.db")
        with self.assertRaises(sqlite3.OperationalError):
            stats.totals(missing)
        self.assertFalse(missing.exists())


def loopback_tls(server, directory):
    """Trust a temporary self-signed test certificate in this client context only."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "iPhone Desk loopback test")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(minutes=5))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), True)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
        .sign(key, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    cert_path, key_path = directory / "local.crt", directory / "local.key"
    cert_path.write_bytes(cert.public_bytes(pem))
    key_path.write_bytes(
        key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert_path, key_path)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    return ssl.create_default_context(cafile=str(cert_path))


class LoopbackTests(unittest.TestCase):
    def test_demo_has_only_synthetic_data_and_labels_it(self):
        html = Path(self.enterContext(TemporaryDirectory())) / "demo.html"
        with patch.object(stats, "today", return_value=date(2026, 12, 19)), redirect_stdout(io.StringIO()):
            stats.demo(html=html)
        page = html.read_text(encoding="utf-8")
        self.assertIn("Synthetic data", page)
        self.assertIn("<b>4</b>", page)
        self.assertIn("<b>2</b><small>50.0%</small>", page)
        self.assertEqual(page.count('<tr class="'), 7)

    def test_source_trial_round_trip_with_no_real_window_phone_or_external_host(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "trial.sqlite"
        public = self.enterContext(patch.object(metrics, "HTTPSConnection"))
        self.enterContext(patch.object(metrics, "COLLECTOR_HOST", "ignored.invalid"))

        def fake_window(*, local_stats_port):
            sharing = metrics.Sharing(local_port=local_stats_port)
            self.assertEqual(sharing.scope, f"http://127.0.0.1:{local_stats_port}/v1/activity")
            self.assertIsNone(sharing.permission)
            sharing.enable(True)
            sharing.submit(sharing.permission, True)
            drain(sharing)
            sharing.enable(False)

        with (
            patch("desk.run_window", side_effect=fake_window),
            patch("support.PORTABLE", False),
            patch("support.VERSION", "0.0.0"),
            patch.object(metrics, "VERSION", "0.0.0"),
            redirect_stdout(io.StringIO()) as stream,
        ):
            stats.trial(path)
        public.assert_not_called()
        self.assertIn("100.0%", stream.getvalue())
        self.assertEqual(stats.totals(path), [(stats.today().isoformat(), "All", 1, 1)])
        for bad in ("127.0.0.1:1234", True, -10, 0, 65536):
            with self.assertRaises(ValueError):
                metrics.Sharing(local_port=bad)

    def test_active_days_to_local_tls_receiver_and_report(self):
        temp = Path(self.enterContext(TemporaryDirectory()))
        path = temp / "test.sqlite"
        collector = stats.Collector(path, ["0.0.0"])
        server = self.enterContext(stats.local_server(collector))
        self.assertEqual(server.server_address[0], "127.0.0.1")
        client = loopback_tls(server, temp)
        self.enterContext(patch.object(metrics, "COLLECTOR_HOST", f"127.0.0.1:{server.server_port}"))
        self.enterContext(patch.object(metrics, "HTTPSConnection", partial(HTTPSConnection, context=client)))
        self.enterContext(patch.object(metrics, "VERSION", "0.0.0"))
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(server.shutdown)
        sharing = metrics.Sharing()
        self.addCleanup(drain, sharing)
        sharing.submit(sharing.permission, True)
        drain(sharing)
        self.assertEqual(stats.totals(path), [])
        sharing.enable(True)
        today = date(2026, 12, 19)
        usage = metrics.ActiveDays(today.toordinal())
        for offset in range(3):
            day = today + timedelta(days=offset)
            with patch.object(stats, "today", return_value=day):
                for i in range(700):
                    regular = usage.sample(day.toordinal(), i * 1000, (1, 1))
                    if regular is not None:
                        sharing.submit(sharing.permission, regular)
                drain(sharing)
        sharing.enable(False)
        sharing.submit(sharing.permission, False)
        drain(sharing)
        with patch.object(stats, "today", return_value=day):
            self.assertEqual(
                stats.totals(path),
                [
                    ("2026-12-19", "All", 1, 0),
                    ("2026-12-20", "All", 1, 0),
                    ("2026-12-21", "All", 1, 1),
                ],
            )
        self.assertEqual(set(json.loads(metrics.payload(True))), {"version", "regular"})
