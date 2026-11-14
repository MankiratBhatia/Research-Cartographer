"""Loading a topic's graph from the database (read-only), and the `make graph` CLI."""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from pathlib import Path

import pytest
import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.graph.dto import to_json
from app.graph.serialise import as_utc
from app.pipeline.graph_view import GraphNotBuilt, load_topic_graph
from app.storage.models import Concept, GraphEdge, Job, Paper, Relation
from app.storage.repositories import JobRepository, TopicRepository
from tests.test_graph_pipeline import PIDS, concept, embedder, run, seed, settings


@pytest.fixture(autouse=True)
def fresh_structlog() -> None:
    structlog.reset_defaults()


def counts(session: Session) -> tuple[int, int, int]:
    return tuple(  # type: ignore[return-value]
        session.scalar(select(func.count()).select_from(m)) or 0 for m in (Concept, GraphEdge, Job)
    )


def test_loader_serialises_the_latest_graph_and_writes_nothing(db_session: Session) -> None:
    seed(db_session)
    run(db_session)
    before = counts(db_session)
    graph = load_topic_graph("rag", db_session, settings=settings())
    assert counts(db_session) == before  # no job, no concept, no edge

    papers = [n for n in graph.nodes if n.type == "paper"]
    assert [n.id for n in papers] == [f"paper:{p}" for p in (PIDS[1], PIDS[0], PIDS[2], PIDS[3])]
    shown = {n.meta["label_norm"]: n for n in graph.nodes if n.type == "concept"}
    # bm25: two papers; the introduced methods are kept with one mention each
    assert set(shown) == {"bm25", "sparserag", "dense passage retrieval"}
    assert shown["bm25"].mention_count == 2 and shown["bm25"].kind == "technique"
    # the plan's pruning test: one local mention, not introduced -> not in the JSON...
    dense = concept(db_session, "dense retrieval")
    assert dense.label_norm not in shown
    # ...but still in the database, with its edge
    assert db_session.scalar(
        select(func.count()).select_from(GraphEdge).where(GraphEdge.dst_id == str(dense.id))
    )
    assert graph.meta["topic"] == "rag" and graph.meta["threshold"] == 0.98
    assert graph.meta["embedding_model"] == "fake-concepts"
    assert all(e.evidence_insight_id is not None for e in graph.edges if not e.derived)


def test_related_to_is_never_stored(db_session: Session) -> None:
    seed(db_session)
    run(db_session)
    load_topic_graph("rag", db_session, settings=settings())
    stored = set(db_session.scalars(select(GraphEdge.relation).distinct()))
    assert stored <= set(Relation) and "RELATED_TO" not in {r.value for r in stored}


def test_older_checkpoint_without_paper_ids_falls_back_to_insights(db_session: Session) -> None:
    seed(db_session)
    report = run(db_session)
    job = db_session.get(Job, report.job_id)
    assert job is not None
    graph_cp = dict(job.checkpoint["graph"])
    del graph_cp["paper_ids"]
    job.checkpoint = {**job.checkpoint, "graph": graph_cp}
    db_session.commit()
    papers = [
        n.id
        for n in load_topic_graph("rag", db_session, settings=settings()).nodes
        if n.type == "paper"
    ]
    assert papers == [f"paper:{PIDS[1]}", f"paper:{PIDS[0]}"]  # the ok insights' papers


def test_no_graph_build_is_a_typed_error(db_session: Session) -> None:
    with pytest.raises(GraphNotBuilt, match="make ingest"):
        load_topic_graph("rag", db_session, settings=settings())
    seed(db_session)  # extracted, but never graphed
    with pytest.raises(GraphNotBuilt, match="make graph"):
        load_topic_graph("rag", db_session, settings=settings())


def test_cli_builds_prints_and_writes_json(db_session: Session, tmp_path: Path) -> None:
    from scripts.graph import run as cli_run

    seed(db_session)
    text, path = cli_run(
        "rag", db_session, out_dir=tmp_path / "out", settings=settings(), embedder=embedder()
    )
    assert path == tmp_path / "out" / "rag.graph.json"
    assert "(no LLM calls)" in text
    assert "nodes: 4 papers, 3 concepts" in text
    assert "pruned 3" in text and "capped 0" in text
    assert "0 without provenance" in text
    assert "       2 technique    BM25" in text
    data = json.loads(path.read_text())
    assert len(data["nodes"]) == 7
    assert path.read_text() == to_json(load_topic_graph("rag", db_session, settings=settings()))


def test_as_of_is_the_graph_jobs_finish_time_and_naive_dates_size_papers(
    db_session: Session,
) -> None:
    seed(db_session)
    report = run(db_session)
    paper = db_session.get(Paper, PIDS[1])
    assert paper is not None
    paper.citation_count = 30
    db_session.commit()
    db_session.expire_all()
    stored = db_session.get(Paper, PIDS[1])
    assert stored is not None and stored.published_at is not None
    assert stored.published_at.tzinfo is None  # SQLite hands back naive datetimes

    graph = load_topic_graph("rag", db_session, settings=settings())
    job = db_session.get(Job, report.job_id)
    assert job is not None and job.finished_at is not None
    finished = as_utc(job.finished_at)
    assert graph.meta["as_of"] == finished.isoformat()
    node = next(n for n in graph.nodes if n.id == f"paper:{PIDS[1]}")
    years = max((finished - as_utc(stored.published_at)).days / 365.25, 1.0)
    assert node.meta["size_basis"] == "citations_per_year"
    assert node.size == round(math.log1p(30 / years), 6)
    again = load_topic_graph("rag", db_session, settings=settings())
    assert to_json(again) == to_json(graph)  # no wall clock involved
    later = datetime(2030, 1, 1, tzinfo=UTC)
    injected = load_topic_graph("rag", db_session, settings=settings(), as_of=later)
    assert injected.meta["as_of"] == later.isoformat()


def test_a_later_ingest_hides_the_graph_with_a_rebuild_message(db_session: Session) -> None:
    seed(db_session)
    run(db_session)
    topic = TopicRepository(db_session).get_by_slug("rag")
    assert topic is not None
    jobs = JobRepository(db_session)
    ingest = jobs.create(topic.id)
    jobs.start(ingest)
    jobs.update_progress(ingest, checkpoint={"search": {"paper_ids": PIDS}})
    jobs.complete(ingest)
    db_session.commit()
    with pytest.raises(GraphNotBuilt, match="re-ingested or re-extracted") as caught:
        load_topic_graph("rag", db_session, settings=settings())
    assert "make graph" in str(caught.value)
