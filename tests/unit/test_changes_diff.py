"""What Changed: diff parsing (MediaWiki table format), wikitext cleanup, summary, client."""

from __future__ import annotations

import httpx
import pytest

from wikipulse.changes.diff import parse_diff, plain, sentences, summarize
from wikipulse.wikimedia.http import WikimediaClient, WikimediaUnavailable


def row(left_cls, left, right_cls, right, marker_l="", marker_r=""):
    def cell(cls, text, marker):
        if cls == "diff-empty":
            return '<td colspan="2" class="diff-empty diff-side-x"></td>'
        return (f'<td class="diff-marker" data-marker="{marker}"></td>'
                f'<td class="{cls} diff-side-x"><div>{text}</div></td>')  # fmt: skip

    return f"<tr>{cell(left_cls, left, marker_l)}{cell(right_cls, right, marker_r)}</tr>"


# Same structure as a real `action=compare` body (checked against enwiki on 2026-12-29).
BODY = "\n".join([
    '<tr><td colspan="2" class="diff-lineno">Line 10:</td><td colspan="2" class="diff-lineno">Line 10:</td></tr>',
    row("diff-context", "== Death ==", "diff-context", "== Death =="),
    row("diff-deletedline",
        'He lived in <del class="diffchange diffchange-inline">Paris</del>. He was a painter.',
        "diff-addedline",
        'He lived in <ins class="diffchange diffchange-inline">Lyon</ins>. He was a painter.',
        "−", "+"),
    row("diff-empty", "", "diff-addedline",
        "He died on 28 December 2026 in [[Lyon]].&lt;ref&gt;{{cite news|title=X}}&lt;/ref&gt;", "", "+"),
    row("diff-deletedline", "'''Unsourced''' rumour about his [[cat|pets]].", "diff-empty", "", "−"),
    row("diff-context", "Unchanged line.", "diff-context", "Unchanged line."),
])  # fmt: skip


def test_parse_diff_classifies_rows():
    kinds = [r.kind for r in parse_diff(BODY)]
    assert kinds == ["context", "changed", "added", "removed", "context"]
    changed = parse_diff(BODY)[1]
    assert changed.old.startswith("He lived in Paris") and changed.new.startswith(
        "He lived in Lyon"
    )


def test_plain_strips_wiki_markup_and_references():
    assert plain("'''Bold''' [[Paris|the city]] and [[Lyon]]<ref>x</ref>{{citation needed}}") == (
        "Bold the city and Lyon"
    )
    assert plain("* [[File:A.jpg|thumb]] [https://example.org Example site]") == "Example site"
    assert sentences("One. Two! Three?") == ["One.", "Two!", "Three?"]


def test_summary_counts_words_refs_sections_and_rewording():
    s = summarize(parse_diff(BODY), edits=3, editors=2, period="in the last hour")
    assert s.refs_added == 1 and s.refs_removed == 0
    assert s.links_added == 1 and s.links_removed == 1
    assert s.sections == ["Death"]
    assert s.summary.startswith("3 edits by 2 editors in the last hour added ")
    assert "1 reference" in s.summary and "'Death' section" in s.summary
    reworded = [k for k in s.key_changes if k["kind"] == "reworded"]
    assert reworded == [{"kind": "reworded", "before": "He lived in Paris.",
                         "after": "He lived in Lyon."}]  # fmt: skip
    assert any(k["kind"] == "removed" and "Unsourced rumour" in k["text"] for k in s.key_changes)


def test_markup_only_change_is_described_honestly():
    body = row("diff-deletedline", "[[Lyon]]", "diff-addedline", "[[Lyon|Lyon]]", "−", "+")
    s = summarize(parse_diff(body), edits=1, editors=1, period="in the last hour")
    assert "formatting or markup changes only" in s.summary


def make_client(handler):
    sleeps: list[float] = []
    c = WikimediaClient("WikiPulse-test/0", httpx.Client(transport=httpx.MockTransport(handler)),
                        sleep=sleeps.append, clock=lambda: 0.0, max_retries=2)  # fmt: skip
    return c, sleeps


def test_client_waits_out_429_then_succeeds():
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "14"})
        assert req.headers["User-Agent"] == "WikiPulse-test/0"
        return httpx.Response(200, json={"ok": True})

    c, sleeps = make_client(handler)
    assert c.get_json("https://en.wikipedia.org/w/api.php") == {"ok": True}
    assert 14.0 in sleeps


def test_client_gives_up_eventually():
    c, _ = make_client(lambda req: httpx.Response(503))
    with pytest.raises(WikimediaUnavailable):
        c.get_json("https://en.wikipedia.org/w/api.php")


def test_no_net_change_is_reported_as_cancelled_out_with_revert_count():
    body = row("diff-context", "Same.", "diff-context", "Same.")
    s = summarize(parse_diff(body), edits=8, editors=2, period="in the last 12 hours", reverts=6)
    assert s.summary == (
        "8 edits by 2 editors in the last 12 hours left the page exactly as it was: "
        "the edits cancelled each other out. 6 of the 8 edits were reverts."
    )


def test_cells_without_a_class_do_not_crash_the_parser():
    body = '<tr><td></td><td class="diff-addedline"><div>New text.</div></td></tr>'
    assert [r.kind for r in parse_diff(body)] == ["added"]


def test_period_wording_is_rounded():
    from wikipulse.changes.service import _period

    assert _period(1) == "in the last hour"
    assert _period(48) == "in the last 2 days"
    assert _period(3.91667) == "in the last 3.9 hours"
