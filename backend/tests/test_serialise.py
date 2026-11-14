"""Graph serialisation: filtering, topic-local pruning, sizing, RELATED_TO (plan 11.2-11.4)."""

from __future__ import annotations

import json
import math
import random
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from app.graph.dto import GraphDTO, GraphEdgeDTO, SupportDTO, to_json
from app.graph.serialise import (
    DEFAULT_PAPER_SIZE,
    ConceptInput,
    EdgeInput,
    PaperInput,
    serialise_graph,
)

AS_OF = datetime(2026, 1, 1, tzinfo=UTC)


def paper(n: int, **kw: Any) -> PaperInput:
    values: dict[str, Any] = {
        "paper_id": f"p{n}",
        "title": f"Paper {n}",
        "published_at": datetime(2020 + n % 5, 1, 1, tzinfo=UTC),
        "citation_count": None,
        **kw,
    }
    return PaperInput(**values)


def concept(
    cid: int, norm: str | None = None, kind: str = "technique", glob: int = 0
) -> ConceptInput:
    norm = norm or f"concept {cid}"
    return ConceptInput(cid, norm.title(), norm, kind, glob)


def to(
    p: int, c: int, relation: str = "USES", insight: int | None = -1, weight: float = 1.0
) -> EdgeInput:
    return EdgeInput(
        "paper", f"p{p}", "concept", str(c), relation, weight, 100 + p if insight == -1 else insight
    )


def cite(p: int, q: int, insight: int | None = -1) -> EdgeInput:
    return EdgeInput(
        "paper", f"p{p}", "paper", f"p{q}", "BUILDS_ON", 1.0, 100 + p if insight == -1 else insight
    )


def serialise(
    papers: list[PaperInput], concepts: list[ConceptInput], edges: list[EdgeInput], **kw: Any
) -> GraphDTO:
    kw.setdefault("max_concept_nodes", 120)
    kw.setdefault("as_of", AS_OF)
    return serialise_graph(papers, {c.concept_id: c for c in concepts}, edges, **kw)


def ids(g: GraphDTO, kind: str) -> list[str]:
    return [n.id for n in g.nodes if n.type == kind]


def node(g: GraphDTO, node_id: str) -> Any:
    return next(n for n in g.nodes if n.id == node_id)


# --- pruning ------------------------------------------------------------------------


def test_single_mention_concepts_are_pruned_unless_introduced() -> None:
    g = serialise(
        [paper(1), paper(2)],
        [concept(1), concept(2), concept(3, kind="method")],
        [to(1, 1), to(2, 1), to(1, 2), to(2, 3, "INTRODUCES")],
    )
    assert ids(g, "concept") == ["concept:1", "concept:3"]  # concept 2: one paper, USES
    assert not any(e.target == "concept:2" for e in g.edges)
    assert g.meta["concepts_reached"] == 3 and g.meta["concepts_pruned"] == 1


def test_local_count_is_distinct_papers_not_edges_or_global_count() -> None:
    edges = [to(1, 1), to(1, 1, "ADDRESSES"), to(1, 1, "BUILDS_ON")]
    g = serialise([paper(1)], [concept(1, glob=50)], edges)
    assert ids(g, "concept") == []  # one paper, however many edges and global mentions


def test_cap_keeps_the_most_mentioned_with_ties_by_label_norm() -> None:
    concepts = [
        concept(1, "zeta"),
        concept(2, "alpha"),
        concept(3, "beta"),
        concept(4, "gamma", kind="method"),
    ]
    edges = [to(p, 1) for p in range(1, 5)]  # zeta: 4 papers
    edges += [to(p, 2) for p in (1, 2)] + [to(p, 3) for p in (1, 2)]  # alpha, beta: 2 each
    edges += [to(1, 4, "INTRODUCES")]  # gamma: 1, introduced: survives pruning, competes
    papers = [paper(n) for n in range(1, 5)]
    assert ids(serialise(papers, concepts, edges, max_concept_nodes=2), "concept") == [
        "concept:1",
        "concept:2",
    ]
    g = serialise(papers, concepts, edges, max_concept_nodes=3)
    assert ids(g, "concept") == ["concept:1", "concept:2", "concept:3"]
    assert g.meta["concepts_capped"] == 1 and g.meta["concepts_after_pruning"] == 4
    with pytest.raises(ValueError):
        serialise(papers, concepts, edges, max_concept_nodes=0)


def test_paper_nodes_are_never_pruned_and_keep_rank_order() -> None:
    g = serialise([paper(3), paper(1), paper(2)], [], [])
    assert ids(g, "paper") == ["paper:p3", "paper:p1", "paper:p2"]


# --- sizes, roles, pass-through ------------------------------------------------------


def test_sizes_and_roles() -> None:
    edges = [to(1, 1, "INTRODUCES"), to(1, 1), to(2, 1), to(3, 1, "SURVEYS")]
    g = serialise(
        [
            paper(1),
            paper(2, citation_count=30, published_at=datetime(2023, 1, 1, tzinfo=UTC)),
            paper(3),
        ],
        [concept(1, glob=9)],
        edges,
    )
    c = node(g, "concept:1")
    assert c.mention_count == 3 and c.size == round(math.log1p(3), 6)
    assert c.meta["roles"] == {"INTRODUCES": 1, "SURVEYS": 1, "USES": 2}
    assert c.meta["global_mention_count"] == 9
    p1, p2 = node(g, "paper:p1"), node(g, "paper:p2")
    assert (p1.size, p1.meta["size_basis"], p1.year) == (DEFAULT_PAPER_SIZE, "default", 2021)
    years = (AS_OF - datetime(2023, 1, 1, tzinfo=UTC)).days / 365.25
    assert (
        p2.size == round(math.log1p(30 / years), 6)
        and p2.meta["size_basis"] == "citations_per_year"
    )
    assert g.meta["paper_size_basis"] == {"citations_per_year": 1, "default": 2}


def test_role_and_theme_pass_through() -> None:
    g = serialise([paper(1, role="seminal", theme_id=2), paper(2)], [], [])
    assert (node(g, "paper:p1").role, node(g, "paper:p1").theme_id) == ("seminal", 2)
    assert (node(g, "paper:p2").role, node(g, "paper:p2").theme_id) == (None, None)


def test_stored_weights_pass_through() -> None:
    g = serialise([paper(1), paper(2)], [concept(1)], [to(1, 1, weight=3.0), to(2, 1)])
    assert sorted(e.weight for e in g.edges) == [1.0, 3.0]


# --- filtering ----------------------------------------------------------------------


def test_null_provenance_edges_are_dropped_and_counted() -> None:
    g = serialise(
        [paper(1), paper(2)],
        [concept(1)],
        [to(1, 1), to(2, 1), to(2, 1, "ADDRESSES", insight=None), cite(1, 2, insight=None)],
    )
    assert g.meta["dropped_null_provenance_edges"] == 2
    assert all(e.evidence_insight_id is not None for e in g.edges)
    assert {e.relation for e in g.edges} == {"USES"}


def test_paper_to_paper_edges_only_inside_the_topic() -> None:
    g = serialise([paper(1), paper(2)], [], [cite(1, 2), cite(2, 9)])
    assert [(e.source, e.target, e.relation) for e in g.edges] == [
        ("paper:p1", "paper:p2", "BUILDS_ON")
    ]
    assert g.meta["dropped_paper_edges_outside_topic"] == 1


def test_edges_to_missing_concepts_are_dropped_and_counted() -> None:
    g = serialise([paper(1)], [], [to(1, 5)])
    assert g.edges == [] and g.meta["dropped_dangling_concept_edges"] == 1


# --- RELATED_TO ---------------------------------------------------------------------


def _related_case() -> tuple[list[PaperInput], list[ConceptInput], list[EdgeInput]]:
    papers = [paper(n) for n in range(1, 8)]
    edges = [to(p, 1) for p in (1, 2, 3)] + [to(p, 2) for p in (1, 2, 3)]
    edges += [to(p, 3) for p in range(1, 8)]  # in every paper
    return papers, [concept(1), concept(2), concept(3)], edges


def test_related_to_is_derived_with_evidence() -> None:
    g = serialise(*_related_case())
    related = [e for e in g.edges if e.relation == "RELATED_TO"]
    assert len(related) == 1
    edge = related[0]
    assert (edge.source, edge.target, edge.derived, edge.rule) == (
        "concept:1",
        "concept:2",
        True,
        "cooccurrence_v1",
    )
    assert edge.evidence_insight_id is None and edge.co_papers == 3 and edge.n_papers == 7
    assert edge.weight == round(math.log(7 / 3) / -math.log(3 / 7), 6)  # = 1.0
    assert [s.paper_id for s in edge.support or []] == ["p1", "p2", "p3"]
    assert (edge.support or [])[0].source_insight_ids == [101]
    stored = [e for e in g.edges if not e.derived]
    assert all(e.rule is None and e.support is None and e.pmi is None for e in stored)
    assert g.meta["related_edges"] == 1 and g.meta["related_rule"] == "cooccurrence_v1"


def test_related_to_skips_pruned_concepts() -> None:
    papers, concepts, edges = _related_case()
    g = serialise(papers, concepts, edges, max_concept_nodes=2)  # keeps concepts 3 and 1
    assert not any(e.relation == "RELATED_TO" for e in g.edges)


# --- determinism --------------------------------------------------------------------


def test_json_is_byte_identical_for_the_same_input() -> None:
    papers, concepts, edges = _related_case()
    edges += [cite(2, 1), to(4, 1, "INTRODUCES", weight=2.0)]
    first = to_json(serialise(papers, concepts, edges))
    shuffled = edges[:]
    random.Random(3).shuffle(shuffled)
    assert to_json(serialise(papers, list(reversed(concepts)), shuffled)) == first
    data = json.loads(first)
    assert set(data) == {"nodes", "edges", "meta"}
    keys = [(e["source"], e["target"], e["relation"]) for e in data["edges"]]
    assert keys == sorted(keys)


def test_extra_meta_is_copied() -> None:
    g = serialise([], [], [], extra_meta={"threshold": 0.86, "embedding_model": "m"})
    assert (g.meta["threshold"], g.meta["embedding_model"]) == (0.86, "m")


# --- review notes: UTC sizing, as_of, cap count, NULL provenance, DTO validation -----


def test_naive_published_at_is_taken_as_utc() -> None:
    naive = datetime(2023, 1, 1)  # what SQLite returns for DateTime(timezone=True)
    aware = datetime(2023, 1, 1, tzinfo=UTC)
    g_naive = serialise([paper(1, citation_count=30, published_at=naive)], [], [])
    g_aware = serialise([paper(1, citation_count=30, published_at=aware)], [], [])
    assert node(g_naive, "paper:p1").size == node(g_aware, "paper:p1").size
    years = (AS_OF - aware).days / 365.25
    assert node(g_naive, "paper:p1").size == round(math.log1p(30 / years), 6)
    naive_as_of = serialise(
        [paper(1, citation_count=30, published_at=aware)], [], [], as_of=datetime(2026, 1, 1)
    )
    assert node(naive_as_of, "paper:p1").size == node(g_aware, "paper:p1").size
    assert naive_as_of.meta["as_of"] == "2026-01-01T00:00:00+00:00"
    assert serialise([], [], [], as_of=None).meta["as_of"] is None


def test_related_cap_reports_what_it_removed() -> None:
    papers = [paper(n) for n in range(1, 21)]
    concepts = [concept(c) for c in range(1, 7)]
    edges = [to(p, 99) for p in range(1, 21)]
    concepts.append(concept(99))
    for a, b, members in ((1, 2, (1, 2, 3)), (3, 4, (4, 5, 6)), (5, 6, (7, 8, 9))):
        edges += [to(p, a) for p in members] + [to(p, b) for p in members]
    full = serialise(papers, concepts, edges)
    assert (full.meta["related_edges_before_cap"], full.meta["related_edges"]) == (3, 3)
    capped = serialise(papers, concepts, edges, max_related_edges=2)
    assert (capped.meta["related_edges_before_cap"], capped.meta["related_edges"]) == (3, 2)
    assert sum(e.relation == "RELATED_TO" for e in capped.edges) == 2


def _null_case(third: int | None) -> GraphDTO:
    """Concepts 1 and 2 share p1, p2; p3's edge to 2 has insight `third` (None = lost)."""
    papers = [paper(n) for n in range(1, 8)]
    edges = [to(p, 1) for p in (1, 2, 3)] + [to(1, 2), to(2, 2), to(3, 2, insight=third)]
    edges += [to(p, 3) for p in (4, 5, 6)] + [to(7, 3, insight=None)]  # p7: only a NULL edge
    return serialise(papers, [concept(1), concept(2), concept(3)], edges)


def test_null_provenance_edges_count_nowhere() -> None:
    lost, kept = _null_case(None), _null_case(103)
    assert not any(e.relation == "RELATED_TO" for e in lost.edges)  # co would be 3 only with it
    [control] = [e for e in kept.edges if e.relation == "RELATED_TO"]
    assert control.co_papers == 3 and control.n_papers == 6  # p7 is not counted in N
    c2 = node(lost, "concept:2")
    assert c2.mention_count == 2 and c2.meta["roles"] == {"USES": 2}
    assert node(lost, "concept:3").mention_count == 3
    assert lost.meta["dropped_null_provenance_edges"] == 2


def test_introduced_concept_whose_only_edge_lost_provenance_is_pruned() -> None:
    g = serialise([paper(1)], [concept(5, kind="method")], [to(1, 5, "INTRODUCES", insight=None)])
    assert ids(g, "concept") == [] and g.meta["concepts_reached"] == 0


def _edge(**kw: Any) -> GraphEdgeDTO:
    values: dict[str, Any] = {"source": "a", "target": "b", "relation": "USES", "weight": 1.0, **kw}
    return GraphEdgeDTO(**values)


def test_edge_dto_enforces_provenance() -> None:
    support = [SupportDTO(paper_id="p1", source_insight_ids=[1], target_insight_ids=[2])]
    assert _edge(evidence_insight_id=1).evidence_insight_id == 1
    assert _edge(relation="RELATED_TO", derived=True, rule="r", support=support).derived
    with pytest.raises(ValidationError, match="has no insight"):
        _edge()
    with pytest.raises(ValidationError, match="no evidence_insight_id"):
        _edge(derived=True, rule="r", support=support, evidence_insight_id=1)
    with pytest.raises(ValidationError, match="needs its rule"):
        _edge(derived=True, support=support)
    with pytest.raises(ValidationError, match="non-empty support"):
        _edge(derived=True, rule="r", support=[])
    with pytest.raises(ValidationError, match="non-empty support"):
        _edge(derived=True, rule="r")
