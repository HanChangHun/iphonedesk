"""Local daily activity counter and offline report. Only the write path speaks HTTP."""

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
from string import Template
from tempfile import TemporaryDirectory
from threading import Thread
from wsgiref.simple_server import WSGIRequestHandler, make_server

KEEP_DAYS = 30
PATH = "/v1/activity"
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
        for regular in (False, True):
            data = {"version": version, "regular": regular}
            bodies[json.dumps(data, separators=(",", ":")).encode("ascii")] = (version, regular)
    if not bodies:
        raise ValueError("At least one allowed version is required")
    return bodies


class Collector:
    """Count one active profile per accepted POST. No request log, raw event table or read endpoint."""

    def __init__(self, path, versions):
        self.path = path
        self.bodies = accepted_bodies(versions)
        self.sizes = {str(len(body)) for body in self.bodies}
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS activity_totals (
                    day TEXT NOT NULL, version TEXT NOT NULL,
                    active INTEGER NOT NULL, regular INTEGER NOT NULL,
                    PRIMARY KEY(day, version)
                ) WITHOUT ROWID"""
            )
        self.prune()

    def prune(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM activity_totals WHERE day < ?", (cutoff(today()),))

    def count(self, version, regular):
        day = today()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM activity_totals WHERE day < ?", (cutoff(day),))
            db.execute(
                """INSERT INTO activity_totals VALUES(?, ?, 1, ?)
                   ON CONFLICT(day, version) DO UPDATE SET
                   active = active + 1, regular = regular + excluded.regular""",
                (day.isoformat(), version, regular),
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


def totals(path, days=KEEP_DAYS, *, by_version=False, end=None):
    if not 1 <= days <= KEEP_DAYS:
        raise ValueError(f"Use 1 to {KEEP_DAYS} days")
    end = end or today()
    start = end - timedelta(days=days - 1)
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        # A previous connection-only trial cannot establish daily activity.
        tables = {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "connection_totals" in tables and "activity_totals" not in tables:
            return []
        return db.execute(
            """SELECT day, CASE WHEN ? THEN version ELSE 'All' END AS release,
                      SUM(active), SUM(regular)
               FROM activity_totals WHERE day BETWEEN ? AND ?
               GROUP BY day, release ORDER BY day, release""",
            (by_version, start.isoformat(), end.isoformat()),
        ).fetchall()


def export_html(output, rows, days, end, *, language, synthetic):
    """Use only calendar dates and numeric totals. Never embed paths, SQL text or request data."""
    if output.suffix.lower() != ".html":
        raise ValueError("Choose a new .html file for the report")

    def label(en, ko):
        return ko if language == "ko" else en

    counts = {}
    for day, _, active, regular in rows:
        a, r = counts.get(day, (0, 0))
        counts[day] = a + active, r + regular
    peak = max((a for a, _ in counts.values()), default=1)
    lines = []
    for offset in reversed(range(days)):
        day = (end - timedelta(days=offset)).isoformat()
        active, regular = counts.get(day, (0, 0))
        style = "today" if offset == 0 else ""
        bars = ""
        if active:
            bars = (
                f'<i class="active" style="width:{100 * active / peak:.3f}%">'
                f'<i class="regular" style="width:{100 * regular / active:.3f}%"></i></i>'
            )
        else:
            style += " empty"
        lines.append(
            f'<tr class="{style.strip()}"><td><time datetime="{day}">{day[5:]}</time></td>'
            f'<td aria-hidden="true">{bars}</td><td>{active or "-"}</td><td>{regular if active else "-"}</td></tr>'
        )
    if not counts:
        message = label("No reports received for this period.", "이 기간에 받은 사용 통계가 없습니다.")
        lines = [f'<tr><td class="missing" colspan="4">{message}</td></tr>']
    active, regular = counts.get(end.isoformat(), (0, 0))
    title = label("Local usage report", "이 PC의 사용 통계")
    if synthetic:
        title = label("Demo only · Synthetic data", "시험 예시 · 가상 데이터")
    template = Template(Path(__file__).with_name("activity_report.html").read_text(encoding="utf-8"))
    document = template.substitute(
        language=language,
        title=title,
        date=end.isoformat(),
        active_label=label("5+ minutes today", "오늘 5분 이상 사용"),
        regular_label=label("Of those, 3+ days in 7", "그중 최근 7일에 3일 이상"),
        active=active or "-",
        regular=regular if active else "-",
        share=f"{regular / active:.1%}" if active else "",
        chart_label=label("Daily active and regular profiles", "날짜별 사용 설치 수와 반복 사용 설치 수"),
        date_label=label("Date", "날짜"),
        active_short=label("5+ min", "5분 이상"),
        regular_short=label("3+ days", "3일 이상"),
        rows="\n".join(lines),
        note=label(
            "Each bar counts profiles with 5+ minutes of visible video. The solid portion shows those "
            "active on at least 3 of the 7 days ending that day. A dash means no reports. One person "
            "can use several profiles.",
            "막대는 하루에 화면을 5분 이상 표시한 설치 수입니다. 진한 부분은 해당 날짜를 포함해 7일 중 3일 이상 "
            "이 기준을 채운 수입니다. 집계가 없는 날은 ‘-’로 표시합니다. 여러 PC를 쓰면 중복될 수 있습니다.",
        ),
    )
    with output.open("x", encoding="utf-8", newline="\n") as file:
        file.write(document)


def report(path, days, *, by_version=False, html=None, language="en", synthetic=False):
    end = today()
    rows = totals(path, days, by_version=by_version, end=end)
    if html:
        export_html(html, rows, days, end, language=language, synthetic=synthetic)
    print("Daily reports from consenting profiles (UTC). One person can use several profiles.")
    print("Active = 5+ minutes of visible video. Regular = active on 3+ of 7 days ending on the row date.")
    if not rows:
        print("No reports received for this period.")
        return
    if rows[-1][0] != end.isoformat():
        print("No reports received today.")
    print(f"{'Day':<12}{'Version':<16} {'Active':>9} {'Regular':>9} {'Share':>9}")
    for day, version, active, regular in rows:
        print(f"{day:<12}{version:<16} {active:9} {regular:9} {regular / active:9.1%}")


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


def demo(*, html=None, language="en"):
    """Exercise the loopback receiver with a throwaway database and synthetic data only."""
    with TemporaryDirectory(prefix="iphonedesk-counts-") as temp:
        path = Path(temp) / "demo.sqlite"
        collector = Collector(path, ["0.0.0"])
        # Six example days precede the four loopback reports for today.
        with closing(sqlite3.connect(path)) as db, db:
            for age, (active, regular) in enumerate([(2, 2), (3, 3), (2, 1), (3, 1), (4, 0), (2, 0)], 1):
                day = today() - timedelta(days=age)
                db.execute(
                    "INSERT INTO activity_totals VALUES (?, '0.0.0', ?, ?)",
                    (day.isoformat(), active, regular),
                )
        with temporary_receiver(collector) as port:
            for regular in (False, True, True, False):
                data = {"version": "0.0.0", "regular": regular}
                body = json.dumps(data, separators=(",", ":")).encode("ascii")
                with closing(HTTPConnection(HOST, port, timeout=4)) as conn:
                    conn.request("POST", PATH, body, {"Content-Type": "application/json"})
                    if conn.getresponse().status != HTTPStatus.NO_CONTENT:
                        raise RuntimeError("Local receiver rejected the demo")
        print("Synthetic loopback demo. The temporary database will be removed.")
        report(path, 7, html=html, language=language, synthetic=True)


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
        print(
            "Local trial. Enable Share usage statistics in Connection settings. View for 5 minutes, then close the app to see daily totals.",
            flush=True,
        )
        desk.run_window(local_stats_port=port)
    report(path, KEEP_DAYS)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    example = commands.add_parser("demo", help="Try a synthetic week and four loopback requests")
    local = commands.add_parser("trial", help="Run the source app with an optional local counter")
    local.add_argument("database", type=Path)
    listener = commands.add_parser("serve", help="Start a loopback-only receiver")
    listener.add_argument("database", type=Path)
    listener.add_argument("--allow-version", action="append", type=parse_version, required=True)
    listener.add_argument("--port", type=int, default=8774)
    summary = commands.add_parser("report", help="Read aggregate counters locally")
    summary.add_argument("database", type=Path)
    summary.add_argument("--days", type=int, default=KEEP_DAYS)
    summary.add_argument("--daily", action="store_true", help=argparse.SUPPRESS)  # Always daily now.
    summary.add_argument("--by-version", action="store_true", help="Split the console table by version")
    for command in (example, summary):
        command.add_argument("--html", type=Path, help="Write a new offline .html chart of the daily totals")
        command.add_argument("--lang", choices=("en", "ko"), default="en", help="Chart language")
    args = cli.parse_args()
    try:
        if args.command == "demo":
            demo(html=args.html, language=args.lang)
        elif args.command == "trial":
            trial(args.database)
        elif args.command == "serve":
            serve(Collector(args.database, args.allow_version), args.port)
        else:
            report(args.database, args.days, by_version=args.by_version, html=args.html, language=args.lang)
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, sqlite3.Error) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
