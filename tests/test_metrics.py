"""The only real sockets here use loopback, an ephemeral port and disposable TLS material."""

import asyncio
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

from iphonedesk import connection, metrics
from iphonedesk.engine import Engine
from tools import connection_stats as stats


def drain(sharing):
    with sharing._lock:
        thread = sharing._worker
    if thread:
        thread.join(5)
        if thread.is_alive():
            raise AssertionError("Metrics worker did not exit")


class SharingTests(unittest.TestCase):
    def setUp(self):
        self.connection = self.enterContext(patch.object(metrics, "HTTPSConnection"))
        self.enterContext(patch.object(metrics, "COLLECTOR_HOST", "collector.invalid"))
        self.enterContext(patch.object(metrics, "VERSION", "1.2.3"))
        self.sharing = metrics.Sharing()
        self.addCleanup(drain, self.sharing)

    def test_no_opt_in_no_network_and_no_backfill(self):
        sharing = self.sharing
        sharing.submit(None, "wifi", "ok")
        sharing.enable("true")
        self.assertIsNone(sharing.permission)
        sharing.enable(True)
        sharing.submit(None, "usb", "fail")
        sharing.submit(object(), "usb", "fail")
        self.connection.assert_not_called()

    def test_only_three_fields_no_followup_or_redirect(self):
        self.sharing.enable(True)
        result = self.connection.return_value.getresponse.return_value
        result.status = 307
        result.getheader.return_value = "https://elsewhere.invalid/"
        self.sharing.submit(self.sharing.permission, "wifi", "fail")
        drain(self.sharing)
        self.connection.assert_called_once_with("collector.invalid", timeout=4)
        self.connection.return_value.request.assert_called_once_with(
            "POST",
            "/v1/connections",
            b'{"version":"1.2.3","transport":"wifi","result":"fail"}',
            {"Content-Type": "application/json"},
        )
        self.connection.return_value.close.assert_called_once()
        result.getheader.assert_not_called()

    def test_invalid_versions_free_text_and_non_connection_results_never_leave(self):
        self.sharing.enable(True)
        for route, outcome in [
            ("wifi", "cancel"),
            ("register", "ok"),
            ("usb", "device_name"),
            ("192.168.0.1", "ok"),
            ("usb", {"key": "value"}),
            (b"wifi", "fail"),
        ]:
            self.sharing.submit(self.sharing.permission, route, outcome)
        with patch.object(metrics, "VERSION", "1.0.0+private-device"):
            self.sharing.submit(self.sharing.permission, "wifi", "ok")
        self.connection.assert_not_called()

    def test_revocation_drops_pending_and_reconsent_cannot_restore_old_results(self):
        started = threading.Event()
        resume = threading.Event()

        def slow_connect():
            started.set()
            resume.wait(5)

        self.connection.return_value.connect.side_effect = slow_connect
        self.sharing.enable(True)
        old = self.sharing.permission
        try:
            self.sharing.submit(old, "usb", "fail")
            self.assertTrue(started.wait(2))
            for _ in range(50):
                self.sharing.submit(old, "wifi", "ok")
            self.assertEqual(len(self.sharing._pending), metrics.QUEUE_LIMIT)
            self.sharing.enable(False)
            self.assertFalse(self.sharing._pending)
            self.sharing.enable(True)
            self.assertIsNot(self.sharing.permission, old)
            self.sharing.submit(old, "wifi", "fail")
        finally:
            resume.set()
            drain(self.sharing)
        self.connection.return_value.request.assert_not_called()
        self.sharing.submit(self.sharing.permission, "usb", "ok")
        drain(self.sharing)
        self.connection.return_value.request.assert_called_once()

    def test_collector_failure_or_thread_start_failure_does_not_interrupt_the_app(self):
        self.sharing.enable(True)
        with patch.object(threading.Thread, "start", side_effect=RuntimeError):
            self.sharing.submit(self.sharing.permission, "usb", "ok")
        self.assertFalse(self.sharing._pending)
        self.connection.return_value.connect.side_effect = TimeoutError("private")
        self.sharing.submit(self.sharing.permission, "usb", "fail")
        drain(self.sharing)
        self.connection.assert_called_once()
        self.connection.return_value.request.assert_not_called()
        self.assertIsNone(self.sharing._worker)


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(stats, "today", return_value=date(2026, 12, 19)))
        self.path = Path(self.enterContext(TemporaryDirectory())) / "집계.sqlite"
        self.collector = stats.Collector(self.path, ["1.2.3", "1.3.0"])
        self.data = b'{"version":"1.2.3","transport":"usb","result":"ok"}'

    def post(self, data=None, **options):
        data = self.data if data is None else data
        env = {
            "PATH_INFO": "/v1/connections",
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
            self.data.replace(b"usb", b"UTC"),
            self.data.replace(b"1.2.3", b"2.2.2"),
            self.data.replace(b"ok", b"cancel"),
            self.data.replace(b'"result"', b'"result":"fail","result"'),
            self.data[:-1] + b',"count":999}',
            self.data[:-1] + b',"ip":"192.0.2.1"}',
            self.data[:-1] + b',"device_name":"personal phone"}',
            self.data.replace(b"usb", b"\xff\xff\xff"),
        ]:
            self.assertEqual(self.post(body), 400)
        read = Mock()
        for options in [
            {"PATH_INFO": "/report"},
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
        self.assertEqual(self.post(self.data.replace(b"ok", b"fail")), 204)
        with closing(sqlite3.connect(self.path)) as db:
            tables = db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            self.assertEqual(tables, [("connection_totals",)])
            rows = db.execute("SELECT * FROM connection_totals").fetchall()
            self.assertEqual(rows, [(stats.today().isoformat(), "1.2.3", "usb", 24, 1)])
            dump = "\n".join(db.iterdump())
            for unwanted in ("192.0.2.1", "private text", "user_agent", "session", "device"):
                self.assertNotIn(unwanted, dump)

    def test_utc_retention_cutoff_fresh_database_and_read_only_report(self):
        start = date(2026, 12, 1)
        with patch.object(stats, "today", return_value=start):
            self.assertEqual(self.post(), 204)
        with patch.object(stats, "today", return_value=start + timedelta(days=29)):
            self.assertEqual(self.post(self.data.replace(b"ok", b"fail")), 204)
            self.assertEqual(stats.totals(self.path, 1), [("", "1.2.3", "usb", 0, 1)])
            self.assertEqual(stats.totals(self.path), [("", "1.2.3", "usb", 1, 1)])
            self.assertEqual(
                stats.totals(self.path, daily=True),
                [("2026-12-01", "1.2.3", "usb", 1, 0), ("2026-12-30", "1.2.3", "usb", 0, 1)],
            )
            with redirect_stdout(io.StringIO()) as stream:
                stats.report(self.path, 30, daily=True)
            self.assertIn("50.0%", stream.getvalue())
            self.assertIn("2026-12-01", stream.getvalue())
        with patch.object(stats, "today", return_value=start + timedelta(days=30)):
            self.collector.prune()
            self.assertEqual(stats.totals(self.path), [("", "1.2.3", "usb", 0, 1)])
            with closing(sqlite3.connect(self.path)) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM connection_totals").fetchone(), (1,))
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
    def test_source_trial_round_trip_with_no_real_window_phone_or_external_host(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "trial.sqlite"
        public = self.enterContext(patch.object(metrics, "HTTPSConnection"))
        self.enterContext(patch.object(metrics, "COLLECTOR_HOST", "ignored.invalid"))

        def fake_window(*, local_stats_port):
            engine = Engine(local_stats_port=local_stats_port)
            sharing = engine.sharing
            self.assertEqual(sharing.scope, f"http://127.0.0.1:{local_stats_port}/v1/connections")
            self.assertIsNone(sharing.permission)
            sharing.enable(True)
            engine.change(True, "usb", "private device")
            engine._publish_frame(engine.generation, "27", Mock(), object(), 0, 0)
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
        self.assertEqual(stats.totals(path), [("", "0.0.0", "usb", 1, 0)])
        for bad in ("127.0.0.1:1234", True, -10, 0, 65536):
            with self.assertRaises(ValueError):
                metrics.Sharing(local_port=bad)

    def test_opt_in_engine_to_local_tls_receiver_and_report(self):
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
        engine = Engine()
        self.addCleanup(drain, engine.sharing)

        def live():
            engine.change(True, "wifi", "private phone")
            for _ in range(3):
                engine._publish_frame(engine.generation, "27", Mock(), object(), 0, 0)
            engine.change(False)

        live()
        drain(engine.sharing)
        self.assertEqual(stats.totals(path), [])
        engine.sharing.enable(True)
        live()
        engine.change(True, "usb", "private phone")
        engine.wakeup = asyncio.Event()
        with patch.object(connection.ConnectionAttempt, "run", side_effect=TimeoutError("private phone")):
            asyncio.run(engine._run_session(engine.generation))
        engine.change(True, "usb", "private phone")
        engine.change(False)
        drain(engine.sharing)
        engine.sharing.enable(False)
        live()
        drain(engine.sharing)
        self.assertEqual(stats.totals(path), [("", "0.0.0", "usb", 0, 1), ("", "0.0.0", "wifi", 1, 0)])
        self.assertNotIn("private phone", engine.connection_report())
        self.assertEqual(set(json.loads(metrics.payload("usb", "ok"))), {"version", "transport", "result"})
