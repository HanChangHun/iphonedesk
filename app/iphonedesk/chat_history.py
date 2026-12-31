"""Local iPhoneDesk conversations. Only the UI supplies transcript text."""

import sqlite3
import time
import unicodedata
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from iphonedesk.chat_options import Options
from iphonedesk.memory import Memory

_DEFAULT_OPTIONS = Options()


@dataclass(frozen=True)
class Session:
    id: str
    title: str
    pinned: bool
    archived: bool
    updated: int
    options: Options = _DEFAULT_OPTIONS
    named: bool = False  # The user or the AI chose this name.
    context_start: int = 0  # Never disclose messages before the last provider handover's agreed window.


_SCHEMA = """
PRAGMA foreign_keys = ON;
PRAGMA trusted_schema = OFF;
PRAGMA journal_mode = DELETE;
PRAGMA secure_delete = ON;
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY NOT NULL,
    title TEXT NOT NULL,
    pinned INTEGER NOT NULL DEFAULT 0,
    archived INTEGER NOT NULL DEFAULT 0,
    selected INTEGER NOT NULL DEFAULT 0,
    updated_ns INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    seq INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    role TEXT NOT NULL,
    body TEXT NOT NULL,
    created INTEGER NOT NULL DEFAULT 0,
    files TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS conversation ON messages(session_id, seq);
"""
_SETTINGS = {
    "provider": "TEXT NOT NULL DEFAULT 'codex'",
    "model": "TEXT NOT NULL DEFAULT ''",
    "effort": "TEXT NOT NULL DEFAULT ''",
    "fast": "INTEGER NOT NULL DEFAULT 0",
    "named": "INTEGER NOT NULL DEFAULT 0",
    "context_start": "INTEGER NOT NULL DEFAULT 0",
}
_SESSIONS = (
    "SELECT id, title, pinned, archived, updated_ns, provider, model, effort, fast, named, context_start "
    "FROM sessions"
)


def _session(row) -> Session:
    key, title, pinned, archived, updated_ns, provider, model, effort, fast, named, context_start = row
    options = Options(provider, model, effort, fast == 1)
    return Session(
        key,
        title,
        bool(pinned),
        bool(archived),
        updated_ns // 1_000_000_000,
        options,
        bool(named),
        context_start,
    )


def _preference(row) -> Options | None:
    if row is None:
        return None
    provider, model, effort, fast = row
    if type(fast) is not int or fast not in (0, 1):
        return None
    try:
        return Options(provider, model, effort, bool(fast))
    except ValueError:
        return None


def _text(value: str) -> str:
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError("Expected nonempty text")
    return value


def _folded(text):
    """Files from a Mac or an iPhone name Korean letters in parts."""
    return unicodedata.normalize("NFC", text).casefold()


class History:
    """One UI-thread connection. Each edit commits before returning."""

    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / "history.sqlite3"
        existing = path.is_file()
        self._db = sqlite3.connect(path, timeout=1)
        try:
            self._db.create_function("casefold", 1, _folded)
            self._db.executescript(_SCHEMA)
            with self._db:
                # Include schema changes and the one-time import in the same transaction.
                self._db.execute("BEGIN IMMEDIATE")
                columns = {row[1] for row in self._db.execute("PRAGMA table_info(sessions)")}
                for name, definition in _SETTINGS.items():
                    if name not in columns:
                        self._db.execute(f"ALTER TABLE sessions ADD COLUMN {name} {definition}")
                columns = {row[1] for row in self._db.execute("PRAGMA table_info(messages)")}
                if "created" not in columns:  # Zero marks a message from before times were kept.
                    self._db.execute("ALTER TABLE messages ADD COLUMN created INTEGER NOT NULL DEFAULT 0")
                if "files" not in columns:  # Names of attachments, one per line. Never their contents.
                    self._db.execute("ALTER TABLE messages ADD COLUMN files TEXT NOT NULL DEFAULT ''")
                if not self._db.execute("PRAGMA table_info(preferences)").fetchone():
                    self._import_preferences()
            # secure_delete applies to future edits. Compact pre-existing databases once,
            # outside the migration transaction, to clear previously deleted content.
            if self._db.execute("PRAGMA user_version").fetchone()[0] == 0:
                # A busy or full disk should not block access to saved conversations.
                # Leaving the version unset schedules another attempt on the next open.
                with suppress(sqlite3.OperationalError):
                    if existing:
                        self._db.execute("VACUUM")
                    self._db.execute("PRAGMA user_version = 1")
            self.memory = Memory(self._db)
        except sqlite3.Error:
            self.close()
            raise

    def close(self) -> None:
        self._db.close()

    def _import_preferences(self) -> None:
        self._db.execute("""
            CREATE TABLE preferences (
                seq INTEGER PRIMARY KEY,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                effort TEXT NOT NULL,
                fast INTEGER NOT NULL CHECK (fast IN (0, 1)),
                UNIQUE (provider, model)
            )
        """)
        # Newest valid choice wins for each model. The selected chat takes precedence.
        rows = self._db.execute("""
            SELECT provider, model, effort, fast FROM sessions WHERE NOT archived
            ORDER BY selected DESC, updated_ns DESC, rowid DESC
        """)
        choices = {}
        for row in rows:
            if options := _preference(row):
                choices.setdefault((options.provider, options.model), options)
        for options in reversed(choices.values()):
            self._remember(options)

    def _remember(self, options: Options) -> None:
        # Replacing the row gives even a repeated choice a fresh sequence number.
        self._db.execute(
            "INSERT OR REPLACE INTO preferences (provider, model, effort, fast) VALUES (?, ?, ?, ?)",
            (options.provider, options.model, options.effort, options.fast),
        )

    def preferred(self, provider: str | None = None, model: str | None = None) -> Options | None:
        if provider is None and model is not None:
            return None
        row = self._db.execute(
            """
            SELECT provider, model, effort, fast FROM preferences
            WHERE (:provider IS NULL OR provider = :provider) AND (:model IS NULL OR model = :model)
            ORDER BY seq DESC LIMIT 1
            """,
            {"provider": provider, "model": model},
        ).fetchone()
        return _preference(row)

    def create(self, title: str, options: Options = _DEFAULT_OPTIONS) -> str:
        key = uuid4().hex
        with self._db:
            self._db.execute(
                "INSERT INTO sessions (id, title, updated_ns, provider, model, effort, fast) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    key,
                    _text(title).strip(),
                    time.time_ns(),
                    options.provider,
                    options.model,
                    options.effort,
                    options.fast,
                ),
            )
        return key

    def configure(self, key: str | None, options: Options, *, forget_model: str | None = None) -> None:
        with self._db:
            if key is not None:
                self._update(
                    "UPDATE sessions SET model = ?, effort = ?, fast = ? WHERE provider = ? AND id = ?",
                    key,
                    options.model,
                    options.effort,
                    options.fast,
                    options.provider,
                )
            if forget_model is not None:
                self._db.execute(
                    "DELETE FROM preferences WHERE provider = ? AND model = ?",
                    (options.provider, forget_model),
                )
            self._remember(options)

    def move(self, key: str, options: Options, *, context_start: int) -> None:
        """Keep the full transcript for display, but share only the agreed tail with the new provider."""
        with self._db:
            self._update(
                "UPDATE sessions SET provider = ?, model = ?, effort = ?, fast = ?, "
                "context_start = max(context_start, ?) WHERE id = ?",
                key,
                options.provider,
                options.model,
                options.effort,
                options.fast,
                context_start,
            )
            self._remember(options)

    def get(self, key: str) -> Session:
        row = self._db.execute(_SESSIONS + " WHERE id = ?", (key,)).fetchone()
        if row is None:
            raise KeyError(key)
        return _session(row)

    def list_sessions(self, search: str = "", archived: bool = False) -> list[Session]:
        # Literal Unicode search. Skip reading the transcripts for the usual empty query.
        rows = self._db.execute(
            _SESSIONS
            + """
            WHERE archived = :archived AND (
                :term = '' OR instr(casefold(title), :term) OR EXISTS (
                    SELECT 1 FROM messages WHERE session_id = sessions.id
                    AND (instr(casefold(body), :term) OR instr(casefold(files), :term))
                )
            )
            ORDER BY pinned DESC, updated_ns DESC, rowid DESC
            """,
            {"archived": archived, "term": _folded(search.strip())},
        )
        return [_session(row) for row in rows]

    def _update(self, sql: str, key: str, *values) -> None:
        if not self._db.execute(sql, (*values, key)).rowcount:
            raise KeyError(key)

    def rename(self, key: str, title: str) -> None:
        with self._db:
            self._update("UPDATE sessions SET title = ?, named = 1 WHERE id = ?", key, _text(title).strip())

    def pin(self, key: str, pinned: bool) -> None:
        with self._db:
            self._update("UPDATE sessions SET pinned = ? WHERE id = ?", key, pinned)

    def archive(self, key: str, archived: bool) -> None:
        with self._db:
            self._update(
                "UPDATE sessions SET archived = ?, selected = selected AND NOT ? WHERE id = ?",
                key,
                archived,
                archived,
            )

    def delete(self, key: str) -> None:
        # Existing databases do not cascade deletes. Remove both tables' rows atomically.
        with self._db:
            self._db.execute("DELETE FROM messages WHERE session_id = ?", (key,))
            self._update("DELETE FROM sessions WHERE id = ?", key)

    def append(self, key: str, role: str, text: str, files: tuple[str, ...] = ()) -> None:
        if role not in ("user", "assistant", "system"):
            raise ValueError("Invalid transcript role")
        with self._db:
            self._update("UPDATE sessions SET updated_ns = ? WHERE id = ?", key, time.time_ns())
            self._db.execute(
                "INSERT INTO messages (session_id, role, body, created, files) VALUES (?, ?, ?, ?, ?)",
                (key, role, _text(text), int(time.time()), "\n".join(files)),
            )

    def messages(self, key: str) -> list[tuple[str, str]]:
        self.get(key)
        return self._db.execute(
            "SELECT role, body FROM messages WHERE session_id = ? ORDER BY seq", (key,)
        ).fetchall()

    def times(self, key: str) -> list[int]:
        """When each message was saved, in the same order as messages()."""
        rows = self._db.execute("SELECT created FROM messages WHERE session_id = ? ORDER BY seq", (key,))
        return [row[0] for row in rows]

    def files(self, key: str) -> list[tuple[str, ...]]:
        """The names of what each message carried, in the same order as messages()."""
        rows = self._db.execute("SELECT files FROM messages WHERE session_id = ? ORDER BY seq", (key,))
        return [tuple(filter(None, row[0].split("\n"))) for row in rows]

    def select(self, key: str | None, *, defaults: Options | None = None) -> None:
        if key is not None and self.get(key).archived:
            raise ValueError("Archived conversation")
        with self._db:
            self._db.execute("UPDATE sessions SET selected = 0 WHERE selected")
            if key is not None:
                self._update("UPDATE sessions SET selected = 1 WHERE id = ?", key)
            elif defaults is not None:
                self._remember(defaults)

    def last(self) -> str | None:
        row = self._db.execute("SELECT id FROM sessions WHERE selected AND NOT archived").fetchone()
        return row[0] if row else None
