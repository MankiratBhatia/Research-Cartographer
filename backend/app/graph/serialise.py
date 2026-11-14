"""One topic's graph -> `GraphDTO`: filtering, pruning, sizing, RELATED_TO (plan 11.2-11.4).

Input is plain data (the pipeline loads it): the topic's papers in rank order, the
concepts their edges reach, and the stored global edges sourced at those papers.

Filtering (counted in `meta`, never raised on):
- an edge with a NULL `insight_id` is dropped (it lost its insight to a re-extraction);
- a paper -> paper edge is kept only when both papers are in the topic;
- an edge to a concept that is not supplied is dropped (counted as dangling).

Counts are TOPIC-LOCAL: a concept's mention count is the number of distinct papers of the
topic with any paper -> concept edge to it (the stored global `mention_count` is only
reported, as `meta.global_mention_count`). `meta.roles` counts papers per relation.

Pruning (display only; the database is never touched): a concept with a local count
below 2 is dropped unless it has an INTRODUCES edge in this topic; then concept nodes are
capped at `max_concept_nodes` by local count descending, ties by `label_norm` (introduced
methods compete like any other). Edges to dropped concepts are dropped. Paper nodes are
never pruned.

Sizes: concepts `log1p(local count)`; papers `log1p(citations per year)` when
`citation_count` is known (years since publication, at least 1, as of `as_of`; naive
datetimes are taken as UTC), else the
fixed `DEFAULT_PAPER_SIZE` with `meta.size_basis = "default"`. No citation number is
invented. Stored edge weights pass through unchanged: a stored weight counts the mentions
collapsed within one insight, not the number of insights.

Determinism: nodes are papers in the given order, then concepts by id; edges are sorted by
(source, target, relation); floats are rounded to 6 decimals in the DTO.

Dependency rule: pure. May import `app.graph.*`; no session, LLM or network.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from app.graph.dto import GraphDTO, GraphEdgeDTO, GraphNodeDTO, SupportDTO
from app.graph.related import RULE_VERSION, ConceptLink, cap_related, related_to

DEFAULT_PAPER_SIZE = 1.0
MIN_LOCAL_MENTIONS = 2
_DIGITS = 6
_PAPER, _CONCEPT = "paper", "concept"
_INTRODUCES = "INTRODUCES"


@dataclass(frozen=True)
class PaperInput:
    paper_id: str
    title: str
    published_at: datetime | None
    citation_count: int | None
    role: str | None = None  # Phase 6
    theme_id: int | None = None  # Phase 6


@dataclass(frozen=True)
class ConceptInput:
    concept_id: int
    label: str  # canonical label
    label_norm: str
    kind: str  # stored kind
    global_mention_count: int


@dataclass(frozen=True)
class EdgeInput:
    src_type: str
    src_id: str
    dst_type: str
    dst_id: str
    relation: str
    weight: float
    insight_id: int | None


def paper_node_id(paper_id: str) -> str:
    return f"paper:{paper_id}"


def concept_node_id(concept_id: int | str) -> str:
    return f"concept:{concept_id}"


def _round(value: float) -> float:
    return round(float(value), _DIGITS)


def as_utc(value: datetime) -> datetime:
    """An aware UTC datetime; a naive one is taken to be UTC (SQLite returns naive)."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _paper_size(paper: PaperInput, as_of: datetime | None) -> tuple[float, str]:
    if paper.citation_count is None or paper.published_at is None or as_of is None:
        return DEFAULT_PAPER_SIZE, "default"
    years = max((as_utc(as_of) - as_utc(paper.published_at)).days / 365.25, 1.0)
    return math.log1p(paper.citation_count / years), "citations_per_year"


def serialise_graph(
    papers: Sequence[PaperInput],
    concepts: Mapping[int, ConceptInput],
    edges: Sequence[EdgeInput],
    *,
    max_concept_nodes: int,
    max_related_edges: int | None = None,
    as_of: datetime | None = None,
    extra_meta: Mapping[str, object] | None = None,
) -> GraphDTO:
    """Serialise one topic's graph. `extra_meta` (threshold, model, ...) is copied in."""
    if max_concept_nodes < 1:
        raise ValueError("max_concept_nodes must be >= 1")
    in_topic = {p.paper_id for p in papers}

    dropped_null = dropped_outside = dropped_dangling = 0
    paper_edges: list[EdgeInput] = []
    links: list[ConceptLink] = []
    concept_edges: list[EdgeInput] = []
    for e in edges:
        if e.src_type != _PAPER or e.src_id not in in_topic:
            continue  # not this topic's edge (the loader passes only these)
        if e.insight_id is None:
            dropped_null += 1
            continue
        if e.dst_type == _PAPER:
            if e.dst_id in in_topic:
                paper_edges.append(e)
            else:
                dropped_outside += 1
            continue
        concept_id = int(e.dst_id)
        if concept_id not in concepts:
            dropped_dangling += 1
            continue
        concept_edges.append(e)
        links.append(ConceptLink(e.src_id, concept_id, e.relation, e.insight_id))

    local: dict[int, set[str]] = defaultdict(set)
    roles: dict[int, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for link in links:
        local[link.concept_id].add(link.paper_id)
        roles[link.concept_id][link.relation].add(link.paper_id)

    reached = sorted(local)
    survivors = [
        c for c in reached if len(local[c]) >= MIN_LOCAL_MENTIONS or _INTRODUCES in roles[c]
    ]
    ranked = sorted(survivors, key=lambda c: (-len(local[c]), concepts[c].label_norm))
    kept = set(ranked[:max_concept_nodes])

    qualifying = related_to(links, kept)
    related = (
        qualifying if max_related_edges is None else cap_related(qualifying, max_related_edges)
    )

    nodes: list[GraphNodeDTO] = []
    size_basis: Counter[str] = Counter()
    for p in papers:
        size, basis = _paper_size(p, as_of)
        size_basis[basis] += 1
        nodes.append(
            GraphNodeDTO(
                id=paper_node_id(p.paper_id),
                type="paper",
                label=p.title,
                size=_round(size),
                year=p.published_at.year if p.published_at else None,
                role=p.role,
                theme_id=p.theme_id,
                meta={"size_basis": basis, "citation_count": p.citation_count},
            )
        )
    for c in sorted(kept):
        concept = concepts[c]
        nodes.append(
            GraphNodeDTO(
                id=concept_node_id(c),
                type="concept",
                label=concept.label,
                kind=concept.kind,
                size=_round(math.log1p(len(local[c]))),
                mention_count=len(local[c]),
                meta={
                    "roles": {r: len(ps) for r, ps in sorted(roles[c].items())},
                    "global_mention_count": concept.global_mention_count,
                    "label_norm": concept.label_norm,
                },
            )
        )

    out_edges = [
        GraphEdgeDTO(
            source=paper_node_id(e.src_id),
            target=paper_node_id(e.dst_id),
            relation=e.relation,
            weight=_round(e.weight),
            evidence_insight_id=e.insight_id,
        )
        for e in paper_edges
    ]
    out_edges += [
        GraphEdgeDTO(
            source=paper_node_id(e.src_id),
            target=concept_node_id(e.dst_id),
            relation=e.relation,
            weight=_round(e.weight),
            evidence_insight_id=e.insight_id,
        )
        for e in concept_edges
        if int(e.dst_id) in kept
    ]
    out_edges += [
        GraphEdgeDTO(
            source=concept_node_id(r.source),
            target=concept_node_id(r.target),
            relation="RELATED_TO",
            weight=_round(r.npmi),
            evidence_insight_id=None,
            derived=True,
            rule=RULE_VERSION,
            co_papers=r.co_papers,
            n_papers=r.n_papers,
            pmi=_round(r.pmi),
            support=[
                SupportDTO(
                    paper_id=s.paper_id,
                    source_insight_ids=list(s.insight_ids_a),
                    target_insight_ids=list(s.insight_ids_b),
                )
                for s in r.support
            ],
        )
        for r in related
    ]
    out_edges.sort(key=lambda e: (e.source, e.target, e.relation))

    meta: dict[str, object] = {
        "papers": len(papers),
        "concepts_reached": len(reached),
        "concepts_after_pruning": len(survivors),
        "concepts_shown": len(kept),
        "concepts_pruned": len(reached) - len(survivors),
        "concepts_capped": len(survivors) - len(kept),
        "max_concept_nodes": max_concept_nodes,
        "edges_by_relation": dict(sorted(Counter(e.relation for e in out_edges).items())),
        "dropped_null_provenance_edges": dropped_null,
        "dropped_paper_edges_outside_topic": dropped_outside,
        "dropped_dangling_concept_edges": dropped_dangling,
        "related_edges_before_cap": len(qualifying),
        "related_edges": len(related),
        "max_related_edges": max_related_edges,
        "related_rule": RULE_VERSION,
        "paper_size_basis": dict(sorted(size_basis.items())),
        "as_of": as_utc(as_of).isoformat() if as_of is not None else None,
        **dict(extra_meta or {}),
    }
    return GraphDTO(nodes=nodes, edges=out_edges, meta=meta)
