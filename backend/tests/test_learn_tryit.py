"""L1: try-it runs a lesson's questions through keyword, meaning and fused search."""

from __future__ import annotations

import numpy as np
import pytest

from app.learn.dto import TryHitDTO
from app.learn.tryit import RRF_K, TOP, try_it

IDS = ["p1", "p2", "p3", "p4", "p5", "p6"]
TEXTS = [
    "keyword search with bm25 bm25",
    "dense vectors for meaning",
    "bm25 and dense vectors fused",
    "tables in documents",
    "unrelated words here",
    "more unrelated words",
]
HITS = {pid: TryHitDTO(paper_id=pid, title=f"Title {pid}", year=2024) for pid in IDS}


def unit(*xs: float) -> np.ndarray:
    v = np.asarray(xs, dtype=np.float32)
    return v / np.linalg.norm(v)


# Meaning: p2 closest to the query vector, then p3, then p4; p1, p5, p6 are orthogonal (tie).
DOCS = np.stack(
    [
        unit(0, 0, 1),
        unit(1, 0, 0),
        unit(0.9, 0.1, 0),
        unit(0.5, 0.5, 0),
        unit(0, 0, 1),
        unit(0, 0, 1),
    ]
)
QUERY = unit(1, 0, 0)


def run(queries: list[str] | None = None) -> list[list[str]]:
    queries = queries or ["bm25"]
    result = try_it(
        queries,
        paper_ids=IDS,
        texts=TEXTS,
        doc_vectors=DOCS,
        query_vectors=np.stack([QUERY] * len(queries)),
        hits=HITS,
        embedding_model="toy-embedder",
    )
    q = result.queries[0]
    return [
        [h.paper_id for h in q.keyword],
        [h.paper_id for h in q.meaning],
        [h.paper_id for h in q.both],
    ]


def test_three_rankings_keep_the_top_five_and_break_ties_on_id() -> None:
    keyword, meaning, both = run()
    assert keyword[:2] == ["p1", "p3"]  # only two papers contain bm25; then ties in id order
    assert keyword[2:] == ["p2", "p4", "p5"]
    assert meaning == ["p2", "p3", "p4", "p1", "p5"]  # orthogonal papers tie, id order
    assert len(keyword) == len(meaning) == len(both) == TOP


def test_fusion_is_reciprocal_rank_over_the_full_rankings() -> None:
    keyword, meaning, both = run()
    # Ranks over all six papers (the lists above are the top five of each).
    full_k = [*keyword, "p6"]
    full_m = [*meaning, "p6"]
    score = {
        pid: 1 / (RRF_K + full_k.index(pid) + 1) + 1 / (RRF_K + full_m.index(pid) + 1)
        for pid in IDS
    }
    expected = sorted(IDS, key=lambda pid: (-score[pid], pid))[:TOP]
    assert both == expected
    # Close call worked by hand: p2 (3rd and 1st) edges out p3 (2nd and 2nd).
    assert both[:3] == ["p2", "p3", "p1"]


def test_the_result_states_its_method_and_the_shared_count() -> None:
    result = try_it(
        ["bm25"],
        paper_ids=IDS,
        texts=TEXTS,
        doc_vectors=DOCS,
        query_vectors=QUERY[None, :],
        hits=HITS,
        embedding_model="toy-embedder",
    )
    assert (result.papers, result.top, result.rrf_k, result.embedding_model) == (
        6,
        5,
        60,
        "toy-embedder",
    )
    assert (result.bm25_k1, result.bm25_b) == (1.5, 0.75)
    q = result.queries[0]
    assert q.query == "bm25"
    assert q.shared == len({h.paper_id for h in q.keyword} & {h.paper_id for h in q.meaning})
    assert q.keyword[0] == HITS["p1"]


def test_the_same_inputs_give_the_same_result() -> None:
    assert run(["bm25", "tables"]) == run(["bm25", "tables"])


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"paper_ids": ["p2", "p1", "p3", "p4", "p5", "p6"]}, "sorted"),
        ({"texts": TEXTS[:5]}, "must match"),
        ({"query_vectors": np.stack([QUERY, QUERY])}, "one query vector"),
        ({"hits": {k: v for k, v in HITS.items() if k != "p6"}}, "no title"),
    ],
)
def test_mismatched_inputs_are_refused(kwargs: dict[str, object], message: str) -> None:
    args: dict[str, object] = {
        "paper_ids": IDS,
        "texts": TEXTS,
        "doc_vectors": DOCS,
        "query_vectors": QUERY[None, :],
        "hits": HITS,
        "embedding_model": "toy-embedder",
    }
    args.update(kwargs)
    with pytest.raises(ValueError, match=message):
        try_it(["bm25"], **args)  # type: ignore[arg-type]
