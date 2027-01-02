"""The API against real Postgres (Wikimedia mocked): endpoints, errors, rate limits,
API keys, and the signed-in user endpoints."""

from __future__ import annotations

import dataclasses
import json
from datetime import timedelta

import httpx
import pytest

from scenarios import LONG_AGO, T0, edit

pytestmark = pytest.mark.integration
psycopg = pytest.importorskip("psycopg")
TOKEN = "test-service-token"
SERVICE = {"Authorization": f"Bearer {TOKEN}"}


def wikimedia():
    from wikipulse.wikimedia.http import WikimediaClient

    def handler(req: httpx.Request):
        if "/page/summary/" in req.url.path:
            body = {"description": "A test page", "extract": "Page 1 is a page."}
            return httpx.Response(200, json=body)
        added = ('<td class="diff-marker" data-marker="+"></td><td class="diff-addedline">'
                 "<div>A new sentence was added.</div></td>")  # fmt: skip
        return httpx.Response(200, json={"compare": {"body": f"<tr><td></td>{added}</tr>"}})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    return WikimediaClient("WikiPulse-test/0", http, sleep=lambda s: None)


def seed(conn):
    from wikipulse.processor.store import PostgresStore

    events = [edit(i, page=1, secs=60 * i, user=f"U{i}") for i in range(1, 7)]
    events += [edit(10 + i, page=2, secs=30 * i, user="W") for i in range(3)]
    PostgresStore(conn).write_batch(events, LONG_AGO)
    conn.execute(
        "UPDATE edits SET risk_score = 0.9, model_version = 'm1' WHERE revision_id = 10003"
    )
    conn.execute(
        "UPDATE edits SET risk_score = 0.1, model_version = 'm1' WHERE revision_id = 10004"
    )
    conn.execute("INSERT INTO model_runs (version, metrics, threshold, is_current) "
                 "VALUES ('m1', '{}', 0.5, true)")  # fmt: skip
    trend = conn.execute(
        "INSERT INTO trends (wiki, page_id, page_title, status, started_at, peak_at, "
        "last_active_window, peak_zscore, peak_edits, distinct_editors, total_edits, "
        "views_status) VALUES ('enwiki', 1, 'Page 1', 'open', %s, %s, %s, 8.5, 6, 5, 6, "
        "'confirmed') RETURNING trend_id",
        (T0, T0, T0),
    ).fetchone()[0]
    conn.execute("INSERT INTO trend_windows VALUES (%s, %s, 6, 5, 8.5)", (trend, T0))
    conn.execute(
        "INSERT INTO trend_explanations (trend_id, text, verdict, sources, model, prompt_version,"
        " trend_total_edits, trend_peak_zscore) VALUES (%s, 'Editors are updating it.', "
        "'explained', %s, 'fake', 'v1', 6, 8.5)",
        (trend, json.dumps([{"id": "S1", "kind": "page_summary", "title": "Summary",
                             "url": "https://en.wikipedia.org/wiki/Page_1", "excerpt": "x"}])),
    )  # fmt: skip
    cid = conn.execute(
        "INSERT INTO clusters (title, title_source, member_count, cohesion) "
        "VALUES ('A test story', 'fake', 1, 0.8) RETURNING cluster_id"
    ).fetchone()[0]
    conn.execute("INSERT INTO cluster_members VALUES (%s, %s, 'enwiki', 1, 'Page 1', 0.8)",
                 (cid, trend))  # fmt: skip
    conn.execute("UPDATE trends SET cluster_id = %s WHERE trend_id = %s", (cid, trend))
    conn.execute(
        "INSERT INTO edit_wars (wiki, page_id, page_title, status, started_at, last_revert_at, "
        "revert_count, editors_involved, reverting_editors, mutual_pairs, "
        "max_reverts_one_editor_24h, reverted_bytes, score) VALUES ('enwiki', 1, 'Page 1', "
        "'active', %s, %s, 4, 2, 2, 1, 2, 800, 72.44)",
        (T0, T0 + timedelta(minutes=5)),
    )
    conn.execute("DELETE FROM wiki_metrics_1min")  # replace what the processor computed
    conn.execute(
        "INSERT INTO wiki_metrics_1min (wiki, window_start, edits, new_pages, bot_edits, "
        "anon_edits, reverts, distinct_pages, distinct_editors, bytes_delta) VALUES "
        "('enwiki', %s, 10, 1, 4, 2, 1, 5, 6, 100), ('enwiki', %s, 20, 0, 6, 2, 0, 9, 9, 50), "
        "('enwiki', %s, 99, 0, 0, 0, 0, 1, 1, 0)",
        (T0, T0 + timedelta(minutes=1), T0 + timedelta(minutes=2)),
    )
    conn.execute("INSERT INTO users (name, email) VALUES ('Ada', 'ada@example.com')")
    return trend, cid


@pytest.fixture
def api(fresh_db_url):
    from fastapi.testclient import TestClient

    from wikipulse.api.app import create_app
    from wikipulse.config import load_settings

    with psycopg.connect(fresh_db_url, autocommit=True) as conn:
        ids = seed(conn)
    settings = dataclasses.replace(load_settings(), database_url=fresh_db_url,
                                   api_service_token=TOKEN, api_anon_limit=1000)  # fmt: skip
    app = create_app(settings, wikimedia=wikimedia())
    with TestClient(app) as client:
        client.ids = ids
        client.db_url = fresh_db_url
        yield client


def test_health_and_live_stats(api):
    h = api.get("/healthz").json()
    assert h["status"] == "ok" and h["database"] and h["stream_head"]
    s = api.get("/v1/stats/live", params={"minutes": 60}).json()
    # The newest minute (still filling) is left out: 10 + 20 edits over 2 minutes.
    assert (s["minutes"], s["edits_per_minute"], s["bot_share"]) == (2, 15.0, 0.3333)
    assert s["attribution"].startswith("Data from Wikipedia")


def test_trends_list_detail_and_filters(api):
    trend, cid = api.ids
    t = api.get("/v1/trends").json()["trends"]
    assert [x["trend_id"] for x in t] == [trend]
    assert t[0]["story"] == {"cluster_id": cid, "title": "A test story"}
    assert t[0]["explanation"] == {"text": "Editors are updating it.", "verdict": "explained",
                                   "label": "AI-generated from Wikipedia sources"}  # fmt: skip
    assert t[0]["page_url"] == "https://en.wikipedia.org/wiki/Page_1"
    assert api.get("/v1/trends", params={"status": "ended"}).json()["trends"] == []
    d = api.get(f"/v1/trends/{trend}").json()
    assert d["explanation"]["sources"][0]["url"].endswith("Page_1")
    assert [w["edits"] for w in d["windows"]] == [6]
    assert api.get("/v1/trends/999").status_code == 404
    assert api.get("/v1/trends", params={"limit": 0}).status_code == 422


def test_stories_wars_and_high_risk(api):
    trend, cid = api.ids
    s = api.get("/v1/stories").json()["stories"]
    assert s[0]["title"] == "A test story" and s[0]["title_source"] == "AI-generated"
    assert s[0]["pages"][0]["explanation"]["text"] == "Editors are updating it."
    assert api.get(f"/v1/stories/{cid}").json()["cluster_id"] == cid
    assert api.get("/v1/stories/999").status_code == 404

    wars = api.get("/v1/edit-wars").json()["wars"]
    assert len(wars) == 1 and wars[0]["score"] == 72.4
    assert api.get("/v1/edit-wars", params={"min_score": 80}).json()["wars"] == []
    detail = api.get(f"/v1/edit-wars/{wars[0]['war_id']}").json()
    assert detail["note"].startswith("Describes edit patterns") and "timeline" in detail

    risky = api.get("/v1/edits/high-risk").json()
    assert risky["threshold"] == 0.5 and [e["revision_id"] for e in risky["edits"]] == [10003]
    assert risky["edits"][0]["diff_url"].endswith("diff=10003")
    assert "not an accusation" in risky["label"]
    assert "user_name" not in risky["edits"][0]  # scores are never shown next to a person


def test_page_view_what_changed_and_widget(api):
    p = api.get("/v1/pages/enwiki/Page_1").json()
    assert p["page_title"] == "Page 1" and p["description"] == "A test page"
    assert p["edits_24h"] == 6 and len(p["recent_edits"]) == 6 and len(p["trends"]) == 1
    assert len(p["edit_wars"]) == 1
    assert api.get("/v1/pages/enwiki/Nope").status_code == 404
    assert api.get("/v1/pages/en.wikipedia/Page_1").status_code == 422

    wc = api.get("/v1/pages/enwiki/Page_1/what-changed", params={"hours": 24}).json()
    assert wc["edits"] == 6 and "added" in wc["summary"] and wc["cached"] is False
    assert api.get("/v1/pages/enwiki/Page_1/what-changed").json()["cached"] is True

    w = api.get("/v1/widget/trending")
    assert w.headers["cache-control"] == "public, max-age=60"
    assert w.json()["items"][0]["explanation"] == "Editors are updating it."
    cors = api.get("/v1/widget/trending", headers={"Origin": "https://example.org"})
    assert cors.headers["access-control-allow-origin"] == "*"


def test_anonymous_rate_limit_and_api_keys(api):
    from wikipulse.api import keys

    api.app.state.settings = dataclasses.replace(api.app.state.settings, api_anon_limit=3)
    codes = [api.get("/v1/stories").status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    r = api.get("/v1/stories")
    assert r.headers["retry-after"] == "20" and r.headers["x-ratelimit-remaining"] == "0"

    with psycopg.connect(api.db_url, autocommit=True) as conn:
        key, key_id = keys.create_key(conn, "test", rate_limit_per_minute=100)
    ok = api.get("/v1/stories", headers={"X-API-Key": key})
    assert ok.status_code == 200 and ok.headers["x-ratelimit-limit"] == "100"
    assert api.get("/v1/stories", headers={"X-API-Key": key + "x"}).status_code == 401
    with psycopg.connect(api.db_url, autocommit=True) as conn:
        assert keys.revoke(conn, key_id)
        assert conn.execute("SELECT last_used_at IS NOT NULL FROM api_keys").fetchone()[0]
    assert api.get("/v1/stories", headers={"X-API-Key": key}).status_code == 401


def test_me_requires_the_service_token(api):
    assert api.get("/v1/me", headers={"X-User-Id": "1"}).status_code == 401
    bad = {"Authorization": "Bearer wrong", "X-User-Id": "1"}
    assert api.get("/v1/me", headers=bad).status_code == 401
    assert api.get("/v1/me", headers=SERVICE).status_code == 400  # no user id
    assert api.get("/v1/me", headers={**SERVICE, "X-User-Id": "99"}).status_code == 404


def test_watchlist_preferences_keys_export_and_delete(api):
    h = {**SERVICE, "X-User-Id": "1"}
    assert api.get("/v1/me", headers=h).json()["name"] == "Ada"

    item = api.post("/v1/me/watchlist", headers=h, json={"type": "page", "value": "Page_1"})
    assert item.status_code == 201 and item.json()["value"] == "Page 1"
    again = api.post("/v1/me/watchlist", headers=h, json={"type": "page", "value": "page 1"})
    assert again.status_code == 409  # case-insensitive duplicate
    api.post("/v1/me/watchlist", headers=h, json={"type": "keyword", "value": "storm"})
    watched = api.get("/v1/me/watchlist", headers=h).json()
    assert [w["type"] for w in watched] == ["page", "keyword"]
    assert api.delete(f"/v1/me/watchlist/{item.json()['item_id']}", headers=h).status_code == 204
    assert api.delete("/v1/me/watchlist/999", headers=h).status_code == 404

    assert api.get("/v1/me/preferences", headers=h).json()["time_zone"] == "UTC"  # defaults
    prefs = {"sensitivity": "notable", "time_zone": "Asia/Kolkata", "max_alerts_per_hour": 3}
    assert api.put("/v1/me/preferences", headers=h, json=prefs).status_code == 200
    assert api.get("/v1/me/preferences", headers=h).json()["time_zone"] == "Asia/Kolkata"
    assert api.put("/v1/me/preferences", headers=h,
                   json={"time_zone": "Nowhere/City"}).status_code == 422  # fmt: skip

    new = api.post("/v1/me/api-keys", headers=h, json={"name": "my site"}).json()
    assert new["key"].startswith("wp_") and new["prefix"] == new["key"][:10]
    assert api.get("/v1/stories", headers={"X-API-Key": new["key"]}).status_code == 200
    listed = api.get("/v1/me/api-keys", headers=h).json()
    assert [k["name"] for k in listed] == ["my site"] and "key" not in listed[0]

    export = api.get("/v1/me/export", headers=h).json()
    assert export["user"]["email"] == "ada@example.com"
    assert len(export["watchlist"]) == 1 and export["preferences"]["sensitivity"] == "notable"

    assert api.delete("/v1/me", headers=h).status_code == 204
    with psycopg.connect(api.db_url) as conn:
        left = conn.execute("SELECT (SELECT count(*) FROM watchlist_items), "
                            "(SELECT count(*) FROM api_keys), (SELECT count(*) FROM preferences)"
                            ).fetchone()  # fmt: skip
    assert left == (0, 0, 0)  # everything went with the account
    assert api.get("/v1/stories", headers={"X-API-Key": new["key"]}).status_code == 401
