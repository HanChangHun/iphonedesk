"""Local connection counter and offline report. Only the write path speaks HTTP."""

import argparse
import json
import re
import sqlite3
import sys
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from wsgiref.simple_server import WSGIRequestHandler, make_server

KEEP_DAYS = 30
PATH = "/v1/connections"
HOST = "127.0.0.1"


def today():
    return datetime.now(UTC).date()


def cutoff(day):
    return (day - timedelta(days=KEEP_DAYS - 1)).isoformat()


def parse_version(value):
    if not re.fullmatch(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}", value):
        raise argparse.ArgumentTypeError("Expected a numeric release version such as 1.2.3")
    return value


def accepted_bodies(versions):
    # Match complete, canonical payloads instead of accepting arbitrary JSON fields,
    # duplicate keys, counters, client timestamps or identifying version strings.
    bodies = {}
    for version in versions:
        parse_version(version)
        for transport in ("usb", "wifi"):
            for result in ("ok", "fail"):
                data = {"version": version, "transport": transport, "result": result}
                bodies[json.dumps(data, separators=(",", ":")).encode("ascii")] = (version, transport, result)
    if not bodies:
        raise ValueError("At least one allowed version is required")
    return bodies


class Collector:
    """Count one result per accepted POST. No request log, raw event table or read endpoint."""

    def __init__(self, path, versions):
        self.path = path
        self.bodies = accepted_bodies(versions)
        self.sizes = {str(len(body)) for body in self.bodies}
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS connection_totals (
                    day TEXT NOT NULL, version TEXT NOT NULL, transport TEXT NOT NULL,
                    ok INTEGER NOT NULL, fail INTEGER NOT NULL,
                    PRIMARY KEY(day, version, transport)
                ) WITHOUT ROWID"""
            )
        self.prune()

    def prune(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM connection_totals WHERE day < ?", (cutoff(today()),))

    def count(self, version, transport, result):
        day = today()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM connection_totals WHERE day < ?", (cutoff(day),))
            db.execute(
                """INSERT INTO connection_totals VALUES(?, ?, ?, ?, ?)
                   ON CONFLICT(day, version, transport) DO UPDATE SET
                   ok = ok + excluded.ok, fail = fail + excluded.fail""",
                (day.isoformat(), version, transport, result == "ok", result == "fail"),
            )

    def accept(self, environ):
        if environ.get("PATH_INFO") != PATH or environ.get("QUERY_STRING"):
            return HTTPStatus.NOT_FOUND
        if environ.get("REQUEST_METHOD") != "POST":
            return HTTPStatus.METHOD_NOT_ALLOWED
        if environ.get("CONTENT_TYPE") != "application/json" or environ.get("HTTP_CONTENT_ENCODING"):
            return HTTPStatus.UNSUPPORTED_MEDIA_TYPE
        size = environ.get("CONTENT_LENGTH")
        if size not in self.sizes or environ.get("HTTP_TRANSFER_ENCODING"):
            return HTTPStatus.BAD_REQUEST
        body = environ["wsgi.input"].read(int(size))
        if len(body) != int(size) or body not in self.bodies:
            return HTTPStatus.BAD_REQUEST
        self.count(*self.bodies[body])
        return HTTPStatus.NO_CONTENT

    def __call__(self, environ, start_response):
        try:
            status = self.accept(environ)
        except (OSError, sqlite3.Error):
            status = HTTPStatus.SERVICE_UNAVAILABLE
        start_response(f"{status.value} {status.phrase}", [("Cache-Control", "no-store")])
        return []


class LocalHandler(WSGIRequestHandler):
    timeout = 4

    def log_message(self, *args):
        # Even a rejected request can contain a private URL.
        pass


def local_server(collector, port=0):
    return make_server(HOST, port, collector, handler_class=LocalHandler)


@contextmanager
def temporary_receiver(collector):
    with local_server(collector) as server:
        worker = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        worker.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            worker.join()


def totals(path, days=KEEP_DAYS, *, daily=False):
    if not 1 <= days <= KEEP_DAYS:
        raise ValueError(f"Use 1 to {KEEP_DAYS} days")
    end = today()
    start = end - timedelta(days=days - 1)
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        return db.execute(
            """SELECT CASE WHEN ? THEN day ELSE '' END AS period, version, transport, SUM(ok), SUM(fail)
               FROM connection_totals WHERE day BETWEEN ? AND ?
               GROUP BY period, version, transport ORDER BY period, version, transport""",
            (daily, start.isoformat(), end.isoformat()),
        ).fetchall()


def report(path, days, *, daily=False):
    rows = totals(path, days, daily=daily)
    period = "today" if days == 1 else f"the last {days} days including today"
    print(f"Reported connection attempts for {period} (UTC). One person can make multiple attempts.")
    if not rows:
        print("No reports received.")
        return
    prefix = "Day         " if daily else ""
    print(f"{prefix}{'Version':<16} {'Route':<7} {'OK':>8} {'Failed':>8} {'Attempts':>10} {'Success':>9}")
    rows.append(("", "All", "", sum(r[3] for r in rows), sum(r[4] for r in rows)))
    for day, version, transport, ok, fail in rows:
        prefix = f"{day:<12}" if daily else ""
        total = ok + fail
        print(f"{prefix}{version:<16} {transport:<7} {ok:8} {fail:8} {total:10} {ok / total:9.1%}")


def serve(collector, port):
    with local_server(collector, port) as server:
        print(
            f"Local receiver at http://{HOST}:{server.server_port}{PATH}. Press Ctrl+C to stop.", flush=True
        )
        server.timeout = 1
        previous = today()
        while True:
            server.handle_request()
            if today() != previous:
                collector.prune()
                previous = today()


def demo():
    """Exercise the loopback receiver with a throwaway database and synthetic data only."""
    with TemporaryDirectory(prefix="iphonedesk-counts-") as temp:
        path = Path(temp) / "demo.sqlite"
        collector = Collector(path, ["0.0.0"])
        with temporary_receiver(collector) as port:
            for transport, result in (("wifi", "ok"), ("usb", "fail"), ("wifi", "ok"), ("wifi", "fail")):
                data = {"version": "0.0.0", "transport": transport, "result": result}
                body = json.dumps(data, separators=(",", ":")).encode("ascii")
                with closing(HTTPConnection(HOST, port, timeout=4)) as conn:
                    conn.request("POST", PATH, body, {"Content-Type": "application/json"})
                    if conn.getresponse().status != HTTPStatus.NO_CONTENT:
                        raise RuntimeError("Local receiver rejected the demo")
        print("Synthetic loopback demo. The temporary database will be removed.")
        report(path, 1)


def trial(path):
    """Launch the normal source app with a temporary loopback-only destination."""
    app = str(Path(__file__).resolve().parents[1] / "app")
    if not sys.flags.isolated and app not in sys.path:
        sys.path.insert(0, app)
    import desk
    from support import PORTABLE, VERSION

    if PORTABLE:
        raise ValueError("Run the trial from a source checkout")
    with temporary_receiver(Collector(path, [VERSION])) as port:
        print("Local trial. Opt in under Connection settings. Close the app to see the totals.", flush=True)
        desk.run_window(local_stats_port=port)
    report(path, KEEP_DAYS)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="Run four synthetic loopback requests, then remove the database")
    local = commands.add_parser("trial", help="Run the source app with an optional local counter")
    local.add_argument("database", type=Path)
    listener = commands.add_parser("serve", help="Start a loopback-only receiver")
    listener.add_argument("database", type=Path)
    listener.add_argument("--allow-version", action="append", type=parse_version, required=True)
    listener.add_argument("--port", type=int, default=8774)
    summary = commands.add_parser("report", help="Read aggregate counters locally")
    summary.add_argument("database", type=Path)
    summary.add_argument("--days", type=int, default=KEEP_DAYS)
    summary.add_argument("--daily", action="store_true", help="Break down results by UTC day")
    args = cli.parse_args()
    try:
        if args.command == "demo":
            demo()
        elif args.command == "trial":
            trial(args.database)
        elif args.command == "serve":
            serve(Collector(args.database, args.allow_version), args.port)
        else:
            report(args.database, args.days, daily=args.daily)
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, sqlite3.Error) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
