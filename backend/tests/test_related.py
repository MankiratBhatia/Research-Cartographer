"""Derived RELATED_TO edges, rule cooccurrence_v1 (plan section 11.1)."""

from __future__ import annotations

import math
import random

import pytest

from app.graph.related import (
    MIN_CO_PAPERS,
    RULE_VERSION,
    ConceptLink,
    RelatedEdge,
    related_to,
)


def link(
    paper: int, concept: int, insight: int | None = None, relation: str = "USES"
) -> ConceptLink:
    return ConceptLink(f"p{paper:03d}", concept, relation, insight or 1000 + paper)


def graph(n_papers: int, members: dict[int, range | list[int]]) -> list[ConceptLink]:
    """`members[c]` = the papers linked to concept c; papers 0..n-1 all get filler concept 99."""
    links = [link(p, 99) for p in range(n_papers)]
    for concept, papers in members.items():
        links += [link(p, concept) for p in papers]
    return links


def test_rule_constants() -> None:
    assert RULE_VERSION == "cooccurrence_v1" and MIN_CO_PAPERS == 3


def test_three_co_papers_are_needed() -> None:
    two = graph(10, {1: [0, 1], 2: [0, 1]})
    assert related_to(two, {1, 2}) == []
    three = graph(10, {1: [0, 1, 2], 2: [0, 1, 2]})
    [edge] = related_to(three, {1, 2})
    assert (edge.source, edge.target, edge.co_papers, edge.n_papers) == (1, 2, 3, 10)


def test_npmi_on_a_hand_computed_case() -> None:
    # N = 10, |P(a)| = 4, |P(b)| = 5, co = 3:
    # PMI = ln(0.3 / (0.4 * 0.5)) = ln 1.5 = 0.405465108; NPMI = 0.405465108 / 1.203972804
    # = 0.336772647
    links = graph(10, {1: [0, 1, 2, 3], 2: [0, 1, 2, 4, 5]})
    [edge] = related_to(links, {1, 2})
    assert edge.pmi == pytest.approx(math.log(1.5), abs=1e-12)
    assert edge.npmi == pytest.approx(0.336772647, abs=1e-9)


def test_no_edge_when_npmi_is_not_positive() -> None:
    # N = 10, |P(a)| = |P(b)| = 8, co = 6: p_ab 0.6 < p_a p_b 0.64, so PMI < 0
    links = graph(10, {1: range(8), 2: [0, 1, 2, 3, 4, 5, 8, 9]})
    assert related_to(links, {1, 2}) == []


def test_no_edge_when_every_paper_has_both() -> None:
    links = [link(p, c) for p in range(4) for c in (1, 2)]  # co == N: NPMI undefined
    assert related_to(links, {1, 2}) == []


def test_no_edge_for_ineligible_concepts() -> None:
    links = graph(10, {1: [0, 1, 2], 2: [0, 1, 2], 3: [0, 1, 2]})
    assert {(e.source, e.target) for e in related_to(links, {1, 3})} == {(1, 3)}
    assert related_to(links, {1}) == []


def test_multiple_relations_and_insights_count_a_paper_once() -> None:
    links = graph(10, {1: [0, 1, 2], 2: [0, 1, 2]})
    links += [link(0, 1, insight=7, relation="INTRODUCES"), link(0, 1, insight=8)]
    [edge] = related_to(links, {1, 2})
    assert edge.co_papers == 3
    assert edge.support[0].paper_id == "p000"
    assert edge.support[0].insight_ids_a == (7, 8, 1000)


def _random_links(rng: random.Random) -> list[ConceptLink]:
    links = []
    for paper in range(rng.randint(5, 25)):
        for concept in rng.sample(range(1, 9), rng.randint(1, 5)):
            for _ in range(rng.randint(1, 2)):
                links.append(
                    ConceptLink(
                        f"p{paper:03d}",
                        concept,
                        rng.choice(["USES", "INTRODUCES", "ADDRESSES"]),
                        rng.randint(1, 60),
                    )
                )
    return links


@pytest.mark.parametrize("seed", range(10))
def test_support_is_real_and_output_is_reproducible(seed: int) -> None:
    rng = random.Random(seed)
    links = _random_links(rng)
    eligible = set(rng.sample(range(1, 9), 6))
    edges = related_to(links, eligible)
    stored = {(lk.paper_id, lk.concept_id, lk.insight_id) for lk in links}
    pairs = set()
    for e in edges:
        assert e.source < e.target and e.source in eligible and e.target in eligible
        assert (e.source, e.target) not in pairs
        pairs.add((e.source, e.target))
        assert e.co_papers == len(e.support) >= MIN_CO_PAPERS and e.npmi > 0
        assert [s.paper_id for s in e.support] == sorted(s.paper_id for s in e.support)
        for s in e.support:
            assert s.insight_ids_a and s.insight_ids_b
            assert all((s.paper_id, e.source, i) in stored for i in s.insight_ids_a)
            assert all((s.paper_id, e.target, i) in stored for i in s.insight_ids_b)
    shuffled = links[:]
    rng.shuffle(shuffled)
    assert related_to(shuffled, eligible) == edges  # same edges in any input order


def _tied(n: int) -> list[RelatedEdge]:
    # three disjoint pairs with identical statistics, so identical NPMI
    links = graph(
        20, {1: [0, 1, 2], 2: [0, 1, 2], 3: [3, 4, 5], 4: [3, 4, 5], 5: [6, 7, 8], 6: [6, 7, 8]}
    )
    return related_to(links, {1, 2, 3, 4, 5, 6}, max_edges=n)


def test_cap_is_deterministic_with_ties_by_ids() -> None:
    assert len(_tied(10)) == 3
    assert [(e.source, e.target) for e in _tied(2)] == [(1, 2), (3, 4)]
    # (5, 6): identical sets of 4 -> NPMI 1.0; (1, 2): P(1) = 4, P(2) = 3, co 3 -> 0.848
    mixed = graph(20, {1: [0, 1, 2, 3], 2: [0, 1, 2], 5: [6, 7, 8, 9], 6: [6, 7, 8, 9]})
    [top] = related_to(mixed, {1, 2, 5, 6}, max_edges=1)
    assert (top.source, top.target, top.npmi) == (5, 6, pytest.approx(1.0))
