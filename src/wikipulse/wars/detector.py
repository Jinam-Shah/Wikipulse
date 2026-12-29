"""Edit war detection on one page's history. Pure functions, no I/O.

A REVERT EVENT is an edit that undoes other people's edits: found exactly by content
hash (labels.find_reverts), or, for reverts flagged only by their edit summary, aimed at
the author of the previous revision. Self-reverts (undoing your own edit) are ignored.

Revert events on a page are grouped into EPISODES: a gap of more than 24 h ends one.
An episode is an EDIT WAR when it has >= 3 revert events AND at least one pair of
editors who reverted *each other* (back-and-forth), which is what separates a dispute from
patrollers cleaning up a one-off edit.

Signals (spec D6): revert count, distinct editors involved, back-and-forth pairs, size
of the reverted content, plus the most reverts one editor made in any 24 h (Wikipedia's
three-revert rule is about more than 3). The 0-100 score combines them; see
docs/DECISIONS.md D-040. All of this describes edit patterns on a page, never people.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta

GAP = timedelta(hours=24)


@dataclass(frozen=True)
class RevertEvent:
    ts: datetime
    event_id: str
    revision_id: int
    reverter: str
    reverted_users: frozenset[str]
    reverted_bytes: int


@dataclass(frozen=True)
class Episode:
    events: tuple[RevertEvent, ...]
    started_at: datetime
    last_revert_at: datetime
    revert_count: int
    editors_involved: int
    reverting_editors: int
    mutual_pairs: int
    max_reverts_one_editor_24h: int
    reverted_bytes: int
    score: float
    is_war: bool
    pairs: dict = field(default_factory=dict)  # (reverter, reverted) -> count


def score(revert_count: int, mutual: int, editors: int, max_one: int, nbytes: int) -> float:
    raw = (
        8 * revert_count
        + 20 * mutual
        + 4 * max(editors - 2, 0)
        + (15 if max_one > 3 else 0)  # more than 3 reverts by one editor in 24 h
        + 3 * math.log10(1 + nbytes)
    )
    # Saturating 0-100 scale: the biggest wars still rank against each other instead of
    # all sitting at a hard cap (on real data a hard cap put 5 of 21 wars at exactly 100).
    return round(100 * (1 - math.exp(-raw / 60)), 1)


def _max_in_24h(times: list[datetime]) -> int:
    times = sorted(times)
    best, j = 0, 0
    for i, t in enumerate(times):
        while t - times[j] > GAP:
            j += 1
        best = max(best, i - j + 1)
    return best


def summarize_episode(events: list[RevertEvent], min_reverts: int = 3) -> Episode:
    pairs: Counter = Counter()
    by_reverter: dict[str, list[datetime]] = {}
    people: set[str] = set()
    for ev in events:
        by_reverter.setdefault(ev.reverter, []).append(ev.ts)
        people.add(ev.reverter)
        for u in ev.reverted_users:
            pairs[(ev.reverter, u)] += 1
            people.add(u)
    mutual = {frozenset((a, b)) for (a, b) in pairs if (b, a) in pairs and a != b}
    max_one = max((_max_in_24h(t) for t in by_reverter.values()), default=0)
    nbytes = sum(ev.reverted_bytes for ev in events)
    n = len(events)
    return Episode(
        events=tuple(events),
        started_at=events[0].ts,
        last_revert_at=events[-1].ts,
        revert_count=n,
        editors_involved=len(people),
        reverting_editors=len(by_reverter),
        mutual_pairs=len(mutual),
        max_reverts_one_editor_24h=max_one,
        reverted_bytes=nbytes,
        score=score(n, len(mutual), len(people), max_one, nbytes),
        is_war=n >= min_reverts and len(mutual) >= 1,
        pairs=dict(pairs),
    )


def episodes(events: list[RevertEvent]) -> list[Episode]:
    """Split a page's revert events (any order) into episodes and summarize each."""
    out, current = [], []
    for ev in sorted(events, key=lambda e: (e.ts, e.revision_id)):
        if current and ev.ts - current[-1].ts > GAP:
            out.append(summarize_episode(current))
            current = []
        current.append(ev)
    if current:
        out.append(summarize_episode(current))
    return out


def _text(value) -> str | None:
    """A real non-empty string, or None. Rows that went through pandas carry NaN (which is
    truthy!) for missing values, so `if row["revert_kind"]` alone is not safe."""
    return value if isinstance(value, str) and value else None


def _int(value) -> int:
    return int(value) if isinstance(value, int | float) and value == value else 0


def revert_events(page_edits, reverted_by) -> list[RevertEvent]:
    """Build revert events for one page.

    page_edits: rows with event_id, revision_id, ts, user_name, bytes_old, bytes_new,
    revert_kind, sorted by revision_id. reverted_by: event_id -> event_id of the edit that
    reverted it (labels.find_reverts).
    """
    rows = list(page_edits)
    by_id = {r["event_id"]: r for r in rows}
    targets: dict[str, list[dict]] = {}
    for eid, rid in reverted_by.items():
        if rid in by_id and eid in by_id:
            targets.setdefault(rid, []).append(by_id[eid])
    events = []
    for i, r in enumerate(rows):
        reverter = _text(r["user_name"])
        if not reverter:
            continue  # suppressed username: can't attribute the revert
        undone = targets.get(r["event_id"])
        if not undone and _text(r.get("revert_kind")) and i > 0:
            undone = [rows[i - 1]]  # summary-only revert: aimed at the previous revision
        if not undone:
            continue
        others = [u for u in undone if _text(u["user_name"]) and u["user_name"] != reverter]
        if not others:
            continue  # self-revert
        nbytes = sum(abs(_int(u["bytes_new"]) - _int(u["bytes_old"])) for u in others)
        events.append(
            RevertEvent(
                ts=r["ts"],
                event_id=r["event_id"],
                revision_id=int(r["revision_id"]),
                reverter=reverter,
                reverted_users=frozenset(u["user_name"] for u in others),
                reverted_bytes=int(nbytes),
            )
        )
    return events
