"""Story Clusters (spec D8): group trending pages that are about the same story.

1. Take the trends active in the last 24 hours (event time).
2. Embed "title. short description. first lines of the lead" with the free local model
   sentence-transformers/all-MiniLM-L6-v2 (384-dim, unit-normalised).
3. Cluster with average-linkage agglomerative clustering on cosine distance (HDBSCAN
   was tried first; see D-044), then keep only cohesive groups: every member similar
   to the rest and a high mean pairwise similarity.
4. Match each group to the active clusters by member overlap so a story keeps its id
   and title as pages join and age out, and retire clusters that disappeared.
5. Ask the LLM for a short neutral headline, and to confirm the pages really share a
   story (a check on top of the embedding similarity), naming any outlier pages to drop. Without an LLM key, or when the
   budget is used up, a plain fallback title is used and retried later.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

import numpy as np
import psycopg

from wikipulse.ai.llm import BudgetExceeded, LLMError
from wikipulse.ai.summaries import get_summary

log = logging.getLogger(__name__)

WINDOW = timedelta(hours=24)
MIN_CLUSTER_SIZE = 2
# Pairwise cosine similarity, not similarity to the centroid: for a pair of pages the
# centroid sits between them, so even unrelated pages (cosine 0.15) score ~0.76 against it.
MEMBER_MIN_SIM = 0.35  # a member's mean cosine similarity to the other members
MIN_COHESION = 0.40  # mean pairwise cosine similarity within the cluster
# A new group continues an existing story when they share at least half of the smaller
# one's pages (overlap coefficient), so a story survives its older pages ageing out.
SAME_STORY_OVERLAP = 0.5
RETITLE_BELOW = 0.67  # retitle a kept cluster when its membership changed this much


class Embedder(Protocol):
    def encode(self, texts: Sequence[str]) -> np.ndarray:
        """Unit-normalised embeddings, one row per text."""
        ...


class SentenceTransformerEmbedder:
    """all-MiniLM-L6-v2 on CPU. The model (~90 MB) is downloaded once from Hugging Face."""

    def __init__(self, model_name: str = "sentence-transformers/all-MiniLM-L6-v2"):
        from sentence_transformers import SentenceTransformer  # heavy import, only when used

        self.model = SentenceTransformer(model_name, device="cpu")
        self.name = model_name

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        return np.asarray(self.model.encode(list(texts), normalize_embeddings=True, batch_size=32))


@dataclass(frozen=True)
class Candidate:
    trend_id: int
    wiki: str
    page_id: int
    page_title: str
    description: str | None
    extract: str | None
    peak_zscore: float

    def text(self) -> str:
        lead = " ".join(re.split(r"(?<=[.!?])\s+", self.extract or "")[:2])
        return ". ".join(p for p in (self.page_title, self.description, lead) if p)[:600]


@dataclass(frozen=True)
class Group:
    members: list[int]  # indexes into the candidate list
    similarities: list[float]  # each member's mean cosine similarity to the others
    cohesion: float  # mean pairwise cosine similarity


def cluster(emb: np.ndarray, *, min_cluster_size: int = MIN_CLUSTER_SIZE,
            member_min_sim: float = MEMBER_MIN_SIM,
            min_cohesion: float = MIN_COHESION) -> list[Group]:  # fmt: skip
    """Average-linkage agglomerative clustering on cosine distance, cut where the mean
    pairwise similarity between two groups falls below `min_cohesion`, then a per-member
    filter. (HDBSCAN was tried first; on the tens of trends we cluster it labelled whole
    obvious stories as noise. See docs/DECISIONS.md D-044.)"""
    if len(emb) < min_cluster_size:
        return []
    from sklearn.cluster import AgglomerativeClustering

    labels = AgglomerativeClustering(
        n_clusters=None, metric="cosine", linkage="average",
        distance_threshold=1.0 - min_cohesion,
    ).fit_predict(emb)  # fmt: skip
    groups = []
    for label in sorted(set(labels) - {-1}):
        idx = [int(i) for i in np.flatnonzero(labels == label)]
        # Drop the least similar member until everyone is close enough to the rest.
        while len(idx) >= min_cluster_size:
            sim = emb[idx] @ emb[idx].T
            to_others = (sim.sum(axis=1) - 1.0) / (len(idx) - 1)
            worst = int(np.argmin(to_others))
            if to_others[worst] >= member_min_sim:
                break
            idx.pop(worst)
        if len(idx) < min_cluster_size:
            continue
        n = len(idx)
        cohesion = float((sim.sum() - n) / (n * (n - 1)))
        if cohesion >= min_cohesion:
            groups.append(Group(idx, [float(x) for x in to_others], cohesion))
    return groups


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


def overlap(a: set, b: set) -> float:
    """Overlap coefficient: |A & B| / min(|A|, |B|) (1.0 when one contains the other)."""
    return len(a & b) / min(len(a), len(b)) if a and b else 0.0


def match(new: list[set[int]], existing: dict[int, set[int]]) -> dict[int, int | None]:
    """Greedy best-overlap matching: new group index -> existing cluster id (or None).
    Ranked by overlap coefficient, then Jaccard; each existing cluster is claimed once."""
    pairs = sorted(
        ((overlap(g, members), jaccard(g, members), i, cid) for i, g in enumerate(new)
         for cid, members in existing.items()),
        reverse=True,
    )  # fmt: skip
    out: dict[int, int | None] = dict.fromkeys(range(len(new)))
    used: set[int] = set()
    for score, _, i, cid in pairs:
        if score < SAME_STORY_OVERLAP:
            break
        if out[i] is None and cid not in used:
            out[i] = cid
            used.add(cid)
    return out


def fallback_title(members: list[Candidate]) -> str:
    top = max(members, key=lambda m: m.peak_zscore)
    others = len(members) - 1
    return f"{top.page_title} and {others} related page{'s' if others != 1 else ''}"


TITLE_SYSTEM = """You name news stories from groups of Wikipedia pages that are trending at the same time.
Rules:
- Use ONLY the page titles, descriptions and lead sentences given. No outside knowledge, no guessing at events.
- If the pages clearly share one story, give a short neutral headline of at most 8 words naming the event they share (what happened, if the lead sentences say), not just the category of pages. No trailing period. Set "related" to true.
- If most pages share a story but a few clearly belong to a different topic, list those page numbers in "outliers" and name the story the rest share.
- If they do not clearly share a story, set "related" to false and "title" to "".
Reply with JSON only: {"title": "...", "related": true or false, "outliers": [page numbers]}"""


def title_prompt(members: list[Candidate]) -> str:
    lines = []
    for n, m in enumerate(members, 1):
        line = f"{n}. {m.page_title}" + (f" ({m.description})" if m.description else "")
        lead = re.split(r"(?<=[.!?])\s+", (m.extract or "").strip())[0][:300]
        lines.append(line + (f"\n   {lead}" if lead else ""))
    return "Trending pages:\n" + "\n".join(lines)


@dataclass(frozen=True)
class TitleReply:
    title: str | None
    related: bool
    outliers: list[int]  # 0-based indexes into the members list
    model: str


def ai_title(llm, members: list[Candidate]) -> TitleReply:
    """Raises LLMError when the model can't answer."""
    reply = llm.generate_json(TITLE_SYSTEM, title_prompt(members), purpose="cluster_title")
    related = reply.data.get("related")
    related = related if isinstance(related, bool) else str(related).lower() == "true"
    title = re.sub(r"\s+", " ", str(reply.data.get("title") or "")).strip().strip("\"'.")[:80]
    if related and not title:
        raise LLMError("cluster title reply has no title")
    outliers = []
    for x in reply.data.get("outliers") or []:
        try:
            n = int(x)
        except (TypeError, ValueError):
            continue
        if 1 <= n <= len(members) and n - 1 not in outliers:
            outliers.append(n - 1)
    return TitleReply(title or None, related, sorted(outliers), reply.model)


def group_stats(emb: np.ndarray, idx: list[int]) -> tuple[list[float], float]:
    """Each member's mean cosine similarity to the others, and the mean pairwise one."""
    sim = emb[idx] @ emb[idx].T
    n = len(idx)
    return [float(x) for x in (sim.sum(axis=1) - 1.0) / (n - 1)], float(
        (sim.sum() - n) / (n * (n - 1))
    )


# --- database side -----------------------------------------------------------------


def candidates(conn: psycopg.Connection, wm_client, now: datetime) -> list[Candidate]:
    rows = conn.execute(
        """
        SELECT DISTINCT ON (wiki, page_id) trend_id, wiki, page_id, page_title, peak_zscore
        FROM trends WHERE last_active_window >= %s AND started_at <= %s
        ORDER BY wiki, page_id, started_at DESC
        """,
        (now - WINDOW, now),
    ).fetchall()
    out = []
    for trend_id, wiki, page_id, title, z in rows:
        s = get_summary(conn, wm_client, wiki, title)
        out.append(Candidate(trend_id, wiki, page_id, title, s.description, s.extract, z))
    return out


@dataclass
class StoriesResult:
    candidates: int = 0
    groups: int = 0
    active: int = 0
    created: int = 0
    kept: int = 0
    retired: int = 0
    rejected_by_llm: int = 0
    outliers_removed: int = 0
    titled_by_llm: int = 0


def update_stories(conn: psycopg.Connection, embedder: Embedder, llm, wm_client,
                   now: datetime) -> StoriesResult:  # fmt: skip
    res = StoriesResult()
    cands = candidates(conn, wm_client, now)
    res.candidates = len(cands)
    emb = embedder.encode([c.text() for c in cands]) if len(cands) >= 2 else None
    groups = cluster(emb) if emb is not None else []
    res.groups = len(groups)

    existing: dict[int, set[int]] = {}
    titles: dict[int, tuple[str, str]] = {}
    excluded: dict[int, set[int]] = {}  # trends the LLM said don't belong to that story
    for cid, title, source, excl, trend_id in conn.execute(
        "SELECT c.cluster_id, c.title, c.title_source, c.excluded_trend_ids, m.trend_id "
        "FROM clusters c JOIN cluster_members m USING (cluster_id) WHERE c.status = 'active'"
    ).fetchall():
        existing.setdefault(cid, set()).add(trend_id)
        titles[cid] = (title, source)
        excluded[cid] = set(excl or [])

    member_sets = [{cands[i].trend_id for i in g.members} for g in groups]
    matched = match(member_sets, existing)
    llm_ok = llm is not None
    keep_ids: set[int] = set()
    for gi, g in enumerate(groups):
        idx = list(g.members)
        cid = matched[gi]
        drop = excluded.get(cid, set()) if cid is not None else set()
        need_title = (
            cid is None
            or jaccard(member_sets[gi] - drop, existing[cid]) < RETITLE_BELOW
            or titles[cid][1] == "fallback"
        )
        title, source = titles[cid] if cid is not None else (None, None)
        if need_title and llm_ok:
            try:
                reply = ai_title(llm, [cands[i] for i in idx])
                if not reply.related or len(idx) - len(reply.outliers) < MIN_CLUSTER_SIZE:
                    res.rejected_by_llm += 1
                    continue  # embeddings were close, but the model sees no shared story
                drop = drop | {cands[idx[k]].trend_id for k in reply.outliers}
                title, source = reply.title, reply.model
                res.titled_by_llm += 1
            except BudgetExceeded as exc:
                log.warning("%s; using fallback titles", exc)
                llm_ok = False
            except LLMError as exc:
                log.warning("cluster title failed: %s", exc)
        idx = [i for i in idx if cands[i].trend_id not in drop]
        if len(idx) < MIN_CLUSTER_SIZE:
            continue
        members = [cands[i] for i in idx]
        similarities, cohesion = group_stats(emb, idx)
        res.outliers_removed += len(g.members) - len(idx)
        if title is None or source == "fallback":  # fallback titles follow the members
            title, source = fallback_title(members), "fallback"
        with conn.transaction():
            if cid is None:
                cid = conn.execute(
                    "INSERT INTO clusters (title, title_source, member_count, cohesion, "
                    "excluded_trend_ids) VALUES (%s, %s, %s, %s, %s) RETURNING cluster_id",
                    (title, source, len(members), cohesion, sorted(drop)),
                ).fetchone()[0]
                res.created += 1
            else:
                conn.execute(
                    "UPDATE clusters SET title = %s, title_source = %s, member_count = %s, "
                    "cohesion = %s, excluded_trend_ids = %s, updated_at = now() "
                    "WHERE cluster_id = %s",
                    (title, source, len(members), cohesion, sorted(drop), cid),
                )
                conn.execute("DELETE FROM cluster_members WHERE cluster_id = %s", (cid,))
                res.kept += 1
            conn.cursor().executemany(
                "INSERT INTO cluster_members (cluster_id, trend_id, wiki, page_id, page_title, "
                "similarity) VALUES (%s, %s, %s, %s, %s, %s)",
                [(cid, m.trend_id, m.wiki, m.page_id, m.page_title, s)
                 for m, s in zip(members, similarities, strict=True)],
            )  # fmt: skip
        keep_ids.add(cid)

    with conn.transaction():
        gone = [cid for cid in existing if cid not in keep_ids]
        if gone:
            conn.execute(
                "UPDATE clusters SET status = 'retired', retired_at = now(), updated_at = now() "
                "WHERE cluster_id = ANY(%s)",
                (gone,),
            )
        res.retired = len(gone)
        # trends.cluster_id points at the trend's current story (NULL if it has none).
        cand_ids = [c.trend_id for c in cands]
        conn.execute(
            "UPDATE trends t SET cluster_id = m.cluster_id FROM ("
            "  SELECT x.trend_id, x.cluster_id FROM cluster_members x"
            "  JOIN clusters c USING (cluster_id) WHERE c.status = 'active') m "
            "WHERE t.trend_id = m.trend_id AND t.cluster_id IS DISTINCT FROM m.cluster_id"
        )
        conn.execute(
            "UPDATE trends SET cluster_id = NULL WHERE trend_id = ANY(%s) AND trend_id NOT IN "
            "(SELECT m.trend_id FROM cluster_members m JOIN clusters c USING (cluster_id) "
            " WHERE c.status = 'active')",
            (cand_ids,),
        )
    res.active = conn.execute("SELECT count(*) FROM clusters WHERE status = 'active'").fetchone()[0]
    return res


def active_stories(conn: psycopg.Connection, limit: int = 20) -> list[dict]:
    rows = conn.execute(
        """
        SELECT c.cluster_id, c.title, c.title_source, c.cohesion, c.updated_at,
               json_agg(json_build_object('trend_id', m.trend_id, 'wiki', m.wiki,
                        'page_title', m.page_title, 'similarity', round(m.similarity::numeric, 3))
                        ORDER BY m.similarity DESC)
        FROM clusters c JOIN cluster_members m USING (cluster_id)
        WHERE c.status = 'active'
        GROUP BY c.cluster_id ORDER BY count(*) DESC, c.updated_at DESC LIMIT %s
        """,
        (limit,),
    ).fetchall()
    return [{"cluster_id": r[0], "title": r[1],
             "title_source": "AI-generated" if r[2] != "fallback" else "automatic",
             "model": r[2], "cohesion": round(r[3], 3), "updated_at": r[4].isoformat(),
             "pages": r[5]} for r in rows]  # fmt: skip
