"""Insights -> concepts and provenance-carrying edges (plan section 11.1, Phase 5 tests)."""

from __future__ import annotations

import random
from typing import Any

import pytest

from app.graph.builder import (
    COMPARATIVE_CUE,
    EdgeCandidate,
    EdgeDraft,
    GraphBuild,
    InsightView,
    ProvenanceError,
    UnusableInsight,
    build_graph,
    dedupe,
    mentions,
)
from app.graph.concepts import AliasRecord, AliasTable, SeedConcept, Stage
from app.storage.models import (
    AliasSource,
    ConceptKind,
    InsightStatus,
    NodeType,
    PaperType,
    Relation,
)
from tests.test_concepts import FakeEmbedder, at, table

M, T, K, D = ConceptKind.METHOD, ConceptKind.TECHNIQUE, ConceptKind.TASK, ConceptKind.DATASET
P, C = NodeType.PAPER, NodeType.CONCEPT


def view(n: int, **fields: Any) -> InsightView:
    values: dict[str, Any] = {
        "insight_id": 100 + n,
        "paper_id": f"2401.{n:05d}",
        "title": f"Paper number {n}",
        "status": InsightStatus.OK,
        "paper_type": PaperType.METHOD,
        "method_name": None,
        **fields,
    }
    return InsightView(**values)


def build(
    insights: list[InsightView],
    t: AliasTable | None = None,
    embedder: FakeEmbedder | None = None,
    **kw: Any,
) -> GraphBuild:
    return build_graph(
        insights,
        table=t or table({}),
        embedder=embedder or FakeEmbedder(),
        threshold=kw.pop("threshold", 0.86),
        **kw,
    )


def edges(b: GraphBuild) -> set[tuple[str, str, str]]:
    return {(e.src_id, e.relation.value, e.dst_id) for e in b.edges}


# --- mentions -----------------------------------------------------------------------


def test_mentions_order_and_ontology() -> None:
    insights = [
        view(2, method_name="SparseRAG", techniques=("BM25", "dense retrieval"), tasks=("QA",)),
        view(1, method_name=None, datasets=("MS MARCO",), techniques=("BM25",)),
    ]
    found = mentions(insights)
    assert [(m.label, m.kind, m.paper_id, m.insight_id, m.field) for m in found] == [
        ("SparseRAG", M, "2401.00002", 102, "method_name"),
        ("BM25", T, "2401.00002", 102, "techniques[0]"),
        ("dense retrieval", T, "2401.00002", 102, "techniques[1]"),
        ("QA", K, "2401.00002", 102, "tasks[0]"),
        ("BM25", T, "2401.00001", 101, "techniques[0]"),
        ("MS MARCO", D, "2401.00001", 101, "datasets[0]"),
    ]


@pytest.mark.parametrize("status", [InsightStatus.UNUSABLE, InsightStatus.FAILED])
def test_unusable_and_failed_insights_are_rejected(status: InsightStatus) -> None:
    bad = view(1, status=status, method_name="X")
    with pytest.raises(UnusableInsight, match=status.value):
        mentions([bad])
    with pytest.raises(UnusableInsight):
        build([view(2, method_name="Y"), bad])


def test_duplicate_insight_or_paper_is_rejected() -> None:
    with pytest.raises(ValueError, match="passed twice"):
        mentions([view(1), view(1)])
    with pytest.raises(ValueError, match="more than one insight"):
        mentions([view(1), view(1, insight_id=999)])


def test_only_the_four_concept_fields_exist_on_the_view() -> None:
    # problem, metrics, contributions, limitations and novelty_claim are not even carried
    names = set(InsightView.__dataclass_fields__)
    for excluded in ("problem", "metrics", "contributions", "limitations", "novelty_claim"):
        assert excluded not in names


# --- concept edges ------------------------------------------------------------------


def test_concept_edges_by_field() -> None:
    b = build(
        [
            view(
                1,
                method_name="SparseRAG",
                techniques=("BM25",),
                tasks=("question answering",),
                datasets=("MS MARCO",),
            )
        ]
    )
    assert edges(b) == {
        ("2401.00001", "INTRODUCES", "sparserag"),
        ("2401.00001", "USES", "bm25"),
        ("2401.00001", "ADDRESSES", "question answering"),
        ("2401.00001", "EVALUATES_ON", "ms marco"),
    }
    assert all(e.insight_id == 101 and e.weight == 1 for e in b.edges)
    assert b.edges_by_relation == {
        Relation.INTRODUCES: 1,
        Relation.USES: 1,
        Relation.ADDRESSES: 1,
        Relation.EVALUATES_ON: 1,
    }


def test_survey_techniques_are_surveys_not_uses() -> None:
    b = build([view(1, paper_type=PaperType.SURVEY, techniques=("BM25", "DPR"))])
    assert {e.relation for e in b.edges} == {Relation.SURVEYS}
    assert len(b.edges) == 2


def test_dropped_labels_give_no_edge_and_are_counted() -> None:
    b = build([view(1, method_name="---", techniques=("BM25", "()"))])
    assert edges(b) == {("2401.00001", "USES", "bm25")}
    assert b.dropped_labels == 2


def test_same_label_as_method_and_technique_is_one_concept_two_edges() -> None:
    b = build(
        [view(1, method_name="Retentive Network"), view(2, techniques=("retentive networks",))]
    )
    assert edges(b) == {
        ("2401.00001", "INTRODUCES", "retentive network"),
        ("2401.00002", "USES", "retentive network"),
    }
    assert len(b.new_concepts) == 1


# --- dedupe and provenance ----------------------------------------------------------


def test_same_relation_from_two_insights_is_one_edge_of_weight_two() -> None:
    a = EdgeCandidate(P, "2401.00001", C, "bm25", Relation.USES, 7)
    b = EdgeCandidate(P, "2401.00001", C, "bm25", Relation.USES, 9)
    other = EdgeCandidate(P, "2401.00001", C, "bm25", Relation.SURVEYS, 9)
    assert dedupe([a, b, other]) == [
        EdgeDraft(P, "2401.00001", C, "bm25", Relation.USES, 7, 2),
        EdgeDraft(P, "2401.00001", C, "bm25", Relation.SURVEYS, 9, 1),
    ]


def test_two_mentions_of_one_concept_in_an_insight_collapse() -> None:
    b = build([view(1, techniques=("Transformers", "transformer"))])
    assert [(e.dst_id, e.weight, e.insight_id) for e in b.edges] == [("transformer", 2, 101)]


@pytest.mark.parametrize("bad", [None, "101", 1.0, True])
def test_edges_cannot_be_built_without_an_integer_insight_id(bad: Any) -> None:
    with pytest.raises(ProvenanceError):
        EdgeCandidate(P, "p", C, "c", Relation.USES, bad)
    with pytest.raises(ProvenanceError):
        EdgeDraft(P, "p", C, "c", Relation.USES, bad, 1)
    with pytest.raises(ProvenanceError):
        mentions([view(1, insight_id=bad)])


_LABELS = ["BM25", "DPR", "LLM", "dense retrieval", "Transformers", "---", "QA", "MS MARCO"]


def _random_insight(rng: random.Random, n: int, titles: list[str]) -> InsightView:
    pick = lambda k: tuple(rng.choice(_LABELS) for _ in range(rng.randint(0, k)))  # noqa: E731
    builds_on = tuple(rng.choice(_LABELS + titles) for _ in range(rng.randint(0, 3)))
    return view(
        n,
        insight_id=rng.randint(1, 10**6) * 100 + n,
        title=titles[n - 1],
        paper_type=rng.choice(list(PaperType)),
        method_name=rng.choice([None, *_LABELS]),
        techniques=pick(4),
        tasks=pick(2),
        datasets=pick(2),
        builds_on=builds_on,
        builds_on_quotes=tuple(
            (rng.choice(["it outperforms the baseline", "we extend it"]),) for _ in builds_on
        ),
    )


@pytest.mark.parametrize("seed", range(10))
def test_every_edge_has_provenance_from_its_source_paper(seed: int) -> None:
    rng = random.Random(seed)
    titles = [f"A study of topic {i}" for i in range(1, 9)]
    insights = [_random_insight(rng, n, titles) for n in range(1, 9)]
    b = build(insights, table({"large language model": ["LLM"]}))
    by_id = {v.insight_id: v for v in insights}
    keys = {r.key for r in b.resolutions if r.key}
    for e in b.edges:
        assert isinstance(e.insight_id, int) and e.insight_id in by_id
        assert by_id[e.insight_id].paper_id == e.src_id
        assert e.src_type is P
        assert e.dst_id in keys or e.dst_type is P
    assert sum(e.weight for e in b.edges) >= len(b.edges)


# --- builds_on ----------------------------------------------------------------------


def test_builds_on_a_title_links_paper_to_paper() -> None:
    b = build(
        [
            view(1, builds_on=("Paper Number 2",)),
            view(2, title="Paper number 2"),
        ]
    )
    assert edges(b) == {("2401.00001", "BUILDS_ON", "2401.00002")}
    assert b.new_concepts == ()  # builds_on never creates a concept


def test_builds_on_own_title_or_own_method_is_a_dropped_self_reference() -> None:
    b = build([view(1, method_name="SparseRAG", builds_on=("Paper number 1", "SparseRAG"))])
    assert edges(b) == {("2401.00001", "INTRODUCES", "sparserag")}
    assert b.self_references == 2


def test_builds_on_an_existing_concept_by_exact_or_alias_lookup() -> None:
    t = table({"large language model": ["LLM"]})
    b = build(
        [
            view(1, method_name="SparseRAG", techniques=("large language model",)),
            view(2, builds_on=("sparse rag", "SparseRAG", "LLMs")),
        ],
        t,
    )
    assert ("2401.00002", "BUILDS_ON", "sparserag") in edges(b)
    assert ("2401.00002", "BUILDS_ON", "large language model") in edges(b)
    assert b.unresolved_builds_on[0].text == "sparse rag"  # a near miss is not resolved


def test_builds_on_through_a_seeded_learned_alias() -> None:
    b = build(
        [view(1, builds_on=("SPLADE",))],
        concepts=[SeedConcept("sparse retrieval", "sparse retrieval", T)],
        aliases=[AliasRecord("splade", "sparse retrieval", AliasSource.CLUSTER)],
    )
    assert edges(b) == {("2401.00001", "BUILDS_ON", "sparse retrieval")}


def test_builds_on_a_file_concept_that_does_not_exist_yet_is_unresolved() -> None:
    b = build([view(1, builds_on=("LLM",))], table({"large language model": ["LLM"]}))
    assert edges(b) == set()
    assert [u.text for u in b.unresolved_builds_on] == ["LLM"]


def test_builds_on_never_goes_through_the_embedding_stage() -> None:
    emb = FakeEmbedder({"dense retrieval": at(0), "dense retrievers": at(1)})
    b = build(
        [view(1, techniques=("dense retrieval",), builds_on=("dense retrievers",))], embedder=emb
    )
    assert ("2401.00001", "BUILDS_ON", "dense retrieval") not in edges(b)
    assert len(b.unresolved_builds_on) == 1
    assert "dense retrievers" not in emb.encoded


def test_improves_only_with_a_comparative_cue_in_the_evidence() -> None:
    insights = [
        view(1, method_name="BM25"),
        view(2, method_name="DPR"),
        view(
            3,
            builds_on=("BM25", "DPR", "Paper number 1"),
            builds_on_quotes=(
                ("our model outperforms BM25 by 3 points",),
                ("we extend DPR with sparse features",),
                ("it is better than paper one",),
            ),
        ),
    ]
    got = edges(build(insights))
    assert ("2401.00003", "IMPROVES", "bm25") in got
    assert ("2401.00003", "BUILDS_ON", "bm25") in got
    assert ("2401.00003", "BUILDS_ON", "dpr") in got
    assert ("2401.00003", "IMPROVES", "dpr") not in got
    assert ("2401.00003", "BUILDS_ON", "2401.00001") in got  # paper targets: no IMPROVES
    assert not any(rel == "IMPROVES" and dst == "2401.00001" for _s, rel, dst in got)


@pytest.mark.parametrize(
    ("quote", "cue"),
    [
        ("It outperforms DPR.", True),
        ("which was outperformed", True),
        ("It improves on BM25", True),
        ("improved upon prior work", True),
        ("and surpasses it", True),
        ("better than BM25", True),
        ("Superior to all baselines", True),
        ("exceeds the baseline", True),
        ("an improvement over BM25", False),
        ("it underperforms", False),
        ("an unsurpassed method", False),
        ("we use BM25", False),
    ],
)
def test_comparative_cue_list(quote: str, cue: bool) -> None:
    assert bool(COMPARATIVE_CUE.search(quote)) is cue


# --- reporting ----------------------------------------------------------------------


def test_build_reports_stages_and_new_records() -> None:
    emb = FakeEmbedder({"dense retrieval": at(0), "dense retriever model": at(10)})
    b = build(
        [view(1, techniques=("dense retrieval", "dense retriever model", "LLM", "--"))],
        table({"large language model": ["LLM"]}),
        emb,
    )
    assert b.stage_counts == {Stage.NEW: 1, Stage.EMBEDDING: 1, Stage.ALIAS: 1, Stage.DROPPED: 1}
    assert {c.key for c in b.new_concepts} == {"dense retrieval", "large language model"}
    assert set(b.computed_vectors) == {"dense retrieval", "large language model"}
    assert AliasRecord("dense retriever model", "dense retrieval", AliasSource.CLUSTER) in (
        b.new_aliases
    )
    assert edges(b) == {
        ("2401.00001", "USES", "dense retrieval"),
        ("2401.00001", "USES", "large language model"),
    }
    assert [e.weight for e in b.edges if e.dst_id == "dense retrieval"] == [2]
