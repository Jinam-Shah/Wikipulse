"""Story clustering: agglomerative clustering, cohesion filter, matching, titles."""

from __future__ import annotations

import numpy as np

from wikipulse.ai.llm import LLMReply
from wikipulse.ai.stories import (
    Candidate,
    TitleReply,
    ai_title,
    cluster,
    fallback_title,
    jaccard,
    match,
    overlap,
    title_prompt,
)


def unit(v):
    v = np.asarray(v, dtype=float)
    return v / np.linalg.norm(v)


def noisy(base, n, rng, scale=0.15):
    return [unit(base + rng.normal(0, scale, size=len(base))) for _ in range(n)]


def test_finds_tight_groups_and_ignores_loners():
    rng = np.random.default_rng(0)
    dims = 16
    a, b = np.zeros(dims), np.zeros(dims)
    a[0], b[1] = 1.0, 1.0
    # Loners each point their own way (unrelated to the stories and to each other).
    loners = [np.eye(dims)[k] for k in range(2, 7)]
    emb = np.array(noisy(a, 4, rng) + noisy(b, 3, rng) + loners)
    groups = cluster(emb)
    found = sorted(sorted(g.members) for g in groups)
    assert found == [[0, 1, 2, 3], [4, 5, 6]]
    assert all(g.cohesion > 0.6 for g in groups)
    assert all(len(g.similarities) == len(g.members) for g in groups)


def test_a_single_story_is_found_when_it_is_the_only_one():
    rng = np.random.default_rng(2)
    emb = np.array(noisy(unit([1.0, 0, 0, 0]), 3, rng, 0.05))
    assert [sorted(g.members) for g in cluster(emb)] == [[0, 1, 2]]


def test_a_loose_pair_is_not_a_story():
    # Two unrelated pages (cosine ~0.15) would look close to their own centroid (~0.76);
    # pairwise cohesion rejects them.
    x = unit([1.0, 0.0, 0.0])
    y = unit([0.15, np.sqrt(1 - 0.15**2), 0.0])
    assert cluster(np.array([x, y])) == []
    assert cluster(np.array([x])) == []


def test_straggler_is_dropped_but_the_core_stays():
    rng = np.random.default_rng(1)
    core = noisy(unit([1.0, 0, 0, 0, 0, 0]), 3, rng, 0.05)
    straggler = unit([0.3, 1.0, 0, 0, 0, 0])  # cosine ~0.29 with the core
    groups = cluster(np.array(core + [straggler]), min_cluster_size=2)
    assert [sorted(g.members) for g in groups] == [[0, 1, 2]]


def test_matching_keeps_ids_by_overlap():
    existing = {10: {1, 2, 3}, 11: {7, 8}}
    new = [{1, 2, 3, 4}, {9, 5}, {7, 8}]
    assert match(new, existing) == {0: 10, 1: None, 2: 11}
    assert jaccard({1, 2}, {2, 3}) == 1 / 3
    assert overlap({1, 2, 3}, {1, 2, 3, 4, 5, 6, 7}) == 1.0
    # Each existing cluster can be claimed once, by the best overlap (then Jaccard).
    assert match([{1, 2}, {1, 2, 3}], {10: {1, 2, 3}}) == {0: None, 1: 10}


def test_a_story_survives_its_older_pages_ageing_out():
    # Real case (2026-12-29): 7 NFL season pages, then only the 3 newest still trending.
    # Jaccard is 3/7 = 0.43, but it is plainly the same story.
    assert match([{5, 6, 7}], {10: {1, 2, 3, 4, 5, 6, 7}}) == {0: 10}
    assert match([{5, 8, 9}], {10: {1, 2, 3, 4, 5, 6, 7}}) == {0: None}


def cand(i, title, desc=None, z=5.0):
    return Candidate(i, "enwiki", i, title, desc, None, z)


def test_candidate_text_and_fallback_title():
    c = Candidate(1, "enwiki", 1, "Storm Zed", "Tropical cyclone", "First. Second. Third.", 9)
    assert c.text() == "Storm Zed. Tropical cyclone. First. Second."
    members = [cand(1, "A", z=3), cand(2, "Storm Zed", z=9), cand(3, "B", z=4)]
    assert fallback_title(members) == "Storm Zed and 2 related pages"
    assert fallback_title(members[:2]) == "Storm Zed and 1 related page"


class FakeLLM:
    model = "fake-llm"

    def __init__(self, data):
        self.data = data
        self.prompts = []

    def generate_json(self, system, prompt, *, purpose, temperature=0.2):
        self.prompts.append((purpose, prompt))
        return LLMReply(self.data, self.model)


def test_ai_title_cleans_the_headline_and_reports_unrelated():
    llm = FakeLLM({"title": ' "Storm Zed hits the coast." ', "related": True})
    members = [cand(1, "Storm Zed", "Tropical cyclone"), cand(2, "Coastal town")]
    assert ai_title(llm, members) == TitleReply("Storm Zed hits the coast", True, [], "fake-llm")
    purpose, prompt = llm.prompts[0]
    assert purpose == "cluster_title" and "1. Storm Zed (Tropical cyclone)" in prompt
    assert ai_title(FakeLLM({"title": "", "related": False}), members) == TitleReply(
        None, False, [], "fake-llm"
    )


def test_title_prompt_includes_the_first_lead_sentence():
    extract = "Ali Bagheri Kani was killed on 2 January 2027. He was a diplomat."
    lead = Candidate(3, "enwiki", 3, "Ali Bagheri Kani", "Iranian diplomat", extract, 5.0)
    prompt = title_prompt([lead, cand(4, "Saeed Jalili")])
    assert prompt == (
        "Trending pages:\n1. Ali Bagheri Kani (Iranian diplomat)\n"
        "   Ali Bagheri Kani was killed on 2 January 2027.\n2. Saeed Jalili"
    )


def test_ai_title_outliers_are_validated_page_numbers():
    members = [cand(1, "2026 Buffalo Bills season"), cand(2, "2026 Denver Broncos season"),
               cand(3, "2026-27 Liverpool F.C. season")]  # fmt: skip
    llm = FakeLLM({"title": "NFL week 17", "related": True, "outliers": [3, "3", 9, "x", 0]})
    assert ai_title(llm, members).outliers == [2]
