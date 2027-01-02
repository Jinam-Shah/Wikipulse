"""Trend explanation building blocks: sources, prompt, reply validation, refresh rule."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from wikipulse.ai.explain import (
    SYSTEM,
    TrendFacts,
    build_prompt,
    build_sources,
    clean_comment,
    needs_refresh,
    validate,
)
from wikipulse.ai.llm import LLMError

T = datetime(2026, 12, 28, 18, 0, tzinfo=UTC)
FACTS = TrendFacts(7, "enwiki", 1, "Storm Zed", T, T + timedelta(hours=2), 64, 9, 11.4, 6.2)
CHANGE = {
    "edits": 64,
    "summary": "64 edits by 20 editors added 400 words.",
    "key_changes": [
        {"kind": "added", "text": "The storm made landfall on 28 December."},
        {"kind": "reworded", "before": "Category 2", "after": "Category 4"},
    ],
    "links": {"diff": "https://en.wikipedia.org/w/index.php?diff=2&oldid=1"},
}


def sources():
    return build_sources(
        "Storm Zed",
        "Tropical cyclone. Storm Zed is a tropical cyclone.",
        "https://en.wikipedia.org/wiki/Storm_Zed",
        ["/* Impact */ landfall", "/* Impact */ landfall", "update category", ""],
        "https://en.wikipedia.org/w/index.php?title=Storm_Zed&action=history",
        CHANGE,
    )


def test_clean_comment():
    assert clean_comment("/* Career */ fix date") == "Career: fix date"
    assert clean_comment("/* Career */") == "Career"
    assert clean_comment("  plain   text ") == "plain text"
    assert clean_comment("Cleaned up using [[WP:AutoEd|AutoEd]]") == "Cleaned up using AutoEd"


def test_clean_comment_never_passes_usernames_on():
    # Real automatic summaries from the 2026 Serbian presidential election trend.
    undo = (
        "Undid revision [[Special:Diff/1393583843|1393583843]] by "
        "[[Special:Contributions/Hilandar|Hilandar]] ([[User talk:Hilandar|talk]])"
    )
    assert clean_comment(undo) == "Undid revision 1393583843 by an editor"
    temp = (
        "[[WP:CVPI|Interceptor]]: Reverting disruptive content by "
        "[[Special:Contributions/~2026-66939-10|~2026-66939-10]]"
    )
    assert clean_comment(temp) == "Interceptor: Reverting disruptive content by an editor"
    assert clean_comment("Reverted edits by ~2026-12345-6 to last version") == (
        "Reverted edits by an editor to last version"
    )
    assert clean_comment("thanks [[User:Some One|Some One]]") == "thanks an editor"
    rollback = (
        "Reverted edits by [[Special:Contributions/X1|X1]] ([[User talk:X1|talk]]) "
        "to last version by Jane Doe"
    )
    assert clean_comment(rollback) == "Reverted edits by an editor to last version by an editor"
    # Plain-text names of the page's editors are scrubbed too (whole words only).
    assert clean_comment("per Talk with Alice Smith; see Alice's note", ["Alice Smith", "Al"]) == (
        "per Talk with an editor; see Alice's note"
    )
    assert clean_comment("Altered title. | Suggested by Bob99 | #UCB_Gadget") == (
        "Altered title. | Suggested by an editor | #UCB_Gadget"
    )


def test_sources_are_numbered_deduplicated_and_linked():
    s = sources()
    assert [x.id for x in s] == ["S1", "S2", "S3"]
    assert [x.kind for x in s] == ["page_summary", "edit_summaries", "diff"]
    assert s[1].excerpt == "- Impact: landfall\n- update category"  # deduplicated, no blanks
    assert "made landfall" in s[2].excerpt and "'Category 2' -> 'Category 4'" in s[2].excerpt
    assert s[2].url.endswith("oldid=1") and all(x.url for x in s)


def test_missing_material_shifts_ids():
    s = build_sources("P", "", None, ["only a comment"], None, None)
    assert [(x.id, x.kind) for x in s] == [("S1", "edit_summaries")]


def test_prompt_contains_facts_and_every_source_and_the_rules():
    p = build_prompt(FACTS, sources())
    assert "Page: Storm Zed (enwiki)" in p and "64 edits" in p and "6.2x" in p
    assert "[S1]" in p and "[S2]" in p and "[S3]" in p
    assert "ONLY" in SYSTEM and '"unclear"' in SYSTEM and "never name" in SYSTEM


def test_validate_keeps_cited_sources_only():
    e = validate({"explanation": " The storm  hit land. ", "verdict": "explained",
                  "sources": ["S1", "[s3]", "S9"]}, sources())  # fmt: skip
    assert e.text == "The storm hit land." and e.verdict == "explained"
    assert [s.id for s in e.sources] == ["S1", "S3"]


def test_source_ids_are_stripped_from_the_prose():
    # Real Gemini replies (2027-01-02) ended like this.
    real = [
        ("They updated it for the new year. [S2, S3]", "They updated it for the new year."),
        (
            "Editors are adding causes of death. Sources S2, S3",
            "Editors are adding causes of death.",
        ),
        ("He was killed in the strikes. Sources S1, S2, S3", "He was killed in the strikes."),
        ("The storm hit land (S1).", "The storm hit land."),
        ("Season 2 started; S1 and S3 agree.", "Season 2 started; S1 and S3 agree."),
    ]
    for raw, clean in real:
        assert validate({"explanation": raw}, sources()).text == clean


def test_validate_infers_unclear_and_defaults_to_all_sources():
    e = validate({"explanation": "Unclear from the edits; they fixed formatting."}, sources())
    assert e.verdict == "unclear" and len(e.sources) == 3
    with pytest.raises(LLMError):
        validate({"verdict": "explained"}, sources())


def test_refresh_only_when_the_trend_grows_significantly():
    assert needs_refresh(None, 5)  # never explained
    assert not needs_refresh(20, 39)  # under 2x
    assert needs_refresh(20, 40)  # doubled, +20
    assert not needs_refresh(6, 14)  # doubled but only +8 edits
    assert needs_refresh(6, 16)
