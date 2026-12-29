"""Find edit wars in recent edits and store them in `edit_wars` (idempotent upserts).

Works in event time: "now" is the newest edit's timestamp, so a replay of history gives
the same result as live running. Pages with any revert in the last 48 h are re-examined
with 72 h of their history; each war episode is upserted on (wiki, page_id, started_at),
so re-running changes nothing unless new reverts arrived.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

import pandas as pd
import psycopg

from wikipulse.ml.labels import find_reverts
from wikipulse.wars.detector import GAP, Episode, episodes, revert_events

COLS = [
    "event_id", "wiki", "page_id", "page_title", "revision_id", "ts", "user_name",
    "bytes_old", "bytes_new", "revert_kind", "rev_sha1", "parent_rev_sha1",
]  # fmt: skip

UPSERT = """
INSERT INTO edit_wars (wiki, page_id, page_title, status, started_at, last_revert_at, ended_at,
    revert_count, editors_involved, reverting_editors, mutual_pairs,
    max_reverts_one_editor_24h, reverted_bytes, score)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (wiki, page_id, started_at) DO UPDATE SET
    page_title = EXCLUDED.page_title, status = EXCLUDED.status,
    last_revert_at = EXCLUDED.last_revert_at, ended_at = EXCLUDED.ended_at,
    revert_count = EXCLUDED.revert_count, editors_involved = EXCLUDED.editors_involved,
    reverting_editors = EXCLUDED.reverting_editors, mutual_pairs = EXCLUDED.mutual_pairs,
    max_reverts_one_editor_24h = EXCLUDED.max_reverts_one_editor_24h,
    reverted_bytes = EXCLUDED.reverted_bytes, score = EXCLUDED.score, updated_at = now()
"""


@dataclass(frozen=True)
class DetectResult:
    pages_scanned: int
    wars_upserted: int
    active: int
    head: datetime | None


def load_page_edits(conn: psycopg.Connection, pages: list[tuple[str, int]], start, end):
    if not pages:
        return pd.DataFrame(columns=COLS)
    wikis, ids = zip(*pages, strict=True)
    rows = conn.execute(
        f"""
        SELECT {", ".join("e." + c for c in COLS)} FROM edits e
        JOIN unnest(%s::text[], %s::bigint[]) AS p(wiki, page_id) USING (wiki, page_id)
        WHERE e.ts >= %s AND e.ts <= %s ORDER BY e.wiki, e.page_id, e.revision_id
        """,
        (list(wikis), list(ids), start, end),
    ).fetchall()
    df = pd.DataFrame(rows, columns=COLS)
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    return df


def page_episodes(page: pd.DataFrame) -> list[Episode]:
    reverts = find_reverts(page, GAP)
    by = reverts.reverted_by.dropna().to_dict()
    records = page.sort_values("revision_id").to_dict("records")
    for r in records:
        r["ts"] = r["ts"].to_pydatetime()
    return episodes(revert_events(records, by))


def detect(conn: psycopg.Connection, batch_pages: int = 500) -> DetectResult:
    head = conn.execute("SELECT max(ts) FROM edits").fetchone()[0]
    if head is None:
        return DetectResult(0, 0, 0, None)
    pages = conn.execute(
        "SELECT DISTINCT wiki, page_id FROM edits WHERE revert_kind IS NOT NULL AND ts >= %s",
        (head - timedelta(hours=48),),
    ).fetchall()
    upserted = 0
    for i in range(0, len(pages), batch_pages):
        chunk = pages[i : i + batch_pages]
        df = load_page_edits(conn, chunk, head - timedelta(hours=72), head)
        rows = []
        for (wiki, page_id), page in df.groupby(["wiki", "page_id"], sort=False):
            title = page.sort_values("ts")["page_title"].iloc[-1]
            for ep in page_episodes(page):
                if not ep.is_war:
                    continue
                active = head - ep.last_revert_at <= GAP
                rows.append((
                    wiki, int(page_id), title, "active" if active else "ended",
                    ep.started_at, ep.last_revert_at, None if active else ep.last_revert_at + GAP,
                    ep.revert_count, ep.editors_involved, ep.reverting_editors,
                    ep.mutual_pairs, ep.max_reverts_one_editor_24h, ep.reverted_bytes, ep.score,
                ))  # fmt: skip
        with conn.transaction():
            if rows:
                conn.cursor().executemany(UPSERT, rows)
            upserted += len(rows)
    with conn.transaction():
        # Wars whose page went quiet (and so wasn't re-scanned) end 24 h after their last revert.
        conn.execute(
            "UPDATE edit_wars SET status = 'ended', "
            "ended_at = last_revert_at + interval '24 hours', updated_at = now() "
            "WHERE status = 'active' AND last_revert_at < %s",
            (head - GAP,),
        )
    active = conn.execute("SELECT count(*) FROM edit_wars WHERE status = 'active'").fetchone()[0]
    return DetectResult(len(pages), upserted, active, head)


def timeline(conn: psycopg.Connection, wiki: str, page_id: int, start, end) -> list[dict]:
    """Revert-by-revert timeline of a page between two times (for the war view)."""
    from wikipulse.wikimedia.http import site_for_wiki

    df = load_page_edits(conn, [(wiki, page_id)], start - GAP, end)
    if df.empty:
        return []
    reverts = find_reverts(df, GAP)
    records = df.sort_values("revision_id").to_dict("records")
    for r in records:
        r["ts"] = r["ts"].to_pydatetime()
    site = site_for_wiki(wiki)
    out = []
    for ev in revert_events(records, reverts.reverted_by.dropna().to_dict()):
        if start <= ev.ts <= end:
            out.append({
                "ts": ev.ts.isoformat(), "reverter": ev.reverter,
                "reverted": sorted(ev.reverted_users), "reverted_bytes": ev.reverted_bytes,
                "revision_id": ev.revision_id,
                "diff_url": f"https://{site}/w/index.php?diff={ev.revision_id}" if site else None,
            })  # fmt: skip
    return out
