"""Hybrid retrieval (contract 5.10): BM25 plus a fake embedder fused by RRF (k 60), fixed ties,
scoped to given sources, long passages counted (A4-6 (a)). No model is loaded."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pytest

from app.learn.retrieve import Candidate, HybridRetrieval, Retriever
from app.ml.bm25 import BM25
from tests.learn_a4_world import (
    P1,
    P2,
    FakeEncoder,
    course_candidates,
    reference_candidates,
    retriever,
)


class FixedEncoder:
    """Returns one fixed query vector."""

    def __init__(self, vector: Sequence[float]) -> None:
        self.vector = np.asarray([vector], dtype=np.float32)

    def encode(self, texts: Sequence[str], is_query: bool = False) -> np.ndarray:
        assert is_query
        return np.repeat(self.vector, len(texts), axis=0)


def _cands(*texts: str) -> list[Candidate]:
    return [Candidate(paper_id="p", text=t, passage_id=i + 1) for i, t in enumerate(texts)]


def test_fusion_is_rrf_of_the_two_rankings() -> None:
    texts = ("alpha beta", "gamma", "alpha")
    vectors = np.array([[0.0, 1.0], [1.0, 0.0], [0.6, 0.8]], dtype=np.float32)
    r = Retriever(_cands(*texts), vectors, FixedEncoder([1.0, 0.0]))
    # BM25 for "alpha": passage 3 (shorter) > 1 > 2; dense: 2 (1.0) > 3 (0.6) > 1 (0.0)
    bm25 = BM25(list(texts)).scores(["alpha"])
    assert bm25[2] > bm25[0] > bm25[1] == 0.0
    fused = {1: 1 / 62 + 1 / 63, 2: 1 / 63 + 1 / 61, 3: 1 / 61 + 1 / 62}
    expected = sorted(fused, key=lambda pid: (-fused[pid], pid))
    assert [c.passage_id for c in r.search("alpha")] == expected == [3, 2, 1]


def test_ties_go_to_the_smaller_passage_id() -> None:
    vectors = np.ones((3, 2), dtype=np.float32) / np.sqrt(2)
    cands = list(reversed(_cands("same text", "same text", "same text")))  # given unsorted
    r = Retriever(cands, vectors, FixedEncoder([1.0, 0.0]))
    assert [c.passage_id for c in r.search("same")] == [1, 2, 3]


def test_passages_sort_before_abstract_sentences_and_top_is_five() -> None:
    r = retriever(course_candidates())
    found = r.search("dense retriever questions passages")
    assert len(found) == 5
    refs = [c.ref for c in r.candidates]
    assert refs == [
        101,
        102,
        201,
        401,
        f"abstract:{P1}:0:64",
        f"abstract:{P1}:65:161",
    ]


def test_scoping_by_papers_rebuilds_the_index() -> None:
    r = retriever(course_candidates())
    only_p2 = r.for_papers({P2})
    assert [c.ref for c in only_p2.candidates] == [201]
    assert [c.ref for c in only_p2.search("chunking")] == [201]
    assert r.for_papers(set()).search("anything") == []


def test_hybrid_retrieval_keeps_course_and_reference_scopes_apart() -> None:
    hybrid = HybridRetrieval(retriever(course_candidates()), retriever(reference_candidates()))
    course = hybrid.course("cosine angle vectors", frozenset({P1, P2}))
    assert {c.paper_id for c in course} <= {P1, P2}
    assert [c.passage_id for c in hybrid.reference("cosine angle vectors")] == [301]


def test_retrieval_is_deterministic() -> None:
    a = retriever(course_candidates(), FakeEncoder()).search("trained with in-batch negatives")
    b = retriever(course_candidates(), FakeEncoder()).search("trained with in-batch negatives")
    assert [c.ref for c in a] == [c.ref for c in b]


def test_long_passages_are_counted_not_split() -> None:
    cands = _cands("short", "word " * 600, "word " * 700)
    cands.append(Candidate(paper_id="p", text="word " * 900))  # an abstract: not counted
    enc = FakeEncoder()
    vectors = enc.encode([c.window for c in cands])

    def count_long(texts: Sequence[str]) -> int:
        return sum(1 for t in texts if len(t.split()) > 512)

    r = Retriever(cands, vectors, enc, count_long=count_long)
    assert r.long_passages == 2
    assert len(r) == 4  # one candidate per passage, none split


def test_candidates_are_validated() -> None:
    with pytest.raises(ValueError):
        Candidate(paper_id=None, text="x")
    with pytest.raises(ValueError):
        Candidate(paper_id="p", text="abc", start=2, end=1)
    with pytest.raises(ValueError, match="distinct"):
        Retriever(_cands("a", "b") + _cands("c"), np.zeros((3, 2)), FakeEncoder())
    with pytest.raises(ValueError, match="one vector"):
        Retriever(_cands("a"), np.zeros((2, 2)), FakeEncoder())
