"""Phase 7 step S3, part B: the in-job graph and landscape stages (`build_graph_in_job`,
`build_landscape_in_job`) that a worker runs inside one claimed job, after rank and extract.

The CLI wrappers (`build_topic_graph`, `build_landscape`) are covered unchanged by
`test_graph_pipeline.py` and `test_pipeline_landscape.py`. The world is that file's (`seed`:
ten selected papers with insights and a completed extraction job); a worker job is given the
same `search`, `rank` and `extract` checkpoints, as its own stages would have written them.
Sessions bound to a lease owner stand in for worker processes; nothing reaches a provider.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import structlog
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.extraction.extractor import PURPOSE_EXTRACT, PURPOSE_REPAIR
from app.graph.serialise import as_utc
from app.landscape.dto import LandscapeDTO, to_json
from app.llm.types import FatalProviderError, LLMRequest, ProviderReply
from app.pipeline.graph import GraphError, build_graph_in_job, build_topic_graph
from app.pipeline.graph_view import load_topic_graph
from app.pipeline.landscape import (
    CHECKPOINT,
    LANDSCAPE_PURPOSES,
    InsufficientCoverage,
    LandscapeNotReady,
    LandscapeReport,
    build_landscape,
    build_landscape_in_job,
    load_landscape,
)
from app.storage.models import (
    Concept,
    ConceptAlias,
    GraphEdge,
    Job,
    JobStage,
    JobStatus,
    Landscape,
    LLMCall,
    LLMCallStatus,
)
from app.storage.repositories import (
    JobRepository,
    LeaseLost,
    LLMCallRepository,
    ReportedUsage,
    TopicRepository,
    bind_lease_owner,
    utcnow,
)
from tests.test_pipeline_in_job import migrated_engine
from tests.test_pipeline_landscape import (
    Provider,
    embedder,
    factory,
    fatal_on,
    good,
    never,
    refuse,
    seed,
    settings,
    stable,
    state,
)

A, B = "worker-a", "worker-b"


@pytest.fixture(autouse=True)
def fresh_structlog() -> None:
    structlog.reset_defaults()


@pytest.fixture
def worker_a(db_engine: Engine) -> Iterator[Session]:
    with Session(db_engine) as session:
        bind_lease_owner(session, A)
        yield session


# ------------------------------------------------------------------------- helpers
def worker_job(engine: Engine, worker: Session, owner: str, source: Job) -> uuid.UUID:
    """Queue a `rag` job (as the API would), claim it for `owner`, and record the `search`,
    `rank` and `extract` checkpoints its own earlier stages would have written: `source`'s,
    without the CLI's `source_job_id`, at stage `extract`."""
    with Session(engine) as api:
        topic, _ = TopicRepository(api).get_or_create("rag", "RAG", [])
        JobRepository(api).create(topic.id)
        api.commit()
    jobs = JobRepository(worker)
    job = jobs.claim_next(owner)
    assert job is not None
    own = {
        name: {k: v for k, v in source.checkpoint[name].items() if k != "source_job_id"}
        for name in ("search", "rank", "extract")
    }
    jobs.enter_stage(job, JobStage.EXTRACT, progress=1.0, checkpoint=own)
    worker.commit()
    return job.id


def stored(engine: Engine, job_id: uuid.UUID) -> Job:
    with Session(engine) as session:
        job = session.get(Job, job_id)
        assert job is not None
        session.expunge(job)
        return job


def graph_rows(engine: Engine) -> dict[str, Any]:
    """The global graph as comparable values (ids included: both databases insert in the
    same order)."""
    with Session(engine) as session:
        return {
            "concepts": [
                (
                    c.id,
                    c.label_norm,
                    c.canonical_label,
                    c.kind,
                    c.mention_count,
                    c.first_seen_paper_id,
                    c.embedding,
                )
                for c in session.scalars(select(Concept).order_by(Concept.id))
            ],
            "aliases": sorted(
                (a.alias_norm, a.concept_id, a.source)
                for a in session.scalars(select(ConceptAlias))
            ),
            "edges": [
                (e.src_type, e.src_id, e.dst_type, e.dst_id, e.relation, e.weight, e.insight_id)
                for e in session.scalars(
                    select(GraphEdge).where(GraphEdge.landscape_id.is_(None)).order_by(GraphEdge.id)
                )
            ],
        }


def add_extraction_calls(session: Session, job_id: uuid.UUID, n: int) -> float:
    """`n` settled extraction requests on the job, as its extract stage would have left them;
    returns their INR cost."""
    ledger = LLMCallRepository(session)
    for i in range(n):
        call = ledger.open_request(
            purpose=PURPOSE_EXTRACT if i % 2 == 0 else PURPOSE_REPAIR,
            model="claude-haiku-5-5",
            prompt_version="extract_v3",
            job_id=job_id,
            paper_id=f"2401.{i + 1:05d}",
        )
        ledger.settle(
            call,
            LLMCallStatus.OK,
            latency_ms=5,
            usage=ReportedUsage(input_tokens=10, output_tokens=10, cost_usd=0.01, cost_inr=0.8),
        )
    session.commit()
    return 0.8 * n


async def in_job(
    session: Session,
    job_id: uuid.UUID,
    config: Settings,
    answer: Callable[[LLMRequest], ProviderReply] = refuse,
    *,
    priced: bool = False,
) -> tuple[LandscapeReport, Provider]:
    provider = Provider(answer, priced=priced)
    report = await build_landscape_in_job(
        session, job_id, settings=config, make_client=factory(provider), embedder=embedder()
    )
    return report, provider


def graphed_job(engine: Engine, session: Session, worker: Session, tmp_path: Path) -> uuid.UUID:
    """A worker job that went through rank, extract and graph (the graph committed)."""
    job_id = worker_job(engine, worker, A, seed(session))
    build_graph_in_job(worker, job_id, settings=settings(tmp_path), embedder=embedder())
    worker.commit()  # the caller commits the stage's checkpoint
    return job_id


def masked_graph_meta(data: dict[str, Any]) -> dict[str, Any]:
    """Also mask what names the graph build: its job and its time (the CLI's graph job
    finished; the worker's graph was written inside a job that had not)."""
    data["graph"]["meta"]["graph_job_id"] = "<graph job>"
    data["graph"]["meta"]["as_of"] = "<graph time>"
    return data


# ---------------------------------------------------------------------------- graph
def test_build_graph_in_job_writes_what_the_cli_writes(
    db_engine: Engine, db_session: Session, worker_a: Session, tmp_path: Path
) -> None:
    cli_engine = migrated_engine(tmp_path, "cli.db")
    try:
        with Session(cli_engine) as cli:
            seed(cli)
            cli_report = build_topic_graph(
                "rag", cli, settings=settings(tmp_path), embedder=embedder()
            )
            cli_job = cli.get(Job, cli_report.job_id)
            assert cli_job is not None
            cli_graph = dict(cli_job.checkpoint["graph"])
        cli_rows = graph_rows(cli_engine)
    finally:
        cli_engine.dispose()

    job_id = worker_job(db_engine, worker_a, A, seed(db_session))
    before = utcnow()
    report = build_graph_in_job(worker_a, job_id, settings=settings(tmp_path), embedder=embedder())
    after = utcnow()

    # Not committed by the stage: neither the checkpoint nor the edges are visible yet.
    assert "graph" not in stored(db_engine, job_id).checkpoint
    assert graph_rows(db_engine)["edges"] == []
    worker_a.commit()

    job = stored(db_engine, job_id)
    assert (job.status, job.stage, job.progress) == (JobStatus.RUNNING, JobStage.GRAPH, 1.0)
    assert job.finished_at is None and job.lease_owner == A
    graph = dict(job.checkpoint["graph"])
    built_at = datetime.fromisoformat(graph.pop("built_at"))
    assert before <= built_at <= after and built_at.tzinfo is not None
    assert graph == cli_graph and "built_at" not in cli_graph
    assert graph_rows(db_engine) == cli_rows and cli_rows["edges"]
    assert (report.job_id, report.topic_slug) == (job_id, "rag")
    assert report.edges_written == cli_report.edges_written > 0
    assert report.insights_used == cli_report.insights_used == 9


def test_build_graph_in_job_needs_the_extract_and_rank_checkpoints(
    db_engine: Engine, db_session: Session, worker_a: Session, tmp_path: Path
) -> None:
    seed(db_session)
    with Session(db_engine) as api:
        topic = TopicRepository(api).get_by_slug("rag")
        assert topic is not None
        JobRepository(api).create(topic.id)
        api.commit()
    job = JobRepository(worker_a).claim_next(A)
    assert job is not None
    worker_a.commit()
    with pytest.raises(GraphError, match="no extract or rank checkpoint"):
        build_graph_in_job(worker_a, job.id, settings=settings(tmp_path), embedder=embedder())
    assert stored(db_engine, job.id).stage is JobStage.SEARCH
    assert graph_rows(db_engine)["edges"] == []


# ------------------------------------------------------------------------ landscape
async def test_build_landscape_in_job_produces_the_cli_document(
    db_engine: Engine, db_session: Session, worker_a: Session, tmp_path: Path
) -> None:
    # The CLI chain on its own database: extract job -> make graph -> make landscape.
    cli_engine = migrated_engine(tmp_path, "cli.db")
    try:
        with Session(cli_engine) as cli:
            seed(cli)
            build_topic_graph("rag", cli, settings=settings(tmp_path), embedder=embedder())
            cli_report = await build_landscape(
                "rag",
                cli,
                settings=settings(tmp_path / "cli"),
                make_client=factory(Provider(good, priced=True)),
                embedder=embedder(),
            )
            cli_job = cli.get(Job, cli_report.job_id)
            assert cli_job is not None
            cli_map = dict(cli_job.checkpoint[CHECKPOINT])
    finally:
        cli_engine.dispose()

    # One worker job: rank -> extract (with its requests) -> graph -> map.
    job_id = graphed_job(db_engine, db_session, worker_a, tmp_path)
    extraction_inr = add_extraction_calls(worker_a, job_id, 3)
    config = settings(tmp_path / "worker")
    report, provider = await in_job(worker_a, job_id, config, good, priced=True)

    # The same document, apart from ids, times and the graph build's identity.
    assert masked_graph_meta(stable(report.dto)) == masked_graph_meta(stable(cli_report.dto))
    assert report.dto.coverage["llm"] == cli_report.dto.coverage["llm"]
    assert [r.purpose for r in provider.requests] == ["label", "overview"]

    # The job is complete, from the persistence transaction, with the whole job's cost.
    job = stored(db_engine, job_id)
    assert (job.status, job.stage, job.progress) == (JobStatus.COMPLETE, JobStage.DONE, 1.0)
    landscape_inr = report.dto.coverage["llm"]["cost_inr"]
    assert landscape_inr > 0
    assert job.cost_inr == pytest.approx(extraction_inr + landscape_inr)
    record = job.checkpoint[CHECKPOINT]
    assert record["landscape_id"] == report.landscape_id and record["requests"] == 2
    assert record["inputs"]["graph_job_id"] == str(job_id)
    assert {k: v for k, v in record["inputs"].items() if k != "graph_job_id"} == {
        k: v for k, v in cli_map["inputs"].items() if k != "graph_job_id"
    }
    assert record["usable_paper_ids"] == cli_map["usable_paper_ids"]
    assert record["scoped_edges"] == cli_map["scoped_edges"] > 0

    # as_of is the graph's own time, recorded when this (then unfinished) job wrote it.
    built_at = as_utc(datetime.fromisoformat(job.checkpoint["graph"]["built_at"]))
    assert report.dto.graph.meta["as_of"] == built_at.isoformat()
    assert report.dto.graph.meta["graph_job_id"] == str(job_id)

    # The coverage counts this stage's requests only; the job holds both stages'.
    assert report.requests == 2 and report.dto.coverage["llm"]["requests"] == 2
    assert report.cost_inr == pytest.approx(landscape_inr)
    with Session(db_engine) as check:
        purposes = [
            c.purpose for c in check.scalars(select(LLMCall).where(LLMCall.job_id == job_id))
        ]
    assert len(purposes) == 5 and sorted(p for p in purposes if p in LANDSCAPE_PURPOSES) == [
        "label",
        "overview",
    ]

    # Stored, reloadable, and written to the file after the commit.
    assert load_landscape("rag", db_session) == report.dto
    out = config.data_dir / "out" / "rag.json"
    assert (
        out.read_text(encoding="utf-8")
        == to_json(report.dto)
        == to_json(LandscapeDTO.model_validate(json.loads(out.read_text(encoding="utf-8"))))
    )
    assert report.out_path == out and not report.reused


async def test_extraction_requests_do_not_use_the_landscape_budget(
    db_engine: Engine, db_session: Session, worker_a: Session, tmp_path: Path
) -> None:
    job_id = graphed_job(db_engine, db_session, worker_a, tmp_path)
    add_extraction_calls(worker_a, job_id, 3)  # more than the whole cap below
    config = settings(tmp_path, max_llm_requests_per_job=2)
    report, provider = await in_job(worker_a, job_id, config, good)
    assert [r.purpose for r in provider.requests] == ["label", "overview"]
    assert report.dto.coverage["llm"]["events"] == []
    assert report.dto.overview_source == "llm"
    assert {t.label_source for t in report.dto.themes} == {"llm"}


async def test_a_job_without_a_graph_is_not_ready_and_gets_nothing(
    db_engine: Engine, db_session: Session, worker_a: Session, tmp_path: Path
) -> None:
    job_id = worker_job(db_engine, worker_a, A, seed(db_session))  # never graphed
    before = state(db_session)
    with pytest.raises(LandscapeNotReady, match="graph stage must run first"):
        await in_job(worker_a, job_id, settings(tmp_path), never)
    assert state(db_session) == before and before["landscapes"] == []
    job = stored(db_engine, job_id)
    assert (job.status, job.stage) == (JobStatus.RUNNING, JobStage.EXTRACT)
    assert not (tmp_path / "data" / "out" / "rag.json").exists()


async def test_too_few_usable_papers_abstain_in_the_job(
    db_engine: Engine, db_session: Session, worker_a: Session, tmp_path: Path
) -> None:
    job_id = worker_job(db_engine, worker_a, A, seed(db_session, usable=5))
    build_graph_in_job(worker_a, job_id, settings=settings(tmp_path), embedder=embedder())
    worker_a.commit()
    before = state(db_session)
    with pytest.raises(InsufficientCoverage) as raised:
        await in_job(worker_a, job_id, settings(tmp_path), never)
    assert (raised.value.usable, raised.value.minimum) == (5, 6)
    assert state(db_session) == before and before["landscapes"] == []
    job = stored(db_engine, job_id)
    assert (job.status, job.stage) == (JobStatus.RUNNING, JobStage.GRAPH)
    assert CHECKPOINT not in job.checkpoint


@pytest.mark.parametrize("section", ["label", "overview"])
async def test_a_fatal_provider_error_stores_nothing_and_leaves_the_job_to_the_caller(
    db_engine: Engine, db_session: Session, worker_a: Session, tmp_path: Path, section: str
) -> None:
    job_id = graphed_job(db_engine, db_session, worker_a, tmp_path)
    with pytest.raises(FatalProviderError):
        await in_job(worker_a, job_id, settings(tmp_path), fatal_on(section))
    after = state(db_session)
    assert after["landscapes"] == [] and after["themes"] == after["papers"] == 0
    assert after["scoped"] == 0
    job = stored(db_engine, job_id)
    assert (job.status, job.stage, job.lease_owner) == (JobStatus.RUNNING, JobStage.MAP, A)
    assert CHECKPOINT not in job.checkpoint and job.finished_at is None
    assert not (tmp_path / "data" / "out" / "rag.json").exists()
    # The caller can fail the job from the same session: nothing partial rides along.
    jobs = JobRepository(worker_a)
    jobs.fail(jobs.ensure_running(job_id), "FatalProviderError", "injected")
    worker_a.commit()
    assert stored(db_engine, job_id).status is JobStatus.FAILED
    assert state(db_session)["landscapes"] == []


async def test_a_worker_that_lost_its_job_persists_no_landscape(
    db_engine: Engine, db_session: Session, worker_a: Session, tmp_path: Path
) -> None:
    job_id = graphed_job(db_engine, db_session, worker_a, tmp_path)

    def takeover() -> None:
        with Session(db_engine) as other:
            bind_lease_owner(other, B)
            job = other.get(Job, job_id)
            assert job is not None
            job.lease_expires_at = utcnow() - timedelta(minutes=5)
            other.commit()
            assert JobRepository(other).reclaim_expired(B, max_attempts=3) is not None
            other.commit()

    taken = False

    def answer(request: LLMRequest) -> ProviderReply:
        nonlocal taken
        if not taken:
            taken = True
            takeover()  # while the label request is out
        return good(request)

    with pytest.raises(LeaseLost):
        await in_job(worker_a, job_id, settings(tmp_path), answer)
    after = state(db_session)
    assert after["landscapes"] == [] and after["themes"] == after["papers"] == 0
    assert after["scoped"] == 0
    job = stored(db_engine, job_id)
    assert (job.status, job.lease_owner) == (JobStatus.RUNNING, B)
    assert CHECKPOINT not in job.checkpoint
    with Session(db_engine) as check:
        assert check.scalars(select(Landscape)).first() is None


# ------------------------------------------ review fixes: re-entry, as_of, resumed costs
def test_build_graph_in_job_can_be_re_entered_on_resume(
    db_engine: Engine, db_session: Session, worker_a: Session, tmp_path: Path
) -> None:
    job_id = graphed_job(db_engine, db_session, worker_a, tmp_path)
    first, checkpoint = graph_rows(db_engine), stored(db_engine, job_id).checkpoint["graph"]
    build_graph_in_job(worker_a, job_id, settings=settings(tmp_path), embedder=embedder())
    worker_a.commit()
    job = stored(db_engine, job_id)
    assert graph_rows(db_engine) == first  # the rebuild replaces per paper: no change
    assert (job.status, job.stage, job.progress) == (JobStatus.RUNNING, JobStage.GRAPH, 1.0)
    # The build's parameters are the same; its run counters (edges deleted, concepts new)
    # describe the second build, which found everything already stored.
    same = ("threshold", "embedding_model", "alias_file_sha256", "edges_written", "mentions")
    assert {k: job.checkpoint["graph"][k] for k in same} == {k: checkpoint[k] for k in same}


async def test_the_graph_view_and_the_landscape_show_the_same_graph_time(
    db_engine: Engine, db_session: Session, worker_a: Session, tmp_path: Path
) -> None:
    """A worker job finishes with its landscape, after its graph: the topic graph's `as_of`
    is the graph's `built_at`, as in the landscape, not the job's finish time."""
    job_id = graphed_job(db_engine, db_session, worker_a, tmp_path)
    report, _ = await in_job(worker_a, job_id, settings(tmp_path / "w"), good)
    job = stored(db_engine, job_id)
    assert job.status is JobStatus.COMPLETE and job.finished_at is not None
    built_at = as_utc(datetime.fromisoformat(job.checkpoint["graph"]["built_at"]))
    assert built_at != as_utc(job.finished_at)
    view = load_topic_graph("rag", db_session, settings=settings(tmp_path))
    assert view.meta["as_of"] == report.dto.graph.meta["as_of"] == built_at.isoformat()


async def test_a_resumed_landscape_counts_an_earlier_attempts_unpriced_request(
    db_engine: Engine, db_session: Session, worker_a: Session, tmp_path: Path
) -> None:
    """A process that died with a label request in flight left an unpriced row: the resumed
    stage reports it, with a worst case that covers it, and its budget counts it."""
    job_id = graphed_job(db_engine, db_session, worker_a, tmp_path)
    LLMCallRepository(worker_a).open_request(
        purpose="label", model="claude-haiku-5-5", prompt_version="label_v1", job_id=job_id
    )
    worker_a.commit()
    report, provider = await in_job(worker_a, job_id, settings(tmp_path / "w"), good, priced=True)
    llm = report.dto.coverage["llm"]
    assert [r.purpose for r in provider.requests] == ["label", "overview"]
    assert llm["requests"] == 3 and llm["unknown_cost_requests"] == 1
    assert llm["unknown_cost_worst_inr"] > 0  # at this attempt's dearest request
