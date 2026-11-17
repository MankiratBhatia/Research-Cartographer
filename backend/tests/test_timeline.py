"""The timeline (plan section 12.4, A52): year buckets and landscape-local new concepts."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from app.graph.dto import GraphDTO, GraphEdgeDTO, GraphNodeDTO, SupportDTO
from app.graph.serialise import concept_node_id, paper_node_id
from app.landscape.dto import ConceptRefDTO
from app.landscape.timeline import (
    CONCEPT_PREFIX,
    PAPER_PREFIX,
    TOP_PAPERS,
    TimelinePaper,
    build_timeline,
)


def pid(n: int) -> str:
    return f"2401.{n:05d}"


def paper_node(n: int, year: int | None = None) -> GraphNodeDTO:
    return GraphNodeDTO(id=paper_node_id(pid(n)), type="paper", label=f"P{n}", size=1.0, year=year)


def concept_node(c: int, label: str | None = None) -> GraphNodeDTO:
    return GraphNodeDTO(
        id=concept_node_id(c),
        type="concept",
        label=label or f"concept {c}",
        kind="method",
        size=1.0,
    )


def mention(n: int, c: int, relation: str = "USES", insight: int = 1) -> GraphEdgeDTO:
    return GraphEdgeDTO(
        source=paper_node_id(pid(n)),
        target=concept_node_id(c),
        relation=relation,
        weight=1.0,
        evidence_insight_id=insight,
    )


def graph(nodes: list[GraphNodeDTO], edges: list[GraphEdgeDTO]) -> GraphDTO:
    return GraphDTO(nodes=nodes, edges=edges)


EMPTY = GraphDTO(nodes=[], edges=[])


def test_node_prefixes_match_the_graph_serialiser() -> None:
    assert paper_node_id("x") == PAPER_PREFIX + "x"
    assert concept_node_id(7) == CONCEPT_PREFIX + "7"


def test_papers_across_2018_to_2026_give_every_year_and_correct_counts() -> None:
    years = [2018, 2018, 2019, 2021, 2021, 2021, 2024, 2026]  # no paper in 2020, 2022, 2023, 2025
    papers = [TimelinePaper(pid(i), i, y) for i, y in enumerate(years, start=1)]
    timeline = build_timeline(papers, EMPTY)
    assert [b.year for b in timeline.buckets] == list(range(2018, 2027))
    counts = {b.year: b.count for b in timeline.buckets}
    assert counts == {
        2018: 2,
        2019: 1,
        2020: 0,
        2021: 3,
        2022: 0,
        2023: 0,
        2024: 1,
        2025: 0,
        2026: 1,
    }
    assert sum(counts.values()) + timeline.undated == len(papers)
    empty = [b for b in timeline.buckets if b.count == 0]
    assert all(b.top_paper_ids == [] and b.new_concepts == [] for b in empty)


def test_undated_papers_are_in_no_bucket_and_counted() -> None:
    papers = [
        TimelinePaper(pid(1), 1, None),
        TimelinePaper(pid(2), 2, 2020),
        TimelinePaper(pid(3), 3, None),
    ]
    timeline = build_timeline(papers, EMPTY)
    assert timeline.undated == 2
    assert [(b.year, b.count, b.top_paper_ids) for b in timeline.buckets] == [(2020, 1, [pid(2)])]


def test_no_dated_paper_gives_an_empty_timeline() -> None:
    papers = [TimelinePaper(pid(1), 1, None), TimelinePaper(pid(2), 2, None)]
    timeline = build_timeline(papers, graph([concept_node(1)], [mention(1, 1)]))
    assert timeline.buckets == ()
    assert timeline.undated == 2


def test_no_papers_at_all() -> None:
    timeline = build_timeline([], EMPTY)
    assert timeline.buckets == () and timeline.undated == 0


def test_top_papers_are_at_most_three_by_rank_not_input_order() -> None:
    ranks = [9, 2, 7, 4, 5]
    papers = [TimelinePaper(pid(r), r, 2022) for r in ranks]
    (bucket,) = build_timeline(papers, EMPTY).buckets
    assert TOP_PAPERS == 3
    assert bucket.count == 5
    assert bucket.top_paper_ids == [pid(2), pid(4), pid(5)]


def test_new_concepts_are_placed_in_the_earliest_landscape_year_that_mentions_them() -> None:
    papers = [
        TimelinePaper(pid(1), 1, 2023),
        TimelinePaper(pid(2), 2, 2020),
        TimelinePaper(pid(3), 3, 2021),
    ]
    nodes = [paper_node(1), paper_node(2), paper_node(3), concept_node(10), concept_node(11)]
    edges = [
        mention(1, 10),
        mention(2, 10),  # the 2020 paper mentions 10 too: placed in 2020, not by rank
        mention(3, 11),
        mention(1, 11, "INTRODUCES"),
    ]
    timeline = build_timeline(papers, graph(nodes, edges))
    by_year = {b.year: b.new_concepts for b in timeline.buckets}
    assert by_year == {
        2020: [ConceptRefDTO(id=10, label="concept 10")],
        2021: [ConceptRefDTO(id=11, label="concept 11")],
        2022: [],
        2023: [],
    }


def test_global_first_seen_is_not_used_and_outside_papers_are_ignored() -> None:
    # Paper 99 is in the graph (e.g. from another topic's build) but not in the landscape,
    # and published earlier: it places nothing.
    papers = [TimelinePaper(pid(1), 1, 2024)]
    nodes = [paper_node(1), paper_node(99, 2015), concept_node(5)]
    edges = [mention(99, 5), mention(1, 5)]
    (bucket,) = build_timeline(papers, graph(nodes, edges)).buckets
    assert (bucket.year, [c.id for c in bucket.new_concepts]) == (2024, [5])


def test_only_concepts_kept_by_display_pruning_are_shown() -> None:
    # Concept 6 is reached by an edge but is not in graph.nodes (pruned): never shown.
    papers = [TimelinePaper(pid(1), 1, 2024), TimelinePaper(pid(2), 2, 2024)]
    nodes = [paper_node(1), paper_node(2), concept_node(5)]
    edges = [mention(1, 5), mention(1, 6), mention(2, 6)]
    (bucket,) = build_timeline(papers, graph(nodes, edges)).buckets
    assert [c.id for c in bucket.new_concepts] == [5]


def test_a_shown_concept_with_no_landscape_edge_is_not_new() -> None:
    papers = [TimelinePaper(pid(1), 1, 2024)]
    (bucket,) = build_timeline(papers, graph([paper_node(1), concept_node(5)], [])).buckets
    assert bucket.new_concepts == []


def test_concepts_mentioned_only_by_undated_papers_are_placed_nowhere() -> None:
    papers = [TimelinePaper(pid(1), 1, None), TimelinePaper(pid(2), 2, 2022)]
    nodes = [paper_node(1), paper_node(2), concept_node(5), concept_node(6)]
    edges = [mention(1, 5), mention(1, 6), mention(2, 6)]
    timeline = build_timeline(papers, graph(nodes, edges))
    (bucket,) = timeline.buckets
    assert [c.id for c in bucket.new_concepts] == [6]  # 6 has a dated mention; 5 has none


def test_derived_and_paper_to_paper_edges_mention_nothing() -> None:
    papers = [TimelinePaper(pid(1), 1, 2024), TimelinePaper(pid(2), 2, 2024)]
    nodes = [paper_node(1), paper_node(2), concept_node(5), concept_node(6)]
    edges = [
        GraphEdgeDTO(
            source=concept_node_id(5),
            target=concept_node_id(6),
            relation="RELATED_TO",
            weight=1.0,
            derived=True,
            rule="cooccurrence_v1",
            support=[SupportDTO(paper_id=pid(1), source_insight_ids=[1], target_insight_ids=[1])],
        ),
        GraphEdgeDTO(
            source=paper_node_id(pid(1)),
            target=paper_node_id(pid(2)),
            relation="BUILDS_ON",
            weight=1.0,
            evidence_insight_id=1,
        ),
    ]
    (bucket,) = build_timeline(papers, graph(nodes, edges)).buckets
    assert bucket.new_concepts == []


def test_new_concepts_order_by_landscape_mentions_then_id() -> None:
    papers = [TimelinePaper(pid(i), i, 2020 if i <= 3 else 2021) for i in range(1, 5)]
    nodes = [paper_node(i) for i in range(1, 5)] + [concept_node(c) for c in (3, 7, 9)]
    edges = [
        mention(1, 9),
        mention(2, 9),
        mention(4, 9),  # 9: three papers (one in 2021)
        mention(1, 7),  # 7: one paper
        mention(1, 3),  # 3: one paper
    ]
    timeline = build_timeline(papers, graph(nodes, edges))
    assert [c.id for c in timeline.buckets[0].new_concepts] == [9, 3, 7]
    assert timeline.buckets[1].new_concepts == []


def test_same_inputs_give_identical_output() -> None:
    papers = [TimelinePaper(pid(i), i, 2018 + i % 4) for i in range(1, 9)]
    nodes = [paper_node(i) for i in range(1, 9)] + [concept_node(c) for c in range(20, 26)]
    edges = [mention(i, 20 + (i * 7) % 6) for i in range(1, 9)]
    first = build_timeline(papers, graph(nodes, edges))
    again = build_timeline(list(reversed(papers)), graph(list(reversed(nodes)), edges[::-1]))
    assert first == again


@pytest.mark.parametrize(
    "papers",
    [
        [TimelinePaper(pid(1), 1, 2020), TimelinePaper(pid(1), 2, 2020)],
        [TimelinePaper(pid(1), 1, 2020), TimelinePaper(pid(2), 1, 2020)],
        [TimelinePaper(pid(1), 1, 0)],
    ],
)
def test_bad_inputs_are_refused(papers: list[TimelinePaper]) -> None:
    with pytest.raises(ValueError):
        build_timeline(papers, EMPTY)


def test_a_malformed_concept_node_id_is_refused() -> None:
    bad = GraphNodeDTO(id="concept:abc", type="concept", label="x", size=1.0)
    with pytest.raises(ValueError):
        build_timeline([TimelinePaper(pid(1), 1, 2020)], graph([bad], []))


def test_the_module_is_pure() -> None:
    path = Path(__file__).resolve().parents[1] / "app" / "landscape" / "timeline.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    modules |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    app_modules = {m for m in modules if m.startswith("app.")}
    assert all(m.startswith("app.landscape.") or m == "app.graph.dto" for m in app_modules)
    assert modules - app_modules <= {"__future__", "collections.abc", "dataclasses"}
