"""Select a bounded, read-only record from the current chat for a fresh AI session."""

import re
from dataclasses import dataclass
from unicodedata import normalize

from iphonedesk.memory_text import keywords, sensitive

MAX_HISTORY = 40
MAX_CHARS = 24_000
MAX_EXCERPTS = 2_400  # Part of MAX_CHARS, shared by all turns in this AI session.
_SHORT_REPLY = 480
_GENERIC = {
    "계속",
    "계속해",
    "계속해줘",
    "이어서",
    "다음",
    "다시",
    "질문",
    "이전",
    "continue",
    "next",
    "again",
}
_DECISION = re.compile(
    r"결정|확정|정정|하기로|하지\s*마|대신|반드시|최종|완료|남은\s*작업|다음\s*단계"
    r"|\b(decided|agreed|instead|correction|must|never|do not|final|completed|next steps?)\b",
    re.IGNORECASE,
)


def _shorten(reply, limit):
    if len(reply) <= limit:
        return reply
    gap = "\n[…]\n"
    half = (limit - len(gap)) // 2
    return reply[:half] + gap + reply[-half:]


def recent(history):
    """Keep a contiguous tail. Never turn a fragment of an old request into a whole one."""
    rows = []
    start = len(history)
    budget = MAX_CHARS
    for index in reversed(range(max(0, start - MAX_HISTORY), start)):
        role, body = history[index]
        if role not in ("user", "assistant") or not isinstance(body, str):
            continue
        if role == "assistant":
            body = _shorten(body, 4000)
        if len(body) > budget:
            break
        rows.append((role, body))
        budget -= len(body)
        start = index
    return start, rows[::-1]


@dataclass
class _Exchange:
    user: str
    reply: str
    words: set[str]
    opening: bool
    decision: bool

    def size(self):
        return len(self.user) + len(self.reply)

    def record(self, index):
        row = {"earlier": index + 1, "user": self.user}
        if self.reply:
            row["assistant"] = self.reply
        return row


def _exchanges(history, stop):
    """Index only text eligible for extra recall, keeping matches with their author and answer."""
    seen = set()
    # Also skip exact repeats of an exchange already present in the recent tail.
    for index in reversed(range(len(history))):
        role, user = history[index]
        if role != "user" or not isinstance(user, str) or len(user) > 1200:
            continue
        reply = ""
        if index + 1 < len(history) and index + 1 != stop:
            author, answer = history[index + 1]
            if author == "assistant" and isinstance(answer, str):
                reply = _shorten(answer, _SHORT_REPLY)
        if (user, reply) in seen:
            continue
        seen.add((user, reply))
        if index >= stop:
            continue
        text = normalize("NFKC", user + "\n" + reply)
        opening = index == 0 and len(history) > 1 and history[1][0] == "assistant"
        yield index, _Exchange(user, reply, keywords(text.casefold()), opening, bool(_DECISION.search(text)))


class Recall:
    """One per CLI session. Send recent messages once, then only unseen matches to a new question."""

    def __init__(self):
        self.older = None
        self.remaining = MAX_EXCERPTS
        self.slots = 8  # Many tiny matches would otherwise spend more on framing than on content.

    def select(self, question, history):
        if self.older is not None:
            return self._matches(question, first=False)

        start, tail = recent(history)
        self.older = dict(_exchanges(history, start)) if start else {}
        # Make room by shortening older replies, never by dropping a recent user message.
        space = MAX_CHARS - sum(len(body) for _, body in tail)
        shrinkable = {
            i: len(body) - _SHORT_REPLY
            for i, (role, body) in enumerate(tail[:-2])
            if role == "assistant" and len(body) > _SHORT_REPLY
        }
        available = min(MAX_EXCERPTS, space + sum(shrinkable.values()))
        self.remaining = available
        excerpts = self._matches(question, first=True)
        space -= available - self.remaining
        for index, room in shrinkable.items():
            if space >= 0:
                break
            role, body = tail[index]
            shorter = _shorten(body, len(body) - min(room, -space))
            tail[index] = role, shorter
            space += len(body) - len(shorter)
        self.remaining = min(self.remaining, space)
        return excerpts + [{role: body} for role, body in tail]

    def _matches(self, question, *, first):
        if not self.older or not self.remaining or not self.slots:
            return []

        query = keywords(normalize("NFKC", question[:2000]).casefold()) - _GENERIC
        ranked = []
        for index, item in self.older.items():
            overlap = len(query & item.words)
            if overlap or (first and (item.opening or item.decision)):
                ranked.append((item.opening, overlap, item.decision, index))

        chosen = {}
        for *_, index in sorted(ranked, reverse=True):
            item = self.older.pop(index)
            if item.size() > self.remaining or sensitive(normalize("NFKC", item.user + "\n" + item.reply)):
                continue
            chosen[index] = item.record(index)
            self.remaining -= item.size()
            self.slots -= 1
            if not self.slots or len(chosen) == (4 if first else 1):
                break
        return [chosen[index] for index in sorted(chosen)]
