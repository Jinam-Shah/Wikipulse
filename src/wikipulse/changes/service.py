"""What Changed for a page: pick the revision range from our edits, fetch the real diff
once (Action API `compare`), summarize it, and cache the result in `change_summaries`.

The range is [parent of the first edit in the window, last edit in the window], so one
diff covers all the edits. Built on demand when someone opens a page (spec D5), then
served from the cache until a newer edit changes the range.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict
from datetime import datetime, timedelta

import psycopg

from wikipulse.changes.diff import parse_diff, summarize
from wikipulse.wikimedia.http import WikimediaClient, site_for_wiki

LICENSE = (
    "Text from Wikipedia, available under CC BY-SA 4.0 "
    "(https://creativecommons.org/licenses/by-sa/4.0/)."
)
_SECTION_COMMENT = re.compile(r"/\*\s*(.*?)\s*\*/")


def _period(hours: float) -> str:
    if hours == 1:
        return "in the last hour"
    if hours % 24 == 0:
        days = int(hours // 24)
        return "in the last day" if days == 1 else f"in the last {days} days"
    return f"in the last {round(hours, 1):g} hours"  # 3.91667 -> "3.9 hours"


def find_page(conn: psycopg.Connection, wiki: str, page: str | int):
    if isinstance(page, int) or str(page).isdigit():
        row = conn.execute(
            "SELECT page_id, page_title FROM edits WHERE wiki = %s AND page_id = %s "
            "ORDER BY ts DESC LIMIT 1",
            (wiki, int(page)),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT page_id, page_title FROM edits WHERE wiki = %s AND page_title = %s "
            "ORDER BY ts DESC LIMIT 1",
            (wiki, str(page).replace("_", " ")),
        ).fetchone()
    return row


def what_changed(
    conn: psycopg.Connection,
    client: WikimediaClient,
    wiki: str,
    page: str | int,
    hours: float = 24,
    now: datetime | None = None,
) -> dict | None:
    found = find_page(conn, wiki, page)
    if not found:
        return None
    page_id, title = found
    end = now or conn.execute("SELECT max(ts) FROM edits").fetchone()[0]
    edits = conn.execute(
        "SELECT revision_id, parent_revision_id, user_name, comment, ts, revert_kind FROM edits "
        "WHERE wiki = %s AND page_id = %s AND ts > %s AND ts <= %s ORDER BY revision_id",
        (wiki, page_id, end - timedelta(hours=hours), end),
    ).fetchall()
    site = site_for_wiki(wiki)
    if not edits or not site:
        return {"wiki": wiki, "page_id": page_id, "page_title": title, "edits": 0,
                "summary": f"No edits {_period(hours)}.", "cached": False}  # fmt: skip
    from_rev, to_rev = edits[0][1], edits[-1][0]
    cached = conn.execute(
        "SELECT summary, details, edits, editors FROM change_summaries "
        "WHERE wiki = %s AND from_revision IS NOT DISTINCT FROM %s AND to_revision = %s",
        (wiki, from_rev, to_rev),
    ).fetchone()
    if cached:
        summary, details, n_edits, n_editors = cached
        return {**details, "summary": summary, "cached": True}

    editors = len({e[2] or f"hidden:{e[0]}" for e in edits})
    comment_sections = [m for e in edits for m in _SECTION_COMMENT.findall(e[3] or "") if m]
    if from_rev:
        data = client.get_json(
            f"https://{site}/w/api.php",
            {"action": "compare", "fromrev": from_rev, "torev": to_rev, "prop": "diff",
             "format": "json", "formatversion": 2},
        )  # fmt: skip
        rows = parse_diff(data.get("compare", {}).get("body", ""))
    else:  # the page was created inside the window: everything is new
        data = client.get_json(
            f"https://{site}/w/api.php",
            {"action": "compare", "fromslots": "main", "fromtext-main": "", "torev": to_rev,
             "prop": "diff", "format": "json", "formatversion": 2},
        )  # fmt: skip
        rows = parse_diff(data.get("compare", {}).get("body", ""))
    reverts = sum(1 for e in edits if e[5])
    s = summarize(rows, edits=len(edits), editors=editors, period=_period(hours),
                  comment_sections=comment_sections, reverts=reverts)  # fmt: skip
    diff_url = (
        f"https://{site}/w/index.php?diff={to_rev}&oldid={from_rev}"
        if from_rev
        else f"https://{site}/w/index.php?oldid={to_rev}"
    )
    details = {
        "wiki": wiki, "page_id": page_id, "page_title": title, "hours": hours,
        "from_revision": from_rev, "to_revision": to_rev, "edits": len(edits),
        "editors": editors, **{k: v for k, v in asdict(s).items() if k != "summary"},
        "links": {
            "diff": diff_url,
            "history": f"https://{site}/w/index.php?title={title.replace(' ', '_')}&action=history",
            "page": f"https://{site}/wiki/{title.replace(' ', '_')}",
            "per_edit": [f"https://{site}/w/index.php?diff={e[0]}" for e in edits[-10:]],
        },
        "attribution": LICENSE,
    }  # fmt: skip
    with conn.transaction():
        conn.execute(
            "INSERT INTO change_summaries (wiki, page_id, page_title, from_revision, "
            "to_revision, edits, editors, summary, details) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
            (
                wiki,
                page_id,
                title,
                from_rev,
                to_rev,
                len(edits),
                editors,
                s.summary,
                json.dumps(details),
            ),
        )
    return {**details, "summary": s.summary, "cached": False}
