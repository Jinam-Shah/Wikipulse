"""AI explanations and story clusters against real Postgres. Gemini, the embedding model
and the Wikimedia APIs are faked, so this needs no API key, model download or network."""

from __future__ import annotations

from datetime import timedelta

import httpx
import numpy as np
import pytest

from scenarios import LONG_AGO, T0, edit

pytestmark = pytest.mark.integration
psycopg = pytest.importorskip("psycopg")


class FakeGemini:
    """Stands in for GeminiClient; answers by purpose and records every prompt."""

    model = "fake-gemini"

    def __init__(self, related=True, outliers=()):
        self.related = related
        self.outliers = list(outliers)
        self.prompts = []

    def generate_json(self, system, prompt, *, temperature=0.2):
        from wikipulse.ai.llm import LLMReply

        self.prompts.append(prompt)
        if "Trending pages:" in prompt:
            title = "Storm Zed hits the coast" if self.related else ""
            data = {"title": title, "related": self.related, "outliers": self.outliers}
            return LLMReply(data, self.model, 50, 10, 300)
        return LLMReply(
            {"explanation": "The page is being updated as Storm Zed makes landfall.",
             "verdict": "explained", "sources": ["S1", "S3"]},
            self.model, 400, 30, 900,
        )  # fmt: skip


class FakeEmbedder:
    """Pages mentioning 'Storm' point one way, everything else its own way."""

    def encode(self, texts):
        out = []
        for i, t in enumerate(texts):
            v = np.zeros(32)
            if "Storm" in t:
                v[0], v[1 + i] = 1.0, 0.2
            else:
                v[10 + i] = 1.0
            out.append(v / np.linalg.norm(v))
        return np.array(out)


def wikimedia_handler(calls):
    def handler(req: httpx.Request):
        calls.append(str(req.url))
        if "/page/summary/" in req.url.path:
            title = req.url.path.rsplit("/", 1)[-1].replace("_", " ")
            desc = "Tropical cyclone" if "Storm" in title or title == "Page 1" else "Town"
            return httpx.Response(200, json={
                "title": title, "description": desc,
                "extract": f"{title} is a Storm Zed article." if desc != "Town" else "A town.",
                "content_urls": {"desktop": {"page": f"https://en.wikipedia.org/wiki/{title}"}},
            })  # fmt: skip
        added = (
            '<td class="diff-marker" data-marker="+"></td><td class="diff-addedline"><div>'
            "The storm made landfall on 9 November.</div></td>"
        )
        return httpx.Response(200, json={"compare": {"body": f"<tr><td></td>{added}</tr>"}})

    return handler


@pytest.fixture
def db(fresh_db_url):
    from wikipulse.processor.store import PostgresStore

    comments = ["/* Impact */ landfall", "update category", "", "/* Impact */ landfall"]
    events = [
        edit(i + 1, page=1, secs=60 * i, user=f"U{i}", comment=comments[i % 4]) for i in range(8)
    ]
    PostgresStore(psycopg.connect(fresh_db_url, autocommit=True)).write_batch(events, LONG_AGO)
    conn = psycopg.connect(fresh_db_url, autocommit=True)
    yield conn
    conn.close()


def add_trend(conn, page_id, title, *, views="confirmed", edits=20, minutes=10):
    return conn.execute(
        """
        INSERT INTO trends (wiki, page_id, page_title, status, started_at, peak_at,
            last_active_window, peak_zscore, peak_edits, distinct_editors, total_edits,
            views_status, views_ratio)
        VALUES ('enwiki', %s, %s, 'open', %s, %s, %s, 9.5, 8, 6, %s, %s, 4.0)
        RETURNING trend_id
        """,
        (page_id, title, T0, T0, T0 + timedelta(minutes=minutes), edits, views),
    ).fetchone()[0]


def clients(calls):
    from wikipulse.wikimedia.http import WikimediaClient

    http = httpx.Client(transport=httpx.MockTransport(wikimedia_handler(calls)))
    return WikimediaClient("WikiPulse-test/0", http, sleep=lambda s: None)


NOW = T0 + timedelta(minutes=30)


def test_explains_confirmed_trends_once_and_refreshes_on_growth(db):
    from wikipulse.ai import explain
    from wikipulse.ai.llm import LoggedLLM

    calls = []
    wm = clients(calls)
    gem = FakeGemini()
    llm = LoggedLLM(gem, db, max_per_day=10)
    confirmed = add_trend(db, 1, "Page 1")
    add_trend(db, 2, "Page 2", views="not_confirmed")

    assert explain.run(db, llm, wm, NOW) == (1, 0)  # the unconfirmed trend is skipped
    e = explain.latest(db, confirmed)
    assert e["verdict"] == "explained" and "landfall" in e["text"]
    assert [s["kind"] for s in e["sources"]] == ["page_summary", "diff"]  # the cited ones
    assert e["sources"][0]["url"] == "https://en.wikipedia.org/wiki/Page 1"
    assert e["label"].startswith("AI-generated") and e["attribution"].startswith("Text from")
    prompt = gem.prompts[0]
    assert "Impact: landfall" in prompt and "made landfall on 9 November" in prompt
    assert "U1" not in prompt  # editors are never named to the model

    # Cached: nothing is due until the trend grows significantly.
    assert explain.run(db, llm, wm, NOW) == (0, 0)
    db.execute("UPDATE trends SET total_edits = 45 WHERE trend_id = %s", (confirmed,))
    assert explain.run(db, llm, wm, NOW) == (1, 0)
    assert db.execute("SELECT count(*) FROM trend_explanations").fetchone()[0] == 2
    # The page summary was fetched once and then served from page_summaries.
    assert sum("/page/summary/" in c for c in calls) == 1

    log = db.execute("SELECT purpose, status, input_tokens FROM llm_calls").fetchall()
    assert log == [("explanation", "ok", 400)] * 2
    # --any-views includes the unconfirmed trend.
    assert explain.run(db, llm, wm, NOW, any_views=True) == (1, 0)


def test_daily_budget_stops_llm_calls(db):
    from wikipulse.ai import explain
    from wikipulse.ai.llm import BudgetExceeded, LoggedLLM

    for p in (1, 2, 3):
        add_trend(db, p, f"Page {p}")
    llm = LoggedLLM(FakeGemini(), db, max_per_day=2)
    ok, failed = explain.run(db, llm, clients([]), NOW)
    assert (ok, failed) == (2, 1)
    with pytest.raises(BudgetExceeded):
        llm.generate_json("s", "p", purpose="explanation")


def test_story_clusters_are_stable_titled_once_and_retired(db):
    from wikipulse.ai.llm import LoggedLLM
    from wikipulse.ai.stories import active_stories, update_stories

    wm = clients([])
    gem = FakeGemini()
    llm = LoggedLLM(gem, db)
    a = add_trend(db, 11, "Storm Zed")
    b = add_trend(db, 12, "Storm Zed in Florida")
    add_trend(db, 13, "Quiet Town")

    r = update_stories(db, FakeEmbedder(), llm, wm, NOW)
    assert (r.candidates, r.groups, r.created, r.titled_by_llm) == (3, 1, 1, 1)
    stories = active_stories(db)
    assert len(stories) == 1 and stories[0]["title"] == "Storm Zed hits the coast"
    assert stories[0]["title_source"] == "AI-generated"
    assert {p["page_title"] for p in stories[0]["pages"]} == {"Storm Zed", "Storm Zed in Florida"}
    cid = stories[0]["cluster_id"]
    assert db.execute(
        "SELECT trend_id FROM trends WHERE cluster_id = %s ORDER BY trend_id", (cid,)
    ).fetchall() == [(a,), (b,)]

    # Same members next run: same id, no new LLM call.
    r = update_stories(db, FakeEmbedder(), llm, wm, NOW)
    assert (r.created, r.kept, r.titled_by_llm) == (0, 1, 0)
    assert active_stories(db)[0]["cluster_id"] == cid and len(gem.prompts) == 1

    # A day later the trends are no longer active: the story is retired.
    r = update_stories(db, FakeEmbedder(), llm, wm, NOW + timedelta(days=2))
    assert (r.candidates, r.retired, r.active) == (0, 1, 0)
    assert db.execute("SELECT status FROM clusters").fetchone()[0] == "retired"


def test_llm_can_reject_a_cluster_and_fallback_titles_work(db):
    from wikipulse.ai.llm import LoggedLLM
    from wikipulse.ai.stories import active_stories, update_stories

    add_trend(db, 11, "Storm Zed")
    add_trend(db, 12, "Storm Zed in Florida")
    llm = LoggedLLM(FakeGemini(related=False), db)
    r = update_stories(db, FakeEmbedder(), llm, clients([]), NOW)
    assert (r.groups, r.rejected_by_llm, r.active) == (1, 1, 0)

    r = update_stories(db, FakeEmbedder(), None, clients([]), NOW)  # no API key
    s = active_stories(db)
    assert r.active == 1 and s[0]["title_source"] == "automatic"
    assert s[0]["title"].endswith("and 1 related page")
    # A third page joins: the fallback title follows the members.
    add_trend(db, 14, "Storm Zed damage")
    update_stories(db, FakeEmbedder(), None, clients([]), NOW)
    assert active_stories(db)[0]["title"].endswith("and 2 related pages")


def test_llm_outliers_are_dropped_and_stay_out(db):
    from wikipulse.ai.llm import LoggedLLM
    from wikipulse.ai.stories import active_stories, update_stories

    add_trend(db, 11, "Storm Zed")
    add_trend(db, 12, "Storm Zed in Florida")
    odd = add_trend(db, 13, "Storm Zed (band)")  # close in embedding space, other topic
    gem = FakeGemini(outliers=[3])
    llm = LoggedLLM(gem, db)
    r = update_stories(db, FakeEmbedder(), llm, clients([]), NOW)
    assert (r.groups, r.outliers_removed, r.active) == (1, 1, 1)
    pages = {p["page_title"] for p in active_stories(db)[0]["pages"]}
    assert pages == {"Storm Zed", "Storm Zed in Florida"}
    # Next run: no new LLM call, and the outlier is still kept out.
    r = update_stories(db, FakeEmbedder(), llm, clients([]), NOW)
    assert (r.kept, r.outliers_removed, len(gem.prompts)) == (1, 1, 1)
    assert db.execute("SELECT cluster_id FROM trends WHERE trend_id = %s", (odd,)).fetchone() == (
        None,
    )


def test_radar_rebuild_clears_derived_ai_tables(db):
    from wikipulse.ai.stories import update_stories
    from wikipulse.radar.store import reset

    add_trend(db, 11, "Storm Zed")
    add_trend(db, 12, "Storm Zed in Florida")
    update_stories(db, FakeEmbedder(), None, clients([]), NOW)
    reset(db)
    assert db.execute("SELECT count(*) FROM clusters").fetchone()[0] == 0
