"""AI Trend Explanations (spec D4).

When a trend is confirmed by page views, gather three kinds of material:
  S1  the page summary (Wikimedia REST),
  S2  the most recent edit summaries written by editors during the trend,
  S3  what the edits actually changed (one Action API diff for the whole trend, Phase 8),
and ask the LLM for a 2-3 sentence neutral explanation that uses only that material and
says "unclear" when the edits don't explain the trend. The sources are stored with the
explanation, and it is refreshed only when the trend grows significantly.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

import psycopg

from wikipulse.ai.llm import BudgetExceeded, LLMError
from wikipulse.ai.summaries import get_summary, page_url
from wikipulse.changes.service import LICENSE, what_changed
from wikipulse.wikimedia.http import WikimediaUnavailable, site_for_wiki

log = logging.getLogger(__name__)

PROMPT_VERSION = "explain-v1"
# Refresh an explanation when the trend has at least doubled and gained 10+ edits.
GROWTH_FACTOR = 2.0
GROWTH_MIN_EDITS = 10
MAX_COMMENTS = 20
_SECTION = re.compile(r"/\*\s*(.*?)\s*\*/")
# Links to a user, their talk page or contributions (also temporary accounts "~2026-...").
_USER_LINK = re.compile(
    r"\[\[\s*:?\s*(?:Special:Contrib(?:ution)?s/|User(?:[ _]talk)?:)[^\]]*\]\]", re.IGNORECASE
)
_LINK = re.compile(r"\[\[(?:[^\]|]*\|)?([^\]|]*)\]\]")  # [[target|text]] -> text
_TEMP_ACCOUNT = re.compile(r"~\d{4}-\d+-\d+")


@dataclass(frozen=True)
class Source:
    id: str
    kind: str  # page_summary | edit_summaries | diff
    title: str
    url: str | None
    excerpt: str


@dataclass(frozen=True)
class TrendFacts:
    trend_id: int
    wiki: str
    page_id: int
    page_title: str
    started_at: datetime
    end: datetime  # end of the last active window
    total_edits: int
    distinct_editors: int
    peak_zscore: float
    views_ratio: float | None


@dataclass(frozen=True)
class Explanation:
    text: str
    verdict: str  # explained | unclear
    sources: list[Source]


def clean_comment(comment: str, names: Sequence[str] = ()) -> str:
    """Make an edit summary safe and readable for the model:
    '/* Career */ fix date' -> 'Career: fix date', and usernames removed, so
    'Undid revision 1 by [[Special:Contributions/X|X]] ([[User talk:X|talk]])'
    -> 'Undid revision 1 by an editor'. `names` (the page's editors in the window) are
    also replaced wherever they appear as plain text. Editors are never named to the LLM
    (spec Part J)."""
    c = _SECTION.sub(lambda m: f"{m.group(1)}:" if m.group(1) else "", comment or "")
    c = _USER_LINK.sub("an editor", c)
    c = re.sub(r"\(\s*an editor\s*\)", "", c)  # the "(talk)" link after a username
    c = re.sub(r"(an editor)(\s*,?\s*an editor)+", r"\1", c)
    c = _TEMP_ACCOUNT.sub("an editor", _LINK.sub(r"\1", c))
    # Rollback: "Reverted edits by ... to last version by Name" (the last name is plain text)
    c = re.sub(r"((?:last|previous) (?:version|revision) by) [^,;()]+", r"\1 an editor", c,
               flags=re.IGNORECASE)  # fmt: skip
    c = re.sub(r"Suggested by [^|]*?(\s*(?:\||$))", r"Suggested by an editor\1", c)  # citation bot
    for n in sorted({n for n in names if n and len(n) >= 3}, key=len, reverse=True):
        c = re.sub(rf"(?<![\w-]){re.escape(n)}(?![\w-])", "an editor", c)
    return re.sub(r"\s+", " ", c).strip(" :")


def build_sources(
    page_title: str,
    summary_text: str,
    summary_url: str | None,
    comments: list[str],
    history_url: str | None,
    change: dict | None,
    names: Sequence[str] = (),
) -> list[Source]:
    sources: list[Source] = []
    if summary_text:
        sources.append(
            Source(
                "S1",
                "page_summary",
                f"Wikipedia summary of '{page_title}'",
                summary_url,
                summary_text,
            )  # fmt: skip
        )
    seen: list[str] = []
    for c in comments:
        c = clean_comment(c, names)[:200]
        if c and c not in seen:
            seen.append(c)
        if len(seen) >= MAX_COMMENTS:
            break
    if seen:
        sources.append(
            Source(
                "S2",
                "edit_summaries",
                "Edit summaries written by editors during the trend",
                history_url,
                "\n".join(f"- {c}" for c in seen),
            )  # fmt: skip
        )
    if change and change.get("edits"):
        lines = [change.get("summary", "")]
        for k in change.get("key_changes", [])[:6]:
            if k.get("kind") == "reworded":
                lines.append(f"- reworded: '{k.get('before', '')[:300]}' -> "
                             f"'{k.get('after', '')[:300]}'")  # fmt: skip
            else:
                lines.append(f"- {k.get('kind')}: '{k.get('text', '')[:400]}'")
        sources.append(
            Source(
                "S3",
                "diff",
                "What the edits changed (text diff)",
                (change.get("links") or {}).get("diff"),
                "\n".join(lines)[:2500],
            )  # fmt: skip
        )
    # Ids follow the order the sources appear in, so the model sees S1, S2, S3 in sequence.
    return [Source(f"S{i}", s.kind, s.title, s.url, s.excerpt) for i, s in enumerate(sources, 1)]


SYSTEM = """You explain why a Wikipedia page is suddenly being edited a lot.
Rules:
- Use ONLY the numbered source material you are given. Do not use outside knowledge, do not guess at news events, dates or people that the material does not mention.
- Write 2-3 short, neutral, factual sentences in plain English. No markdown, no lists.
- Describe what is happening to the page and its subject, not the editors: never name or judge editors.
- If the material does not show why the page is suddenly active (for example the edits are only formatting, or the summaries are vague), set "verdict" to "unclear" and say plainly that it is unclear from the edits, then describe what the edits did.
- Cite the source ids you relied on.
Reply with JSON only: {"explanation": "...", "verdict": "explained" or "unclear", "sources": ["S1", ...]}"""


def build_prompt(facts: TrendFacts, sources: list[Source]) -> str:
    hours = max((facts.end - facts.started_at).total_seconds() / 3600, 5 / 60)
    views = (
        f"; page views rose to {facts.views_ratio:.1f}x their usual level"
        if facts.views_ratio
        else ""
    )
    head = (
        f"Page: {facts.page_title} ({facts.wiki})\n"
        f"Trend: {facts.total_edits} edits by up to {facts.distinct_editors} editors per 5 "
        f"minutes over {hours:.1f} hours, {facts.peak_zscore:.0f} standard deviations above "
        f"its normal edit rate{views}.\n\nSource material:\n"
    )
    body = "\n\n".join(f"[{s.id}] {s.title}\n{s.excerpt}" for s in sources)
    return head + body


_CITATION = re.compile(
    r"\s*[\[(]?\s*(?:Sources?:?\s*)?S\d+(?:\s*(?:,|and|&)\s*S\d+)*\s*[\])]?\s*(?=[.;,]|$)",
    re.IGNORECASE,
)


def strip_citations(text: str) -> str:
    """Drop source ids the model wrote into the prose ('... [S2, S3]', 'Sources S1, S2'):
    the cited sources are stored and shown separately, with links. (Seen on real replies.)"""
    out = _CITATION.sub("", text).strip()
    out = re.sub(r"\s+([.;,])", r"\1", out)
    if out and out[-1] not in ".!?":
        out += "."
    return out


def validate(data: dict, sources: list[Source]) -> Explanation:
    """Check the model's reply and keep only the sources it cited (all if it cited none)."""
    text = data.get("explanation")
    if not isinstance(text, str) or not text.strip():
        raise LLMError("reply has no explanation text")
    text = strip_citations(re.sub(r"\s+", " ", text).strip())[:800]
    verdict = str(data.get("verdict", "")).lower().strip()
    if verdict not in ("explained", "unclear"):
        verdict = "unclear" if text.lower().startswith("unclear") else "explained"
    cited = {str(s).strip().strip("[]").upper() for s in (data.get("sources") or [])}
    used = [s for s in sources if s.id in cited] or list(sources)
    return Explanation(text=text, verdict=verdict, sources=used)


def needs_refresh(explained_at_edits: int | None, total_edits: int) -> bool:
    if explained_at_edits is None:
        return True
    return (
        total_edits >= explained_at_edits * GROWTH_FACTOR
        and total_edits - explained_at_edits >= GROWTH_MIN_EDITS
    )


# --- database side -----------------------------------------------------------------

DUE = """
SELECT t.trend_id, t.wiki, t.page_id, t.page_title, t.started_at,
       t.last_active_window + interval '5 minutes', t.total_edits, t.distinct_editors,
       t.peak_zscore, t.views_ratio, e.trend_total_edits
FROM trends t
LEFT JOIN LATERAL (
    SELECT trend_total_edits FROM trend_explanations x
    WHERE x.trend_id = t.trend_id ORDER BY created_at DESC LIMIT 1
) e ON true
WHERE (t.views_status = 'confirmed' OR %(any_views)s)
  AND t.last_active_window >= %(since)s
ORDER BY t.peak_zscore DESC
"""


def due_trends(
    conn: psycopg.Connection, now: datetime, *, any_views: bool = False, limit: int = 20,
    lookback: timedelta = timedelta(hours=48),
) -> list[TrendFacts]:  # fmt: skip
    rows = conn.execute(DUE, {"any_views": any_views, "since": now - lookback}).fetchall()
    due = [r for r in rows if needs_refresh(r[10], r[6])]
    return [TrendFacts(*r[:10]) for r in due[:limit]]


def gather(conn: psycopg.Connection, wm_client, facts: TrendFacts) -> list[Source]:
    """Collect the source material for one trend (Wikimedia calls are cached)."""
    summary = get_summary(conn, wm_client, facts.wiki, facts.page_title)
    start = facts.started_at - timedelta(hours=1)  # the run-up to the first spiking window
    rows = conn.execute(
        "SELECT comment, user_name, is_bot FROM edits WHERE wiki = %s AND page_id = %s "
        "AND ts >= %s AND ts <= %s ORDER BY ts DESC LIMIT 300",
        (facts.wiki, facts.page_id, start, facts.end),
    ).fetchall()
    names = [r[1] for r in rows if r[1]]  # scrubbed from the summaries
    # Bot summaries ("fixing deprecated parameters (SomeBot 14)") never explain a trend.
    comments = [r[0] for r in rows if r[0] and not r[2]][:100]
    change = None
    if wm_client is not None:
        hours = (facts.end - start).total_seconds() / 3600
        try:
            change = what_changed(conn, wm_client, facts.wiki, facts.page_id, hours=hours,
                                  now=facts.end)  # fmt: skip
        except WikimediaUnavailable as exc:
            log.warning("diff unavailable for trend %d: %s", facts.trend_id, exc)
    site = site_for_wiki(facts.wiki)
    history = (
        f"https://{site}/w/index.php?title={facts.page_title.replace(' ', '_')}&action=history"
        if site
        else None
    )
    return build_sources(facts.page_title, summary.text(), summary.url or page_url(
        facts.wiki, facts.page_title), comments, history, change, names)  # fmt: skip


def explain_trend(conn: psycopg.Connection, llm, wm_client, facts: TrendFacts) -> Explanation:
    sources = gather(conn, wm_client, facts)
    if not sources:
        raise LLMError("no source material for this trend")
    reply = llm.generate_json(SYSTEM, build_prompt(facts, sources), purpose="explanation")
    exp = validate(reply.data, sources)
    conn.execute(
        """
        INSERT INTO trend_explanations (trend_id, text, verdict, sources, model, prompt_version,
            trend_total_edits, trend_peak_zscore)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (facts.trend_id, exp.text, exp.verdict, json.dumps([asdict(s) for s in exp.sources]),
         reply.model, PROMPT_VERSION, facts.total_edits, facts.peak_zscore),
    )  # fmt: skip
    return exp


def latest(conn: psycopg.Connection, trend_id: int) -> dict | None:
    row = conn.execute(
        "SELECT x.text, x.verdict, x.sources, x.model, x.created_at, t.page_title, t.wiki "
        "FROM trend_explanations x JOIN trends t USING (trend_id) "
        "WHERE x.trend_id = %s ORDER BY x.created_at DESC LIMIT 1",
        (trend_id,),
    ).fetchone()
    if not row:
        return None
    text, verdict, sources, model, created, title, wiki = row
    return {"trend_id": trend_id, "page_title": title, "wiki": wiki, "text": text,
            "verdict": verdict, "sources": sources, "model": model,
            "created_at": created.isoformat(), "label": "AI-generated from the sources below",
            "attribution": LICENSE}  # fmt: skip


def run(conn, llm, wm_client, now: datetime, *, any_views: bool = False, limit: int = 20):
    """Explain every due trend. Returns (explained, failed)."""
    ok = failed = 0
    for facts in due_trends(conn, now, any_views=any_views, limit=limit):
        try:
            exp = explain_trend(conn, llm, wm_client, facts)
            ok += 1
            log.info("explained trend %d (%s): %s", facts.trend_id, facts.page_title, exp.verdict)
        except LLMError as exc:
            failed += 1
            log.warning("could not explain trend %d (%s): %s", facts.trend_id,
                        facts.page_title, exc)  # fmt: skip
            if isinstance(exc, BudgetExceeded):
                break
    return ok, failed
