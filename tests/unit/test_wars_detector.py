"""Edit war detection on synthetic revert sequences (spec Part I)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd

from wikipulse.ml.labels import find_reverts
from wikipulse.wars.detector import RevertEvent, episodes, revert_events, score

T0 = datetime(2026, 12, 1, 12, tzinfo=UTC)


def history(rows):
    """rows: (minutes, user, sha, parent_sha[, bytes_delta][, revert_comment]) -> records."""
    out = []
    for i, r in enumerate(rows):
        mins, user, sha, parent = r[:4]
        delta = r[4] if len(r) > 4 else 50
        kind = r[5] if len(r) > 5 else None
        out.append({
            "event_id": f"e{i}", "wiki": "enwiki", "page_id": 1, "revision_id": 100 + i,
            "ts": T0 + timedelta(minutes=mins), "user_name": user, "bytes_old": 1000,
            "bytes_new": 1000 + delta, "revert_kind": kind, "rev_sha1": sha,
            "parent_rev_sha1": parent,
        })  # fmt: skip
    return out


def detect(rows):
    recs = history(rows)
    df = pd.DataFrame(recs)
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    by = find_reverts(df, timedelta(hours=24)).reverted_by.dropna().to_dict()
    return episodes(revert_events(recs, by))


# Alice keeps adding a claim, Bob keeps removing it: classic back-and-forth.
BACK_AND_FORTH = [
    (0, "Carol", "S0", "Z"),
    (10, "Alice", "S1", "S0", 400),  # adds
    (20, "Bob", "S0", "S1", -400),  # reverts Alice
    (30, "Alice", "S1", "S0", 400),  # reverts Bob
    (40, "Bob", "S0", "S1", -400),  # reverts Alice
    (50, "Alice", "S1", "S0", 400),  # reverts Bob
]


def test_back_and_forth_is_an_edit_war():
    [ep] = detect(BACK_AND_FORTH)
    assert ep.is_war
    assert ep.revert_count == 4
    assert ep.mutual_pairs == 1  # Alice <-> Bob
    assert ep.editors_involved == 2 and ep.reverting_editors == 2
    assert ep.max_reverts_one_editor_24h == 2
    assert ep.pairs[("Bob", "Alice")] == 2 and ep.pairs[("Alice", "Bob")] == 2
    assert ep.started_at == T0 + timedelta(minutes=20)


def test_patrollers_cleaning_up_one_off_vandalism_is_not_a_war():
    rows = [(0, "Carol", "S0", "Z")]
    for k, (vandal, patroller) in enumerate([("~v1", "P1"), ("~v2", "P2"), ("~v3", "P1")]):
        rows.append((10 + k * 10, vandal, f"V{k}", "S0", 30))
        rows.append((12 + k * 10, patroller, "S0", f"V{k}", -30))
    [ep] = detect(rows)
    assert ep.revert_count == 3 and ep.mutual_pairs == 0
    assert not ep.is_war  # nobody reverted anybody back


def test_self_reverts_are_ignored():
    rows = [(0, "Carol", "S0", "Z"), (5, "Alice", "S1", "S0"), (6, "Alice", "S0", "S1")] * 1
    assert detect(rows) == []


def test_a_quiet_day_splits_episodes():
    later = [(m + 60 * 30, u, s, p, *rest) for (m, u, s, p, *rest) in BACK_AND_FORTH[1:]]
    eps = detect(BACK_AND_FORTH + later)
    assert len(eps) == 2 and all(e.is_war for e in eps)


def test_summary_only_revert_targets_the_previous_revision():
    rows = [
        (0, "Carol", "S0", "Z"),
        (10, "Alice", "S1", "S0"),
        (20, "Bob", "S2", "S1", -40, "comment"),  # "rv": not an exact content revert
        (30, "Alice", "S1b", "S2", 40, "comment"),
        (40, "Bob", "S3", "S1b", -40, "comment"),
    ]
    [ep] = detect(rows)
    assert ep.revert_count == 3 and ep.mutual_pairs == 1 and ep.is_war


def test_more_than_three_reverts_by_one_editor_raises_the_score():
    def ev(i, who, victim):
        return RevertEvent(T0 + timedelta(minutes=i), f"e{i}", i, who, frozenset({victim}), 100)

    calm = episodes([ev(i, "Bob" if i % 2 else "Alice", "x") for i in range(4)])[0]
    rr = episodes([ev(i, "Bob", "Alice") for i in range(4)] + [ev(9, "Alice", "Bob")])[0]
    assert rr.max_reverts_one_editor_24h == 4
    assert rr.score > calm.score


def test_score_is_bounded_and_monotonic():
    assert score(3, 1, 2, 2, 0) < score(6, 1, 2, 2, 0) < score(6, 2, 4, 4, 10_000)
    assert 99.9 <= score(500, 50, 100, 100, 10**9) <= 100.0
    # Big wars stay distinguishable instead of tying at the cap.
    assert score(7, 2, 7, 3, 5_000) < score(21, 5, 9, 4, 20_000) < 100.0


def test_nan_from_pandas_is_not_mistaken_for_a_revert():
    """Regression: rows from a DataFrame carry NaN for missing values, and NaN is truthy."""
    recs = history([(0, "Carol", "S0", "Z"), (10, "Alice", "S1", "S0")])
    recs[1]["revert_kind"] = float("nan")
    recs[1]["bytes_old"] = float("nan")
    assert revert_events(recs, {}) == []
