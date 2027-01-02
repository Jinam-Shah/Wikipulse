"""Page summaries (short description + lead extract) from the Wikimedia REST API, cached
in `page_summaries` for a day so each page is fetched at most once a day."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import quote

import httpx
import psycopg

from wikipulse.wikimedia.http import WikimediaClient, site_for_wiki

MAX_AGE = timedelta(hours=24)


@dataclass(frozen=True)
class PageSummary:
    wiki: str
    title: str
    description: str | None
    extract: str | None
    url: str | None

    def text(self, max_chars: int = 1200) -> str:
        parts = [p for p in (self.description, self.extract) if p]
        return " ".join(parts)[:max_chars]


def page_url(wiki: str, title: str) -> str | None:
    site = site_for_wiki(wiki)
    return f"https://{site}/wiki/{quote(title.replace(' ', '_'), safe='')}" if site else None


def get_summary(
    conn: psycopg.Connection, client: WikimediaClient | None, wiki: str, title: str
) -> PageSummary:
    """Cached summary; fetched when missing or older than a day. With no client (or when
    the API is unavailable) the cached row, or an empty summary, is returned."""
    row = conn.execute(
        "SELECT description, extract, url, now() - fetched_at > %s FROM page_summaries "
        "WHERE wiki = %s AND page_title = %s",
        (MAX_AGE, wiki, title),
    ).fetchone()
    if row and not row[3]:
        return PageSummary(wiki, title, row[0], row[1], row[2])
    site = site_for_wiki(wiki)
    if client is None or site is None:
        return PageSummary(wiki, title, *(row[:3] if row else (None, None, page_url(wiki, title))))
    try:
        data = client.get_json(
            f"https://{site}/api/rest_v1/page/summary/{quote(title.replace(' ', '_'), safe='')}"
        )
        desc, extract = data.get("description"), data.get("extract")
        url = ((data.get("content_urls") or {}).get("desktop") or {}).get("page")
    except httpx.HTTPStatusError as exc:  # e.g. 404: page deleted or moved since the edit
        if exc.response.status_code >= 500 or exc.response.status_code == 429:
            raise
        desc = extract = None
        url = None
    url = url or page_url(wiki, title)
    conn.execute(
        """
        INSERT INTO page_summaries (wiki, page_title, description, extract, url)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (wiki, page_title) DO UPDATE SET description = EXCLUDED.description,
            extract = EXCLUDED.extract, url = EXCLUDED.url, fetched_at = now()
        """,
        (wiki, title, desc, extract, url),
    )
    return PageSummary(wiki, title, desc, extract, url)
