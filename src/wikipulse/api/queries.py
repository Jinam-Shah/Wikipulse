"""SQL behind the API. Every function takes a connection and returns plain dicts shaped
like the response models. Times are relative to the stream head (the newest stored
edit), so a replayed or paused stream still shows its latest activity."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import psycopg
from psycopg.rows import dict_row

from wikipulse.ai.summaries import page_url
from wikipulse.wikimedia.http import site_for_wiki


def rows(conn: psycopg.Connection, sql: str, params: Any = None) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def one(conn: psycopg.Connection, sql: str, params: Any = None) -> dict | None:
    r = rows(conn, sql, params)
    return r[0] if r else None


def diff_url(wiki: str, revision_id: int | None) -> str | None:
    site = site_for_wiki(wiki)
    return f"https://{site}/w/index.php?diff={revision_id}" if site and revision_id else None


def stream_head(conn: psycopg.Connection) -> datetime | None:
    return conn.execute("SELECT max(ts) FROM edits").fetchone()[0]


# --- live stats ----------------------------------------------------------------------


def live_stats(conn: psycopg.Connection, wiki: str, minutes: int) -> dict:
    newest = conn.execute(
        "SELECT max(window_start) FROM wiki_metrics_1min WHERE wiki = %s", (wiki,)
    ).fetchone()[0]
    series: list[dict] = []
    if newest is not None:
        # The newest minute may still be filling; stop at the one before it.
        end = newest
        series = rows(
            conn,
            "SELECT window_start AS minute, edits, bot_edits, anon_edits, new_pages, reverts "
            "FROM wiki_metrics_1min WHERE wiki = %s AND window_start >= %s "
            "AND window_start < %s ORDER BY window_start",
            (wiki, end - timedelta(minutes=minutes), end),
        )
    n = max(len(series), 1)
    edits = sum(p["edits"] for p in series)
    return {
        "wiki": wiki,
        "as_of": newest,
        "minutes": len(series),
        "edits_per_minute": round(edits / n, 2),
        "bot_share": round(sum(p["bot_edits"] for p in series) / edits, 4) if edits else 0.0,
        "anon_share": round(sum(p["anon_edits"] for p in series) / edits, 4) if edits else 0.0,
        "new_pages_per_minute": round(sum(p["new_pages"] for p in series) / n, 2),
        "reverts_per_minute": round(sum(p["reverts"] for p in series) / n, 2),
        "series": series,
    }


# --- trends --------------------------------------------------------------------------

TREND_COLUMNS = """
    t.trend_id, t.wiki, t.page_id, t.page_title, t.status, t.started_at, t.peak_at,
    t.ended_at, t.peak_zscore, t.total_edits, t.distinct_editors, t.views_status,
    t.views_ratio, t.cluster_id, c.title AS story_title, x.text AS x_text,
    x.verdict AS x_verdict, x.sources AS x_sources, x.model AS x_model,
    x.created_at AS x_created_at
"""
TREND_JOINS = """
    FROM trends t
    LEFT JOIN clusters c ON c.cluster_id = t.cluster_id
    LEFT JOIN LATERAL (
        SELECT text, verdict, sources, model, created_at FROM trend_explanations e
        WHERE e.trend_id = t.trend_id ORDER BY created_at DESC LIMIT 1
    ) x ON true
"""


def _trend(r: dict, full: bool = False) -> dict:
    exp = None
    if r["x_text"]:
        exp = {"text": r["x_text"], "verdict": r["x_verdict"]}
        if full:
            exp |= {"sources": r["x_sources"], "model": r["x_model"],
                    "created_at": r["x_created_at"]}  # fmt: skip
    return {
        **{k: v for k, v in r.items() if not k.startswith("x_") and k not in
           ("cluster_id", "story_title")},
        "page_url": page_url(r["wiki"], r["page_title"]),
        "story": {"cluster_id": r["cluster_id"], "title": r["story_title"]}
        if r["cluster_id"] and r["story_title"] else None,
        "explanation": exp,
    }  # fmt: skip


def trends(
    conn: psycopg.Connection, *, status: str, hours: float, wiki: str | None,
    confirmed_only: bool, sort: str, limit: int,
) -> dict:  # fmt: skip
    head = stream_head(conn)
    if head is None:
        return {"as_of": None, "trends": []}
    order = "t.peak_zscore DESC" if sort == "strength" else "t.started_at DESC"
    found = rows(
        conn,
        f"SELECT {TREND_COLUMNS} {TREND_JOINS} "
        "WHERE t.last_active_window >= %(since)s "
        "AND (%(status)s = 'all' OR t.status = %(status)s) "
        "AND (%(wiki)s::text IS NULL OR t.wiki = %(wiki)s) "
        "AND (NOT %(confirmed)s OR t.views_status = 'confirmed') "
        f"ORDER BY {order} LIMIT %(limit)s",
        {"since": head - timedelta(hours=hours), "status": status, "wiki": wiki,
         "confirmed": confirmed_only, "limit": limit},
    )  # fmt: skip
    return {"as_of": head, "trends": [_trend(r) for r in found]}


def trend(conn: psycopg.Connection, trend_id: int) -> dict | None:
    r = one(conn, f"SELECT {TREND_COLUMNS} {TREND_JOINS} WHERE t.trend_id = %s", (trend_id,))
    if r is None:
        return None
    windows = rows(
        conn,
        "SELECT window_start, edits, distinct_editors, zscore FROM trend_windows "
        "WHERE trend_id = %s ORDER BY window_start",
        (trend_id,),
    )
    return {**_trend(r, full=True), "windows": windows}


# --- stories -------------------------------------------------------------------------


def stories(conn: psycopg.Connection, *, status: str = "active", limit: int = 20,
            cluster_id: int | None = None) -> list[dict]:  # fmt: skip
    found = rows(
        conn,
        """
        SELECT c.cluster_id, c.title, c.title_source, c.status, c.cohesion, c.updated_at,
               m.trend_id, m.wiki, m.page_title, m.similarity, x.text, x.verdict
        FROM clusters c
        JOIN cluster_members m USING (cluster_id)
        LEFT JOIN LATERAL (
            SELECT text, verdict FROM trend_explanations e WHERE e.trend_id = m.trend_id
            ORDER BY created_at DESC LIMIT 1
        ) x ON true
        WHERE (%(id)s::bigint IS NULL OR c.cluster_id = %(id)s)
          AND (%(id)s::bigint IS NOT NULL OR %(status)s = 'all' OR c.status = %(status)s)
        ORDER BY c.updated_at DESC, c.cluster_id, m.similarity DESC
        """,
        {"id": cluster_id, "status": status},
    )
    out: dict[int, dict] = {}
    for r in found:
        s = out.get(r["cluster_id"])
        if s is None:
            if len(out) >= limit:
                continue
            s = out[r["cluster_id"]] = {
                "cluster_id": r["cluster_id"], "title": r["title"],
                "title_source": "automatic" if r["title_source"] == "fallback" else "AI-generated",
                "status": r["status"], "cohesion": round(r["cohesion"], 3),
                "updated_at": r["updated_at"], "pages": [],
            }  # fmt: skip
        s["pages"].append({
            "trend_id": r["trend_id"], "wiki": r["wiki"], "page_title": r["page_title"],
            "page_url": page_url(r["wiki"], r["page_title"]),
            "similarity": round(r["similarity"], 3),
            "explanation": {"text": r["text"], "verdict": r["verdict"]} if r["text"] else None,
        })  # fmt: skip
    return sorted(out.values(), key=lambda s: (-len(s["pages"]), -s["updated_at"].timestamp()))


# --- edit wars -----------------------------------------------------------------------

WAR_COLUMNS = """war_id, wiki, page_id, page_title, status, started_at, last_revert_at,
    ended_at, revert_count, editors_involved, mutual_pairs, score"""


def _war(r: dict) -> dict:
    return {**r, "page_url": page_url(r["wiki"], r["page_title"]), "score": round(r["score"], 1)}


def edit_wars(conn: psycopg.Connection, *, status: str, min_score: float, sort: str,
              limit: int, wiki: str | None = None) -> list[dict]:  # fmt: skip
    order = "last_revert_at DESC" if sort == "recent" else "score DESC"
    found = rows(
        conn,
        f"SELECT {WAR_COLUMNS} FROM edit_wars "
        "WHERE (%(status)s = 'all' OR status = %(status)s) AND score >= %(min)s "
        "AND (%(wiki)s::text IS NULL OR wiki = %(wiki)s) "
        f"ORDER BY {order} LIMIT %(limit)s",
        {"status": status, "min": min_score, "wiki": wiki, "limit": limit},
    )
    return [_war(r) for r in found]


def edit_war(conn: psycopg.Connection, war_id: int) -> dict | None:
    from wikipulse.wars.store import timeline

    r = one(conn, f"SELECT {WAR_COLUMNS} FROM edit_wars WHERE war_id = %s", (war_id,))
    if r is None:
        return None
    events = timeline(conn, r["wiki"], r["page_id"], r["started_at"], r["last_revert_at"])
    return {**_war(r), "timeline": events}


# --- high-risk edits -----------------------------------------------------------------


def risky_edits(conn: psycopg.Connection, *, wiki: str | None, hours: float,
                limit: int) -> dict:  # fmt: skip
    model = one(conn, "SELECT version, threshold FROM model_runs WHERE is_current LIMIT 1")
    head = stream_head(conn)
    if model is None or head is None:
        return {"threshold": model["threshold"] if model else None, "edits": []}
    found = rows(
        conn,
        "SELECT revision_id, wiki, page_title, ts, bytes_new - bytes_old AS bytes_delta, "
        "risk_score, model_version FROM edits "
        "WHERE risk_score IS NOT NULL AND risk_score >= %(t)s AND ts >= %(since)s "
        "AND (%(wiki)s::text IS NULL OR wiki = %(wiki)s) "
        "ORDER BY ts DESC LIMIT %(limit)s",
        {"t": model["threshold"], "since": head - timedelta(hours=hours), "wiki": wiki,
         "limit": limit},
    )  # fmt: skip
    for r in found:
        r["page_url"] = page_url(r["wiki"], r["page_title"])
        r["diff_url"] = diff_url(r["wiki"], r["revision_id"])
        r["risk_score"] = round(float(r["risk_score"]), 4)
    return {"threshold": round(model["threshold"], 4), "edits": found}


# --- page view -----------------------------------------------------------------------


def find_page(conn: psycopg.Connection, wiki: str, title: str) -> dict | None:
    title = title.replace("_", " ").strip()
    return one(
        conn,
        "SELECT page_id, page_title FROM edits WHERE wiki = %s AND page_title = %s "
        "ORDER BY ts DESC LIMIT 1",
        (wiki, title),
    )


def page_view(conn: psycopg.Connection, wiki: str, title: str, summary) -> dict | None:
    page = find_page(conn, wiki, title)
    if page is None:
        return None
    pid, title = page["page_id"], page["page_title"]
    head = stream_head(conn)
    since = head - timedelta(hours=24)
    totals = one(
        conn,
        "SELECT count(*) AS edits, count(DISTINCT coalesce(user_name, event_id)) AS editors, "
        "count(*) FILTER (WHERE revert_kind IS NOT NULL) AS reverts FROM edits "
        "WHERE wiki = %s AND page_id = %s AND ts > %s",
        (wiki, pid, since),
    )
    activity = rows(
        conn,
        "SELECT window_start, edits, distinct_editors, reverts FROM page_metrics_5min "
        "WHERE wiki = %s AND page_id = %s AND window_start > %s ORDER BY window_start",
        (wiki, pid, since),
    )
    recent = rows(
        conn,
        "SELECT revision_id, ts, bytes_new - bytes_old AS bytes_delta, "
        "revert_kind IS NOT NULL AS is_revert, risk_score FROM edits "
        "WHERE wiki = %s AND page_id = %s ORDER BY ts DESC LIMIT 20",
        (wiki, pid),
    )
    for r in recent:
        r["diff_url"] = diff_url(wiki, r["revision_id"])
        r["risk_score"] = None if r["risk_score"] is None else round(float(r["risk_score"]), 4)
    page_trends = rows(
        conn,
        f"SELECT {TREND_COLUMNS} {TREND_JOINS} WHERE t.wiki = %s AND t.page_id = %s "
        "AND t.started_at > %s ORDER BY t.started_at DESC LIMIT 10",
        (wiki, pid, head - timedelta(days=7)),
    )
    wars = rows(
        conn,
        f"SELECT {WAR_COLUMNS} FROM edit_wars WHERE wiki = %s AND page_id = %s "
        "ORDER BY started_at DESC LIMIT 10",
        (wiki, pid),
    )
    return {
        "wiki": wiki, "page_id": pid, "page_title": title, "page_url": page_url(wiki, title),
        "description": summary.description if summary else None,
        "extract": summary.extract if summary else None, "as_of": head,
        "edits_24h": totals["edits"], "editors_24h": totals["editors"],
        "reverts_24h": totals["reverts"], "activity": activity, "recent_edits": recent,
        "trends": [_trend(r) for r in page_trends], "edit_wars": [_war(w) for w in wars],
    }  # fmt: skip


def widget(conn: psycopg.Connection, wiki: str, limit: int) -> list[dict]:
    result = trends(conn, status="all", hours=24, wiki=wiki, confirmed_only=False,
                    sort="strength", limit=limit)  # fmt: skip
    return [
        {"page_title": t["page_title"], "page_url": t["page_url"], "started_at": t["started_at"],
         "explanation": t["explanation"]["text"] if t["explanation"] else None}
        for t in result["trends"]
    ]  # fmt: skip


# --- users (rows written by Auth.js in the web app) -----------------------------------


def user(conn: psycopg.Connection, user_id: int) -> dict | None:
    return one(
        conn,
        "SELECT u.id, u.name, u.email, "
        "(SELECT count(*) FROM watchlist_items w WHERE w.user_id = u.id) AS watchlist_items, "
        "(SELECT count(*) FROM api_keys k WHERE k.user_id = u.id AND k.revoked_at IS NULL) "
        "AS api_keys FROM users u WHERE u.id = %s",
        (user_id,),
    )
