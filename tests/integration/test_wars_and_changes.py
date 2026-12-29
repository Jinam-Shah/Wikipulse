"""Edit War Detector and What Changed against real Postgres (Wikimedia API mocked)."""

from __future__ import annotations

from datetime import timedelta

import httpx
import pytest

from scenarios import LONG_AGO, T0, edit

pytestmark = pytest.mark.integration
psycopg = pytest.importorskip("psycopg")


def page_history():
    """Page 1: Alice and Bob revert each other 4 times. Page 2: patrollers revert two
    one-off vandal edits (not a war). Page 3: ordinary edits."""
    ev, i = [], 0

    def add(**kw):
        nonlocal i
        i += 1
        ev.append(edit(i, **kw))

    add(page=1, secs=0, user="Carol", sha1="S0")
    for k in range(5):  # Alice adds (S1), Bob removes (S0), back and forth
        user, sha = ("Alice", "S1") if k % 2 == 0 else ("Bob", "S0")
        adds = sha == "S1"
        add(page=1, secs=600 * (k + 1), user=user, sha1=sha,
            size_old=1000 if adds else 1400, size_new=1400 if adds else 1000)  # fmt: skip
    add(page=2, secs=0, user="Dana", sha1="P0")
    add(page=2, secs=100, user="~v1", temp=True, sha1="PV1")
    add(page=2, secs=160, user="Patroller", sha1="P0")
    add(page=2, secs=900, user="~v2", temp=True, sha1="PV2")
    add(page=2, secs=960, user="Patroller2", sha1="P0")
    for k in range(3):
        add(page=3, secs=k * 300, user=f"Writer{k}", sha1=f"W{k}")
    return ev


@pytest.fixture
def db(fresh_db_url):
    from wikipulse.processor.store import PostgresStore

    events = page_history()
    # Link parent hashes in order per page (the scenario helper doesn't set them).
    last = {}
    fixed = []
    for e in sorted(events, key=lambda e: e.revision_id):
        fixed.append(e.model_copy(update={"parent_rev_sha1": last.get(e.page_id)}))
        last[e.page_id] = e.rev_sha1
    PostgresStore(psycopg.connect(fresh_db_url, autocommit=True)).write_batch(fixed, LONG_AGO)
    conn = psycopg.connect(fresh_db_url, autocommit=True)
    yield conn
    conn.close()


def test_detects_the_war_and_only_the_war(db):
    from wikipulse.wars.store import detect, timeline

    r = detect(db)
    assert r.wars_upserted == 1
    row = db.execute(
        "SELECT page_id, status, revert_count, editors_involved, mutual_pairs, reverted_bytes "
        "FROM edit_wars"
    ).fetchone()
    assert row == (1, "active", 4, 2, 1, 1600)

    # Idempotent: running again adds nothing and changes nothing.
    detect(db)
    assert db.execute("SELECT count(*) FROM edit_wars").fetchone()[0] == 1

    start, end = db.execute("SELECT started_at, last_revert_at FROM edit_wars").fetchone()
    tl = timeline(db, "enwiki", 1, start, end)
    assert [(e["reverter"], e["reverted"]) for e in tl] == [
        ("Bob", ["Alice"]), ("Alice", ["Bob"]), ("Bob", ["Alice"]), ("Alice", ["Bob"])]  # fmt: skip
    assert tl[0]["diff_url"].startswith("https://en.wikipedia.org/w/index.php?diff=")


def test_war_ends_after_a_quiet_day(db):
    from wikipulse.processor.store import PostgresStore
    from wikipulse.wars.store import detect

    detect(db)
    later = edit(999, page=3, secs=3 * 86400, user="Writer9", sha1="W9")
    PostgresStore(db).write_batch([later], LONG_AGO)
    detect(db)
    status, ended = db.execute("SELECT status, ended_at FROM edit_wars").fetchone()
    assert status == "ended" and ended is not None


def test_what_changed_fetches_once_then_serves_from_cache(db):
    from wikipulse.changes.service import what_changed
    from wikipulse.wikimedia.http import WikimediaClient

    calls = []

    def handler(req):
        calls.append(req.url.params)
        ctx = '<td class="diff-marker"></td><td class="diff-context"><div>== Life ==</div></td>'
        added = (
            '<td class="diff-marker" data-marker="+"></td><td class="diff-addedline"><div>'
            "She won the award in 2026.&lt;ref&gt;x&lt;/ref&gt;</div></td>"
        )
        body = f'<tr>{ctx}{ctx}</tr><tr><td colspan="2" class="diff-empty"></td>{added}</tr>'

        return httpx.Response(200, json={"compare": {"body": body}})

    transport = httpx.Client(transport=httpx.MockTransport(handler))
    client = WikimediaClient("WikiPulse-test/0", transport, sleep=lambda s: None)
    now = T0 + timedelta(minutes=59)  # the window is (now - 1 h, now]
    first = what_changed(db, client, "enwiki", "Page 3", hours=1, now=now)
    assert first["cached"] is False and first["edits"] == 3 and first["editors"] == 3
    assert first["summary"] == (
        "3 edits by 3 editors in the last hour added 6 words and 1 reference in the 'Life' section."
    )
    # One diff from the first edit's parent revision to the last edit covers all 3 edits.
    assert calls[0]["action"] == "compare" and calls[0]["fromrev"] == "1999"
    assert first["links"]["diff"].endswith(f"&oldid={first['from_revision']}")
    assert first["attribution"].startswith("Text from Wikipedia")

    again = what_changed(db, client, "enwiki", "Page 3", hours=1, now=now)
    assert again["cached"] is True and again["summary"] == first["summary"]
    assert len(calls) == 1  # no second API call
    assert what_changed(db, client, "enwiki", "No Such Page", hours=1) is None
