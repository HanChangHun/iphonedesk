"""Local chat preferences and provider-scoped memories on the history connection."""

import sqlite3
import time
from dataclasses import dataclass

from iphonedesk.memory_text import clean_note, extract, manual_topic, relevance

_PROVIDERS = ("codex", "claude")
_NANO = 1_000_000_000
_TEMPORARY = 30 * 86400
_AUTO_LIMIT = 50

_SCHEMA = """
PRAGMA secure_delete = ON;
CREATE TABLE IF NOT EXISTS memory_profile (
    id INTEGER PRIMARY KEY CHECK(id = 1),
    name TEXT NOT NULL,
    polite INTEGER NOT NULL,
    concise INTEGER NOT NULL,
    no_emoji INTEGER NOT NULL,
    enabled INTEGER NOT NULL,
    auto INTEGER NOT NULL,
    shared INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL CHECK(provider IN ('codex', 'claude')),
    body TEXT NOT NULL,
    topic TEXT NOT NULL,
    automatic INTEGER NOT NULL CHECK(automatic IN (0, 1)),
    updated_ns INTEGER NOT NULL,
    expires INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS memory_recent ON memories(provider, updated_ns DESC);
"""


@dataclass(frozen=True)
class Profile:
    name: str = ""
    polite: bool = True
    concise: bool = True
    no_emoji: bool = True
    enabled: bool = True
    auto: bool = True
    shared: bool = False


@dataclass(frozen=True)
class Note:
    id: int
    provider: str
    text: str
    automatic: bool
    updated: int
    expires: int


def _name(value: str) -> str:
    if not isinstance(value, str) or not value.isprintable():
        raise ValueError("Invalid display name")
    label = clean_note(value) if value.strip() else ""
    if len(label) > 30:
        raise ValueError("Invalid display name")
    return label


class Memory:
    """Manage notes separately from transcripts. Never mine existing chat history."""

    def __init__(self, connection: sqlite3.Connection):
        self._db = connection
        connection.executescript(_SCHEMA)
        with connection:
            self._expire()

    def profile(self) -> Profile:
        row = self._db.execute(
            "SELECT name, polite, concise, no_emoji, enabled, auto, shared FROM memory_profile WHERE id = 1"
        ).fetchone()
        if not row:
            return Profile()
        name, *flags = row
        try:
            if all(type(v) is int and v in (0, 1) for v in flags):
                return Profile(_name(name), *map(bool, flags))
        except ValueError:
            pass
        # Corrupt settings must not opt anyone into sending or collecting memories.
        return Profile(enabled=False, auto=False)

    def configure(self, profile: Profile) -> None:
        flags = (
            profile.polite,
            profile.concise,
            profile.no_emoji,
            profile.enabled,
            profile.auto,
            profile.shared,
        )
        if any(type(v) is not bool for v in flags):
            raise ValueError("Invalid memory settings")
        with self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO memory_profile "
                "(id, name, polite, concise, no_emoji, enabled, auto, shared) VALUES (1, ?, ?, ?, ?, ?, ?, ?)",
                (_name(profile.name), *flags),
            )

    def _expire(self):
        self._db.execute("DELETE FROM memories WHERE expires > 0 AND expires <= ?", (int(time.time()),))

    def _recent(self, provider, shared=False):
        if provider not in _PROVIDERS:
            return
        now = int(time.time())
        stale = False
        rows = self._db.execute(
            "SELECT id, provider, body, automatic, updated_ns, expires, topic FROM memories "
            "WHERE provider IN (?, ?) ORDER BY updated_ns DESC, id DESC",
            _PROVIDERS if shared else (provider, provider),
        )
        for key, owner, text, auto, stamp, expires, topic in rows:
            if (
                not isinstance(topic, str)
                or type(auto) is not int
                or auto not in (0, 1)
                or type(stamp) is not int
                or stamp < 0
                or type(expires) is not int
                or expires not in (0, stamp // _NANO + _TEMPORARY)
            ):
                continue
            if expires and expires <= now:
                stale = True
                continue
            try:
                text = clean_note(text)
            except ValueError:
                continue
            yield Note(key, owner, text, bool(auto), stamp // _NANO, expires), topic
        # Avoid taking a write lock on the history database for every message.
        if stale:
            with self._db:
                self._expire()

    def notes(self, provider: str) -> list[Note]:
        return [note for note, _ in self._recent(provider)]

    def select(self, provider: str, question: str) -> list[Note]:
        profile = self.profile()
        if not profile.enabled or not isinstance(question, str) or not question.strip():
            return []
        candidates = []
        topics, texts = set(), set()
        for note, topic in self._recent(provider, profile.shared):
            # Resolve conflicts before scoring so an outdated preference cannot win
            # just because its old wording happens to match the question better.
            folded = note.text.casefold()
            if (topic and topic in topics) or folded in texts:
                continue
            topics.add(topic)
            texts.add(folded)
            score = relevance(question, note.text)
            if score > 0:
                candidates.append((score, note))
        chosen, remaining = [], 600
        for _, note in sorted(candidates, key=lambda item: item[0], reverse=True):
            if len(note.text) <= remaining:
                chosen.append(note)
                remaining -= len(note.text)
                if len(chosen) == 4:
                    break
        return chosen

    def add(self, provider: str, text: str, *, temporary=False) -> Note:
        return self._write(provider, clean_note(text), temporary)

    def edit(self, provider: str, note_id: int, text: str, *, temporary=False) -> Note:
        if type(note_id) is not int:
            raise KeyError(note_id)
        return self._write(provider, clean_note(text), temporary, note_id=note_id)

    def remember(self, provider: str, user_text: str) -> Note | None:
        profile = self.profile()
        if provider not in _PROVIDERS or not profile.enabled or not profile.auto:
            return None
        try:
            candidate = extract(user_text)
            if candidate:
                topic, text, temporary = candidate
                return self._write(provider, clean_note(text), temporary, auto_topic=topic)
        except ValueError:
            pass  # Never interrupt a message because it cannot be saved as a note.
        return None

    def _write(self, provider, text, temporary, *, note_id=None, auto_topic=None):
        if provider not in _PROVIDERS or type(temporary) is not bool:
            raise ValueError("Invalid memory options")
        automatic = auto_topic is not None
        topic = auto_topic if automatic else manual_topic(text)
        stamp = time.time_ns()
        updated = stamp // _NANO
        expires = updated + _TEMPORARY if temporary else 0
        with self._db:
            self._expire()
            if note_id is None:
                # Merge identical notes. For a shared topic, only automatic
                # notes can be overwritten. Keep distinct manual notes intact.
                prior = self._db.execute(
                    "SELECT id, automatic FROM memories WHERE provider = ? AND "
                    "(body = ? COLLATE NOCASE OR (topic <> '' AND topic = ? AND (automatic OR ?))) "
                    "ORDER BY automatic, updated_ns DESC LIMIT 1",
                    (provider, text, topic, automatic),
                ).fetchone()
                if prior:
                    note_id, was_auto = prior
                    if automatic and not was_auto:
                        return None
            data = (text, topic, automatic, stamp, expires, provider)
            if note_id is None:
                note_id = self._db.execute(
                    "INSERT INTO memories (body, topic, automatic, updated_ns, expires, provider) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    data,
                ).lastrowid
            else:
                changed = self._db.execute(
                    "UPDATE memories SET body=?, topic=?, automatic=?, updated_ns=?, expires=? "
                    "WHERE provider=? AND id=?",
                    (*data, note_id),
                )
                if not changed.rowcount:
                    raise KeyError(note_id)
            if automatic:
                self._db.execute(
                    "DELETE FROM memories WHERE id IN (SELECT id FROM memories WHERE provider=? AND automatic "
                    "ORDER BY updated_ns DESC, id DESC LIMIT -1 OFFSET ?)",
                    (provider, _AUTO_LIMIT),
                )
        return Note(note_id, provider, text, automatic, updated, expires)

    def delete(self, provider: str, note_id: int) -> None:
        if provider not in _PROVIDERS or type(note_id) is not int:
            raise KeyError(note_id)
        with self._db:
            if not self._db.execute(
                "DELETE FROM memories WHERE provider = ? AND id = ?", (provider, note_id)
            ).rowcount:
                raise KeyError(note_id)

    def clear(self, provider: str) -> None:
        if provider not in _PROVIDERS:
            raise ValueError("Invalid provider")
        with self._db:
            self._db.execute("DELETE FROM memories WHERE provider = ?", (provider,))
