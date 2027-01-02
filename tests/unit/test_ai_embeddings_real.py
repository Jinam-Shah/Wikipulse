"""Story clustering with the real all-MiniLM-L6-v2 model (downloads ~90 MB once).
Run with: pip install -e ".[ai]" && pytest -m ai"""

from __future__ import annotations

import pytest

from wikipulse.ai.stories import Candidate, cluster

pytestmark = pytest.mark.ai

PAGES = [
    ("2026 Chilean presidential election", "Election held in Chile"),
    ("José Antonio Kast", "Chilean politician"),
    ("Jeannette Jara", "Chilean politician"),
    ("Hurricane Melissa", "Category 5 Atlantic hurricane in 2025"),
    ("Effects of Hurricane Melissa in Jamaica", "Impact of the storm"),
    ("Taylor Swift", "American singer-songwriter"),
    ("The Life of a Showgirl", "2025 studio album by Taylor Swift"),
    ("Rob Reiner", "American actor and director"),
    ("Ancient Egypt", "Civilization of ancient North Africa"),
    ("Python (programming language)", "General-purpose programming language"),
]


@pytest.fixture(scope="module")
def embedder():
    pytest.importorskip("sentence_transformers")
    from wikipulse.ai.stories import SentenceTransformerEmbedder

    return SentenceTransformerEmbedder()


def test_real_model_groups_stories_and_leaves_unrelated_pages_alone(embedder):
    cands = [Candidate(i, "enwiki", i, t, d, None, 5.0) for i, (t, d) in enumerate(PAGES)]
    emb = embedder.encode([c.text() for c in cands])
    assert emb.shape == (len(PAGES), 384)
    groups = {frozenset(PAGES[i][0] for i in g.members) for g in cluster(emb)}
    assert frozenset({"Hurricane Melissa", "Effects of Hurricane Melissa in Jamaica"}) in groups
    assert frozenset({"Taylor Swift", "The Life of a Showgirl"}) in groups
    assert any({"José Antonio Kast", "Jeannette Jara"} <= g for g in groups)
    grouped = set().union(*groups)
    assert not grouped & {"Ancient Egypt", "Python (programming language)", "Rob Reiner"}
