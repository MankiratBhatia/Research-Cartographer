"""ConceptRepository and GraphEdgeRepository on a real migrated SQLite database."""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.storage.models import (
    AliasSource,
    Concept,
    ConceptKind,
    GraphEdge,
    Insight,
    NodeType,
    Paper,
    Relation,
)
from app.storage.repositories import (
    ConceptRepository,
    EdgeRecord,
    GraphEdgeRepository,
    InsightContent,
    InsightKey,
    InsightRepository,
    MissingProvenance,
    NewConcept,
    PaperRepository,
    StoredAlias,
    insight_source_hash,
    vector_from_bytes,
    vector_to_bytes,
)
from tests.factories import BASE_TIME, make_dto

P, C = NodeType.PAPER, NodeType.CONCEPT


def papers_and_insights(session: Session, count: int = 4) -> dict[str, int]:
    """Papers 1..count (published on consecutive days) with one ok insight each."""
    dtos = [make_dto(n) for n in range(1, count + 1)]
    PaperRepository(session).upsert_many(dtos)
    repo = InsightRepository(session)
    ids: dict[str, int] = {}
    for d in dtos:
        row = repo.save_ok(
            InsightKey(d.id, "v", "m"),
            insight_source_hash(d.title, d.abstract),
            InsightContent(confidence=0.9, verified=True),
            input_tokens=1,
            output_tokens=1,
        )
        session.flush()
        ids[d.id] = row.id
    return ids


def vec(*values: float) -> np.ndarray:
    return np.asarray(values, dtype=np.float32)


def concepts(session: Session, *norms: str, kind: ConceptKind = ConceptKind.TECHNIQUE) -> list[int]:
    rows = ConceptRepository(session).add_many(
        NewConcept(n, n.title(), kind, vec(1, 0)) for n in norms
    )
    return [rows[n].id for n in norms]


def edge(paper: str, concept: int, relation: Relation, insight: int | None) -> EdgeRecord:
    return EdgeRecord(P, paper, C, str(concept), relation, 1.0, insight)


def test_vector_bytes_are_float32_little_endian() -> None:
    blob = vector_to_bytes(np.asarray([1.0, -2.5], dtype=np.float64))
    assert blob == np.asarray([1.0, -2.5], dtype="<f4").tobytes()
    back = vector_from_bytes(blob)
    assert back is not None and back.dtype == np.float32 and back.tolist() == [1.0, -2.5]
    assert vector_from_bytes(None) is None and vector_from_bytes(b"abc") is None
    with pytest.raises(ValueError):
        vector_to_bytes(np.zeros((2, 2)))


def test_concepts_and_aliases_round_trip(db_session: Session) -> None:
    repo = ConceptRepository(db_session)
    a, b = concepts(db_session, "bm25", "dense retrieval")
    assert [c.label_norm for c in repo.all()] == ["bm25", "dense retrieval"]
    assert vector_from_bytes(repo.all()[0].embedding).tolist() == [1.0, 0.0]  # type: ignore[union-attr]

    assert (
        repo.upsert_aliases([("okapi bm25", a, AliasSource.SEED), ("dpr", a, AliasSource.CLUSTER)])
        == 2
    )
    repo.upsert_aliases([("dpr", b, AliasSource.CLUSTER)])  # repointed, not duplicated
    assert repo.all_aliases() == [
        StoredAlias("dpr", "dense retrieval", AliasSource.CLUSTER),
        StoredAlias("okapi bm25", "bm25", AliasSource.SEED),
    ]
    repo.set_vector(repo.all()[1], vec(0, 1, 0))
    assert vector_from_bytes(repo.all()[1].embedding).tolist() == [0.0, 1.0, 0.0]  # type: ignore[union-attr]
    assert set(repo.by_label_norm(["bm25", "nope"])) == {"bm25"}
    with pytest.raises(ValueError, match="twice"):
        repo.add_many(
            [
                NewConcept("x", "x", ConceptKind.TASK, vec(1)),
                NewConcept("x", "x", ConceptKind.TASK, vec(1)),
            ]
        )


def test_label_norm_is_unique(db_session: Session) -> None:
    concepts(db_session, "bm25")
    with pytest.raises(IntegrityError):
        concepts(db_session, "bm25")


def test_replace_for_papers_deletes_then_inserts(db_session: Session) -> None:
    ins = papers_and_insights(db_session)
    a, b, c = concepts(db_session, "a", "b", "c")
    edges = GraphEdgeRepository(db_session)
    first = edges.replace_for_papers(
        ["2401.00001", "2401.00002"],
        [
            edge("2401.00001", a, Relation.USES, ins["2401.00001"]),
            edge("2401.00002", b, Relation.USES, ins["2401.00002"]),
            EdgeRecord(
                P, "2401.00002", P, "2401.00001", Relation.BUILDS_ON, 1.0, ins["2401.00002"]
            ),
        ],
    )
    assert (first.deleted, first.inserted, first.touched_concept_ids) == (0, 3, frozenset({a, b}))

    again = edges.replace_for_papers(
        ["2401.00001"], [edge("2401.00001", c, Relation.USES, ins["2401.00001"])]
    )
    assert (again.deleted, again.inserted, again.touched_concept_ids) == (1, 1, frozenset({a, c}))
    got = {(e.src_id, e.dst_id) for e in edges.for_papers(["2401.00001", "2401.00002"])}
    assert got == {("2401.00001", str(c)), ("2401.00002", str(b)), ("2401.00002", "2401.00001")}
    assert edges.for_papers(["2401.00003"]) == []


def test_replace_refuses_edges_without_provenance_or_outside_scope(db_session: Session) -> None:
    ins = papers_and_insights(db_session)
    (a,) = concepts(db_session, "a")
    edges = GraphEdgeRepository(db_session)
    with pytest.raises(MissingProvenance):
        edges.replace_for_papers(["2401.00001"], [edge("2401.00001", a, Relation.USES, None)])
    with pytest.raises(ValueError, match="outside"):
        edges.replace_for_papers(
            ["2401.00001"], [edge("2401.00002", a, Relation.USES, ins["2401.00002"])]
        )
    assert db_session.scalar(select(func.count()).select_from(GraphEdge)) == 0


def test_recompute_counts_kind_and_first_seen(db_session: Session) -> None:
    ins = papers_and_insights(db_session)
    a, b, c = concepts(db_session, "a", "b", "c", kind=ConceptKind.PROBLEM)
    p1, p2, p3, p4 = (f"2401.{n:05d}" for n in range(1, 5))
    edges = GraphEdgeRepository(db_session)
    edges.replace_for_papers(
        [p1, p2, p3, p4],
        [
            # a: p3 introduces it AND uses it (two kinds, one paper); p4 uses it -> technique 2
            edge(p3, a, Relation.INTRODUCES, ins[p3]),
            edge(p3, a, Relation.USES, ins[p3]),
            edge(p4, a, Relation.SURVEYS, ins[p4]),
            # b: one task paper, one dataset paper -> tie -> task (declared first)
            edge(p2, b, Relation.EVALUATES_ON, ins[p2]),
            edge(p1, b, Relation.ADDRESSES, ins[p1]),
            # c: only kindless relations -> keeps its stored kind
            edge(p2, c, Relation.BUILDS_ON, ins[p2]),
            edge(p2, c, Relation.IMPROVES, ins[p2]),
        ],
    )
    repo = ConceptRepository(db_session)
    repo.recompute([a, b, c])
    repo.recompute([a, b, c])  # recomputed, never incremented
    rows = {r.label_norm: r for r in repo.all()}
    assert (rows["a"].mention_count, rows["a"].kind, rows["a"].first_seen_paper_id) == (
        2,
        ConceptKind.TECHNIQUE,
        p3,
    )
    assert (rows["b"].mention_count, rows["b"].kind, rows["b"].first_seen_paper_id) == (
        2,
        ConceptKind.TASK,
        p1,
    )
    assert (rows["c"].mention_count, rows["c"].kind) == (1, ConceptKind.PROBLEM)


def test_recompute_first_seen_ties_and_unknown_dates(db_session: Session) -> None:
    ins = papers_and_insights(db_session, 3)
    for n, published in ((1, None), (2, 9), (3, 9)):
        paper = db_session.get(Paper, f"2401.{n:05d}")
        assert paper is not None
        paper.published_at = None if published is None else BASE_TIME + timedelta(days=published)
    db_session.flush()
    (a,) = concepts(db_session, "a")
    ids = [f"2401.{n:05d}" for n in (1, 2, 3)]
    GraphEdgeRepository(db_session).replace_for_papers(
        ids, [edge(p, a, Relation.USES, ins[p]) for p in reversed(ids)]
    )
    repo = ConceptRepository(db_session)
    repo.recompute([a])
    assert repo.all()[0].first_seen_paper_id == "2401.00002"  # same date: lower id; NULL last
    GraphEdgeRepository(db_session).replace_for_papers(ids, [])
    repo.recompute([a])
    row = db_session.get(Concept, a)
    assert row is not None and (row.mention_count, row.first_seen_paper_id) == (0, None)


def test_delete_without_provenance_and_delete_aliases(db_session: Session) -> None:
    ins = papers_and_insights(db_session)
    a, b = concepts(db_session, "a", "b")
    edges = GraphEdgeRepository(db_session)
    edges.replace_for_papers(
        ["2401.00001", "2401.00002"],
        [
            edge("2401.00001", a, Relation.USES, ins["2401.00001"]),
            edge("2401.00002", b, Relation.USES, ins["2401.00002"]),
        ],
    )
    db_session.commit()
    insight = db_session.get(Insight, ins["2401.00001"])
    db_session.delete(insight)  # the foreign key sets the edge's provenance to NULL
    db_session.commit()
    db_session.expire_all()
    assert edges.delete_without_provenance() == (1, frozenset({a}))
    assert [e.dst_id for e in edges.for_papers(["2401.00001", "2401.00002"])] == [str(b)]
    assert edges.delete_without_provenance() == (0, frozenset())

    repo = ConceptRepository(db_session)
    repo.upsert_aliases([("x", a, AliasSource.CLUSTER), ("y", b, AliasSource.SEED)])
    assert repo.delete_aliases(["x", "z", "x"]) == 1
    assert [s.alias_norm for s in repo.all_aliases()] == ["y"]
