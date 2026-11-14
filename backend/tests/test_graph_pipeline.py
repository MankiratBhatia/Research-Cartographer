"""`build_topic_graph` end to end on a real (temporary) database, with a fake embedder."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import structlog
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

import app.pipeline.graph as graph_stage
from app.config import Settings
from app.ml.embedder import Embedder
from app.pipeline.graph import GraphError, GraphReport, build_topic_graph
from app.pipeline.rank import stored_pool
from app.storage.models import (
    AliasSource,
    Concept,
    ConceptAlias,
    ConceptKind,
    EvidenceSource,
    GraphEdge,
    Insight,
    Job,
    JobStage,
    JobStatus,
    Relation,
)
from app.storage.repositories import (
    ConceptRepository,
    GraphEdgeRepository,
    InsightContent,
    InsightKey,
    InsightRepository,
    JobAbandoned,
    JobRepository,
    NewConcept,
    PaperRepository,
    SpanRecord,
    TopicRepository,
    insight_source_hash,
    vector_from_bytes,
)
from tests.factories import make_dto

DIM = 32
PIDS = [f"2401.{n:05d}" for n in range(1, 5)]


@pytest.fixture(autouse=True)
def fresh_structlog() -> None:
    structlog.reset_defaults()


class GaussianBackend:
    """Hash-seeded Gaussian vectors: unrelated labels are nearly orthogonal."""

    dim = DIM

    def encode(self, texts: list[str], batch_size: int) -> np.ndarray:
        rows = []
        for text in texts:
            seed = int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "big")
            rows.append(np.random.default_rng(seed).standard_normal(DIM))
        return np.asarray(rows, dtype=np.float32)

    def count_truncated(self, texts: list[str]) -> int:
        return 0


def embedder() -> Embedder:
    return Embedder("fake-concepts", backend=GaussianBackend())


def settings() -> Settings:
    return Settings(_env_file=None)


def span(field: str, quote: str) -> SpanRecord:
    return SpanRecord(field, quote, EvidenceSource.ABSTRACT, 0, len(quote), 1.0)


def content(**fields: Any) -> InsightContent:
    return InsightContent(confidence=0.9, verified=True, **fields)


PAPER_1 = content(
    problem="Retrieval over long documents is slow",
    method_name="SparseRAG",
    techniques=["BM25", "dense retrieval"],
    tasks=["question answering"],
    datasets=["MS MARCO"],
    metrics=[{"name": "exact match", "value": "41.2", "dataset": "MS MARCO"}],
    builds_on=["DPR"],
    spans=[span("builds_on[0]", "SparseRAG outperforms DPR on every benchmark")],
)
PAPER_2 = content(method_name="dense passage retrieval", techniques=["BM25"])


def save(session: Session, pid: str, value: InsightContent | str) -> int:
    paper = PaperRepository(session).get_by_ids([pid])[0]
    key, source = InsightKey(pid, "v3", "m"), insight_source_hash(paper.title, paper.abstract)
    repo = InsightRepository(session)
    tokens = {"input_tokens": 1, "output_tokens": 1}
    if value == "failed":
        row = repo.save_failed(key, source, **tokens)
    elif value == "unusable":
        row = repo.save_unusable(key, source, content(), **tokens)
    else:
        assert isinstance(value, InsightContent)
        row = repo.save_ok(key, source, value, **tokens)
    session.flush()
    return row.id


def extract_job(
    session: Session, insight_ids: Sequence[int], ingest_id: str, slug: str = "rag"
) -> Job:
    topic = TopicRepository(session).get_by_slug(slug)
    assert topic is not None
    jobs = JobRepository(session)
    job = jobs.create(topic.id)
    jobs.start(job)
    jobs.update_progress(
        job,
        checkpoint={
            "search": {"paper_ids": PIDS, "source_job_id": ingest_id},
            "rank": {
                "selected": [{"paper_id": p, "score": 1.0} for p in (PIDS[1], *PIDS[::2], PIDS[3])]
            },
            "extract": {"insight_ids": list(insight_ids), "prompt_version": "v3", "model": "m"},
        },
    )
    jobs.complete(job)
    session.commit()
    return job


def seed(session: Session) -> tuple[Job, Job]:
    """Four papers, an ingest job and an extract job (ok, ok, unusable, failed)."""
    PaperRepository(session).upsert_many([make_dto(n) for n in range(1, 5)])
    topic, _ = TopicRepository(session).get_or_create("rag", "RAG", [])
    jobs = JobRepository(session)
    ingest = jobs.create(topic.id)
    jobs.start(ingest)
    jobs.update_progress(ingest, checkpoint={"search": {"paper_ids": PIDS}})
    jobs.complete(ingest)
    session.commit()
    ids = [save(session, PIDS[0], PAPER_1), save(session, PIDS[1], PAPER_2)]
    ids += [save(session, PIDS[2], "unusable"), save(session, PIDS[3], "failed")]
    return ingest, extract_job(session, ids, str(ingest.id))


def run(session: Session, **kw: Any) -> GraphReport:
    return build_topic_graph("rag", session, settings=settings(), embedder=embedder(), **kw)


def snapshot(session: Session) -> dict[str, Any]:
    concepts = session.scalars(select(Concept).order_by(Concept.label_norm)).all()
    edges = session.scalars(select(GraphEdge)).all()
    return {
        "concepts": [
            (
                c.label_norm,
                c.canonical_label,
                c.kind,
                c.mention_count,
                c.first_seen_paper_id,
                c.embedding,
            )
            for c in concepts
        ],
        "aliases": ConceptRepository(session).all_aliases(),
        "edges": sorted(
            (e.src_id, e.dst_type, e.dst_id, e.relation, e.weight, e.insight_id) for e in edges
        ),
    }


def concept(session: Session, norm: str) -> Concept:
    row = session.scalar(select(Concept).where(Concept.label_norm == norm))
    assert row is not None, norm
    return row


def count(session: Session, model: type) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


# --- the happy path -----------------------------------------------------------------


def test_builds_the_graph_and_carries_checkpoints(db_session: Session) -> None:
    ingest, extract = seed(db_session)
    report = run(db_session)

    job = db_session.get(Job, report.job_id)
    assert job is not None and job.status is JobStatus.COMPLETE and job.stage is JobStage.DONE
    cp = job.checkpoint
    assert cp["search"]["source_job_id"] == str(ingest.id)
    assert cp["rank"]["source_job_id"] == cp["extract"]["source_job_id"] == str(extract.id)
    graph = cp["graph"]
    assert graph["threshold"] == 0.98 and graph["embedding_model"] == "fake-concepts"
    real = settings().concept_aliases_path.read_bytes()
    assert graph["alias_file_sha256"] == hashlib.sha256(real).hexdigest()
    assert report.insights_used == 2
    assert report.insights_skipped == {"unusable": 1, "failed": 1}

    rows = db_session.scalars(select(GraphEdge)).all()
    assert rows and all(e.insight_id is not None for e in rows)
    assert {e.src_id for e in rows} == {PIDS[0], PIDS[1]}  # unusable and failed: nothing
    dpr = str(concept(db_session, "dense passage retrieval").id)
    p1 = {(e.relation, e.dst_id) for e in rows if e.src_id == PIDS[0]}
    assert (Relation.BUILDS_ON, dpr) in p1 and (Relation.IMPROVES, dpr) in p1
    # problem sentences and metric names never become concepts
    norms = {c.label_norm for c in db_session.scalars(select(Concept))}
    assert "retrieval over long document is slow" not in norms and "exact match" not in norms
    assert norms >= {"sparserag", "bm25", "dense retrieval", "question answering", "ms marco"}
    bm25 = concept(db_session, "bm25")
    assert (bm25.mention_count, bm25.kind, bm25.first_seen_paper_id) == (
        2,
        ConceptKind.TECHNIQUE,
        PIDS[0],
    )
    assert concept(db_session, "dense passage retrieval").kind is ConceptKind.METHOD
    vector = vector_from_bytes(bm25.embedding)
    assert vector is not None and vector.shape == (DIM,)
    # the alias file's seed aliases of a materialised concept are stored
    assert ("dpr", "dense passage retrieval") in {
        (a.alias_norm, a.label_norm) for a in ConceptRepository(db_session).all_aliases()
    }


def test_rerun_is_idempotent(db_session: Session) -> None:
    seed(db_session)
    first = run(db_session)
    before = snapshot(db_session)
    second = run(db_session)
    assert snapshot(db_session) == before
    assert second.concepts_new == 0 and second.aliases_written == 0
    assert second.edges_deleted == second.edges_written == first.edges_written
    assert concept(db_session, "bm25").mention_count == 2  # recomputed, not incremented


def test_make_rank_still_finds_its_pool_after_a_graph_job(db_session: Session) -> None:
    seed(db_session)
    run(db_session)
    pool = stored_pool(db_session, "rag")
    assert [p.id for p in pool.papers] == PIDS


# --- re-extraction ------------------------------------------------------------------


def test_reextracted_insight_replaces_its_papers_edges(db_session: Session) -> None:
    ingest, _ = seed(db_session)
    run(db_session)
    new_1 = save(db_session, PIDS[0], content(techniques=["BM25"]))  # a new row, a new id
    new_2 = save(db_session, PIDS[1], "unusable")
    db_session.commit()
    orphaned = db_session.scalar(
        select(func.count()).select_from(GraphEdge).where(GraphEdge.insight_id.is_(None))
    )
    assert orphaned  # the database set the old provenance to NULL: the case under test
    old = [i for i in db_session.scalars(select(Insight.id)) if i not in (new_1, new_2)]
    extract_job(db_session, [new_1, new_2, *old], str(ingest.id))

    run(db_session)
    rows = db_session.scalars(select(GraphEdge)).all()
    assert all(e.insight_id is not None for e in rows)
    assert {(e.src_id, e.dst_id, e.insight_id) for e in rows} == {
        (PIDS[0], str(concept(db_session, "bm25").id), new_1)
    }
    assert concept(db_session, "bm25").mention_count == 1
    assert concept(db_session, "dense retrieval").mention_count == 0  # touched by the delete
    assert concept(db_session, "dense retrieval").first_seen_paper_id is None


# --- stored vectors and conflicts ---------------------------------------------------


def test_wrong_dimension_vector_is_recomputed_and_rewritten(db_session: Session) -> None:
    seed(db_session)
    ConceptRepository(db_session).add_many(
        [NewConcept("bm25", "BM25", ConceptKind.TECHNIQUE, np.ones(3, np.float32))]
    )
    db_session.commit()
    report = run(db_session)
    assert report.vectors_rewritten == 1
    vector = vector_from_bytes(concept(db_session, "bm25").embedding)
    assert vector is not None and vector.shape == (DIM,)


def test_seed_conflicts_are_counted_and_left_alone(db_session: Session) -> None:
    seed(db_session)
    ConceptRepository(db_session).add_many(
        [NewConcept("dpr", "DPR", ConceptKind.METHOD, np.ones(DIM, np.float32))]
    )
    db_session.commit()
    report = run(db_session)
    assert report.seed_conflicts == 1 and report.warnings
    assert concept(db_session, "dpr").canonical_label == "DPR"


# --- refusals, failures and reaping -------------------------------------------------


def test_needs_an_extract_checkpoint(db_session: Session) -> None:
    PaperRepository(db_session).upsert_many([make_dto(1)])
    topic, _ = TopicRepository(db_session).get_or_create("rag", "RAG", [])
    jobs = JobRepository(db_session)
    ingest = jobs.create(topic.id)
    jobs.start(ingest)
    jobs.update_progress(ingest, checkpoint={"search": {"paper_ids": [PIDS[0]]}})
    jobs.complete(ingest)
    db_session.commit()
    with pytest.raises(GraphError, match="make extract"):
        run(db_session)
    assert count(db_session, Job) == 1
    assert jobs.find_active_for_topic(topic.id) is None


def test_needs_an_ingested_topic(db_session: Session) -> None:
    with pytest.raises(GraphError, match="make ingest"):
        run(db_session)
    assert count(db_session, Job) == 0


def test_failure_mid_write_rolls_back_and_fails_the_job(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(db_session)
    original = GraphEdgeRepository.replace_for_papers

    def explode(self: GraphEdgeRepository, *args: Any, **kwargs: Any) -> Any:
        original(self, *args, **kwargs)  # edges and concepts are flushed, not committed
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(GraphEdgeRepository, "replace_for_papers", explode)
    with pytest.raises(RuntimeError, match="disk on fire"):
        run(db_session)
    job = db_session.scalars(select(Job).order_by(Job.started_at.desc())).first()
    assert job is not None and job.status is JobStatus.FAILED
    assert job.error_type == "RuntimeError" and "graph" not in job.checkpoint
    assert count(db_session, Concept) == count(db_session, GraphEdge) == 0
    assert count(db_session, ConceptAlias) == 0


def test_reaped_job_writes_nothing(
    db_session: Session, db_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(db_session)
    real_build = graph_stage.build_graph

    def reaped_meanwhile(*args: Any, **kwargs: Any) -> Any:
        result = real_build(*args, **kwargs)
        with Session(db_engine) as other:
            jobs = JobRepository(other)
            topic = TopicRepository(other).get_by_slug("rag")
            assert topic is not None
            active = jobs.find_active_for_topic(topic.id)
            assert active is not None
            jobs.fail(active, "Abandoned", "reaped by another worker")
            other.commit()
        return result

    monkeypatch.setattr(graph_stage, "build_graph", reaped_meanwhile)
    with pytest.raises(JobAbandoned):
        run(db_session)
    job = db_session.scalars(select(Job).order_by(Job.started_at.desc())).first()
    assert job is not None and job.status is JobStatus.FAILED and job.error_type == "Abandoned"
    assert count(db_session, Concept) == count(db_session, GraphEdge) == 0


# --- review fixes: provenance sweep, alias/concept collisions, cancellation ----------


def test_rebuilding_a_topic_clears_edges_orphaned_by_another_topics_reextraction(
    db_session: Session,
) -> None:
    seed(db_session)  # topic A ("rag"): papers 1 and 2 are ok
    run(db_session)
    dense = concept(db_session, "dense retrieval")
    assert dense.mention_count == 1 and dense.kind is ConceptKind.TECHNIQUE

    # Topic B ("gnn") re-extracts paper 1: a new insight row; A's checkpoint still lists
    # the deleted one, so paper 1 is outside A's replacement scope.
    topic_b, _ = TopicRepository(db_session).get_or_create("gnn", "GNN", [])
    jobs = JobRepository(db_session)
    ingest_b = jobs.create(topic_b.id)
    jobs.start(ingest_b)
    jobs.update_progress(ingest_b, checkpoint={"search": {"paper_ids": PIDS}})
    jobs.complete(ingest_b)
    db_session.commit()
    new_1 = save(db_session, PIDS[0], content(datasets=["MS MARCO"]))
    db_session.commit()
    extract_job(db_session, [new_1], str(ingest_b.id), slug="gnn")
    nulls = select(func.count()).select_from(GraphEdge).where(GraphEdge.insight_id.is_(None))
    assert db_session.scalar(nulls)  # orphaned by B's re-extraction

    report = build_topic_graph("rag", db_session, settings=settings(), embedder=embedder())
    assert db_session.scalar(nulls) == 0
    assert report.edges_without_provenance_deleted > 0
    job = db_session.get(Job, report.job_id)
    assert job is not None
    assert job.checkpoint["graph"]["edges_without_provenance_deleted"] == (
        report.edges_without_provenance_deleted
    )
    assert report.insights_skipped == {"missing": 1, "unusable": 1, "failed": 1}
    # concepts only paper 1 used were recomputed through the sweep
    dense = concept(db_session, "dense retrieval")
    assert (dense.mention_count, dense.first_seen_paper_id) == (0, None)
    sparse = concept(db_session, "sparserag")
    assert sparse.mention_count == 0 and sparse.kind is ConceptKind.METHOD  # stored kind kept
    bm25 = concept(db_session, "bm25")
    assert (bm25.mention_count, bm25.first_seen_paper_id) == (1, PIDS[1])
    assert {e.src_id for e in db_session.scalars(select(GraphEdge))} == {PIDS[1]}


def _alias_file(tmp_path: Path, concepts: str) -> Path:
    path = tmp_path / "aliases.yaml"
    path.write_text(f"version: 1\nconcepts:\n{concepts}")
    return path


def test_removed_seed_alias_that_becomes_a_concept_is_deleted(
    db_session: Session, tmp_path: Path
) -> None:
    seed(db_session)
    repo = ConceptRepository(db_session)
    rows = repo.add_many(
        [NewConcept("okapi", "Okapi", ConceptKind.TECHNIQUE, np.ones(DIM, np.float32))]
    )
    repo.upsert_aliases([("bm25", rows["okapi"].id, AliasSource.SEED)])  # no longer in the file
    db_session.commit()
    path = _alias_file(tmp_path, "  large language model: [LLM]\n")

    first = run(db_session, alias_path=path)
    assert first.seed_conflicts == 1 and first.aliases_deleted == 1
    assert concept(db_session, "bm25").mention_count == 2
    assert "bm25" not in {a.alias_norm for a in repo.all_aliases()}
    second = run(db_session, alias_path=path)  # seeding no longer sees a collision
    assert second.seed_conflicts == 0 and second.aliases_deleted == 0


def test_cluster_alias_later_made_a_canonical_is_deleted(
    db_session: Session, tmp_path: Path
) -> None:
    seed(db_session)
    repo = ConceptRepository(db_session)
    rows = repo.add_many(
        [NewConcept("sparse ir", "sparse IR", ConceptKind.TECHNIQUE, np.ones(DIM, np.float32))]
    )
    repo.upsert_aliases([("bm25", rows["sparse ir"].id, AliasSource.CLUSTER)])  # an old merge
    db_session.commit()
    path = _alias_file(tmp_path, "  BM25: [Okapi BM25]\n")

    first = run(db_session, alias_path=path)
    assert first.aliases_deleted == 1
    assert concept(db_session, "bm25").canonical_label == "BM25"
    assert {(a.alias_norm, a.label_norm) for a in repo.all_aliases()} == {("okapi bm25", "bm25")}
    second = run(db_session, alias_path=path)
    assert second.seed_conflicts == 0 and second.aliases_deleted == 0


def test_keyboard_interrupt_cancels_the_job_and_writes_nothing(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(db_session)

    def interrupted(*args: Any, **kwargs: Any) -> Any:
        raise KeyboardInterrupt

    monkeypatch.setattr(graph_stage, "build_graph", interrupted)
    with pytest.raises(KeyboardInterrupt):
        run(db_session)
    job = db_session.scalars(select(Job).order_by(Job.started_at.desc())).first()
    assert job is not None and job.status is JobStatus.CANCELLED
    assert count(db_session, Concept) == count(db_session, GraphEdge) == 0
