"""Derived RELATED_TO edges between concepts: rule `cooccurrence_v1` (plan section 11.1).

RELATED_TO is never stored. It is computed at serialisation time from one topic's stored
paper -> concept edges, after edges with a NULL `insight_id` have been dropped.

The rule, for concepts a and b of one topic:

- P(c) = the distinct papers of the topic with at least one paper -> concept edge to c
  (any relation); N = the number of papers of the topic with at least one paper ->
  concept edge to any concept (pruned or not);
- co = |P(a) & P(b)|; p_a = |P(a)| / N, p_b = |P(b)| / N, p_ab = co / N;
- PMI = ln(p_ab / (p_a p_b)); NPMI = PMI / (-ln p_ab);
- emit one undirected edge (source = the smaller concept id) iff co >= 3, both concepts
  are `eligible` (they survive pruning), and NPMI > 0. When co == N, p_ab = 1 and NPMI
  is undefined (0 / 0): nothing is emitted for that pair.

The weight is the NPMI. Nothing is rounded here (the JSON rounds). Every edge carries its
evidence: for each co-occurring paper (sorted by id) the sorted distinct insight ids of
its edges to a and to b. An optional cap keeps the highest weights, ties by
(source id, target id); the result is sorted by (source id, target id).

Dependency rule: pure; standard library only.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from itertools import combinations

RULE_VERSION = "cooccurrence_v1"
MIN_CO_PAPERS = 3


@dataclass(frozen=True)
class ConceptLink:
    """One stored paper -> concept edge of the topic, with its provenance."""

    paper_id: str
    concept_id: int
    relation: str
    insight_id: int


@dataclass(frozen=True)
class Support:
    paper_id: str
    insight_ids_a: tuple[int, ...]  # this paper's edges to the source concept
    insight_ids_b: tuple[int, ...]  # this paper's edges to the target concept


@dataclass(frozen=True)
class RelatedEdge:
    source: int  # concept id, the smaller of the pair
    target: int
    npmi: float  # the weight
    pmi: float
    co_papers: int
    n_papers: int
    support: tuple[Support, ...]


def related_to(
    links: Iterable[ConceptLink],
    eligible: Collection[int],
    *,
    max_edges: int | None = None,
) -> list[RelatedEdge]:
    """RELATED_TO edges among `eligible` concepts under `cooccurrence_v1`."""
    papers_of: dict[int, set[str]] = defaultdict(set)
    insights: dict[tuple[str, int], set[int]] = defaultdict(set)
    concepts_of: dict[str, set[int]] = defaultdict(set)
    for link in links:
        papers_of[link.concept_id].add(link.paper_id)
        insights[(link.paper_id, link.concept_id)].add(link.insight_id)
        concepts_of[link.paper_id].add(link.concept_id)
    n = len(concepts_of)
    allowed = set(eligible)

    co: dict[tuple[int, int], int] = defaultdict(int)
    for concept_ids in concepts_of.values():
        for a, b in combinations(sorted(c for c in concept_ids if c in allowed), 2):
            co[(a, b)] += 1

    edges: list[RelatedEdge] = []
    for (a, b), count in co.items():
        if count < MIN_CO_PAPERS or count >= n:
            continue
        p_a, p_b, p_ab = len(papers_of[a]) / n, len(papers_of[b]) / n, count / n
        pmi = math.log(p_ab / (p_a * p_b))
        npmi = pmi / -math.log(p_ab)
        if npmi <= 0:
            continue
        shared = sorted(papers_of[a] & papers_of[b])
        support = tuple(
            Support(p, tuple(sorted(insights[(p, a)])), tuple(sorted(insights[(p, b)])))
            for p in shared
        )
        edges.append(RelatedEdge(a, b, npmi, pmi, count, n, support))

    edges.sort(key=lambda e: (e.source, e.target))
    return edges if max_edges is None else cap_related(edges, max_edges)


def cap_related(edges: Iterable[RelatedEdge], max_edges: int) -> list[RelatedEdge]:
    """Keep the `max_edges` highest weights (ties by source, target), sorted by ids."""
    kept = sorted(edges, key=lambda e: (-e.npmi, e.source, e.target))[:max_edges]
    return sorted(kept, key=lambda e: (e.source, e.target))
