"""A polite HTTP client for Wikimedia APIs (Action API, REST): one request at a time,
spaced to stay under `max_per_minute`, honouring Retry-After on 429 and backing off on
5xx. See docs/DATA_SOURCES.md for the rules (200 requests/min with a User-Agent)."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

import httpx

log = logging.getLogger(__name__)


class WikimediaUnavailable(Exception):
    """Still rate limited or failing after the allowed retries."""


class WikimediaClient:
    def __init__(
        self,
        user_agent: str,
        client: httpx.Client | None = None,
        *,
        max_per_minute: int = 60,
        max_retries: int = 4,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.client = client or httpx.Client(timeout=30.0, follow_redirects=True)
        self.headers = {"User-Agent": user_agent, "Accept": "application/json"}
        self.min_interval = 60.0 / max_per_minute
        self.max_retries = max_retries
        self.sleep = sleep
        self.clock = clock
        self._last = float("-inf")
        self.requests = 0

    def get_json(self, url: str, params: dict[str, Any] | None = None) -> dict:
        delay = 2.0
        for attempt in range(self.max_retries + 1):
            wait = self._last + self.min_interval - self.clock()
            if wait > 0:
                self.sleep(wait)
            self._last = self.clock()
            self.requests += 1
            try:
                resp = self.client.get(url, params=params, headers=self.headers)
            except httpx.TransportError as exc:
                log.warning("wikimedia request failed (%s); retrying", exc)
                self.sleep(delay)
                delay = min(delay * 2, 60)
                continue
            if resp.status_code == 429:
                retry_after = float(resp.headers.get("Retry-After", "") or delay)
                log.warning("wikimedia 429; waiting %.0fs (attempt %d)", retry_after, attempt + 1)
                self.sleep(retry_after)
                continue
            if resp.status_code >= 500:
                self.sleep(delay)
                delay = min(delay * 2, 60)
                continue
            resp.raise_for_status()
            return resp.json()
        raise WikimediaUnavailable(f"gave up after {self.max_retries + 1} attempts: {url}")


def site_for_wiki(wiki: str) -> str | None:
    """'enwiki' -> 'en.wikipedia.org' (None for wikis we can't map)."""
    from wikipulse.radar.pageviews import project_for_wiki

    project = project_for_wiki(wiki)
    return f"{project}.org" if project else None
