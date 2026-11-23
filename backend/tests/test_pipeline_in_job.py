"""Phase 7 step S3: the in-job stage functions (`search_in_job`, `rank_in_job`,
`extract_in_job`) that a worker runs inside one claimed job, resumable from its checkpoint.

The CLI wrappers (`ingest_topic`, `extract_topic`) are covered unchanged by `test_ingest.py`
and `test_extract_pipeline.py`. Here two `Session`s on one SQLite file stand in for two
worker processes; nothing reaches arXiv or a model provider.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import structlog
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from app.landscape.labeller import PURPOSE_LABEL
from app.llm.ledger import BudgetPolicy
from app.llm.prompts.registry import extraction_prompt
from app.llm.types import FatalProviderError, LLMRequest, ProviderError
from app.ml.embedder import Embedder
from app.pipeline.extract import (
    EXTRACTION_PURPOSES,
    ExtractError,
    ExtractStageReport,
    extract_in_job,
    extract_topic,
    rank_in_job,
)
from app.pipeline.ingest import TopicMismatch, search_in_job
from app.pipeline.rank import RankError
from app.storage.db import make_engine
from app.storage.models import Insight, Job, JobStage, JobStatus, LLMCall, LLMCallStatus, Paper
from app.storage.repositories import (
    JobAbandoned,
    JobRepository,
    LeaseLost,
    LLMCallRepository,
    PaperRepository,
    ReportedUsage,
    TopicRepository,
    bind_lease_owner,
    utcnow,
)
from tests.factories import make_dto
from tests.test_arxiv_client import FakeClock, make_client, ok
from tests.test_embedder import FakeBackend
from tests.test_extract_pipeline import (
    IDS,
    ReapOnSecondSend,
    factory,
    good,
    settings,
)
from tests.test_extractor import GOOD, PAPER, Recording
from tests.test_ingest import RAG_IDS
from tests.test_llm_client import reply
from tests.test_rank_pipeline import CONFIG
from tests.test_rank_pipeline import MODEL as EMBEDDING_MODEL

A, B = "worker-a", "worker-b"
NOW = datetime(2026, 11, 17, tzinfo=UTC)  # the ranking clock, fixed so runs compare equal
ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"


@pytest.fixture(autouse=True)
def fresh_structlog() -> None:
    """`test_logging` leaves structlog writing to a closed stream; start from the defaults."""
    structlog.reset_defaults()


@pytest.fixture
def worker_a(db_engine: Engine) -> Iterator[Session]:
    with Session(db_engine) as session:
        bind_lease_owner(session, A)
        yield session


@pytest.fixture
def worker_b(db_engine: Engine) -> Iterator[Session]:
    with Session(db_engine) as session:
        bind_lease_owner(session, B)
        yield session


# ------------------------------------------------------------------------- helpers
def migrated_engine(tmp_path: Path, name: str) -> Engine:
    """A second database built like the `db_engine` fixture builds the first."""
    url = f"sqlite:///{tmp_path / name}"
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    return make_engine(url)


def store_papers(session: Session, count: int) -> list[str]:
    """`count` papers carrying the SparseRAG text (the fake extractor replies match it)."""
    dtos = [make_dto(n, title=PAPER.title, abstract=PAPER.abstract) for n in range(1, count + 1)]
    PaperRepository(session).upsert_many(dtos)
    session.commit()
    return [d.id for d in dtos]


def completed_ingest(session: Session, paper_ids: list[str]) -> Job:
    """A CLI ingest job for topic `rag` that completed with `paper_ids` as its pool."""
    topic, _ = TopicRepository(session).get_or_create("rag", "RAG", [])
    jobs = JobRepository(session)
    job = jobs.create(topic.id)
    jobs.start(job)
    jobs.update_progress(job, checkpoint={"search": {"paper_ids": paper_ids}})
    jobs.complete(job)
    session.commit()
    return job


def claimed(
    engine: Engine, worker: Session, owner: str, search_ids: list[str] | None = None
) -> uuid.UUID:
    """Queue a `rag` job (as the API would) and claim it for `owner`; optionally record the
    `search` checkpoint its search stage would have written."""
    with Session(engine) as api:
        topic, _ = TopicRepository(api).get_or_create("rag", "RAG", [])
        JobRepository(api).create(topic.id)
        api.commit()
    jobs = JobRepository(worker)
    job = jobs.claim_next(owner)
    assert job is not None
    if search_ids is not None:
        jobs.update_progress(job, checkpoint={"search": {"paper_ids": search_ids}})
    worker.commit()
    return job.id


def stored(engine: Engine, job_id: uuid.UUID) -> Job:
    with Session(engine) as session:
        job = session.get(Job, job_id)
        assert job is not None
        session.expunge(job)
        return job


def expire(engine: Engine, job_id: uuid.UUID) -> None:
    with Session(engine) as session:
        job = session.get(Job, job_id)
        assert job is not None
        job.lease_expires_at = utcnow() - timedelta(minutes=5)
        session.commit()


def embedder() -> Embedder:
    return Embedder(EMBEDDING_MODEL, backend=FakeBackend())


def rank(session: Session, job_id: uuid.UUID, *, k: int = 4) -> None:
    job = JobRepository(session).ensure_running(job_id)
    search = dict(job.checkpoint["search"])
    rank_in_job(
        session,
        job_id,
        "rag",
        search=search,
        embedder=embedder(),
        ranking_config=CONFIG,
        k=k,
        now=NOW,
    )


async def extract(
    session: Session, job_id: uuid.UUID, provider: Recording, **overrides: Any
) -> ExtractStageReport:
    config = settings(**overrides)
    report = await extract_in_job(
        session,
        job_id,
        settings=config,
        policy=BudgetPolicy.from_settings(config),
        prompt=extraction_prompt(),
        make_client=factory(provider),
    )
    session.commit()  # the stage leaves its final checkpoint for the caller to commit
    return report


def insight_count(engine: Engine) -> int:
    with Session(engine) as session:
        return session.scalar(select(func.count()).select_from(Insight)) or 0


def calls(engine: Engine, job_id: uuid.UUID) -> list[LLMCall]:
    with Session(engine) as session:
        rows = list(
            session.scalars(select(LLMCall).where(LLMCall.job_id == job_id).order_by(LLMCall.id))
        )
        session.expunge_all()
        return rows


# --------------------------------------------------------------------------- search
async def test_search_in_job_records_the_search_checkpoint_and_leaves_the_job_running(
    db_engine: Engine, worker_a: Session
):
    job_id = claimed(db_engine, worker_a, A)
    report = await search_in_job(
        worker_a, job_id, "RAG", client=make_client(ok(), FakeClock()), max_results=50
    )
    worker_a.commit()  # the caller commits

    assert (report.topic_slug, report.job_id, report.inserted) == ("rag", job_id, 50)
    job = stored(db_engine, job_id)
    assert (job.status, job.stage, job.lease_owner) == (JobStatus.RUNNING, JobStage.SEARCH, A)
    assert job.finished_at is None
    search = job.checkpoint["search"]
    assert set(search["paper_ids"]) == RAG_IDS and search["topic_id"] == job.topic_id
    assert job.stage_detail == {"papers_found": 50, "papers_stored": 50}
    with Session(db_engine) as check:
        assert {p.id for p in check.scalars(select(Paper))} == RAG_IDS


async def test_search_in_job_writes_nothing_once_another_worker_holds_the_job(
    db_engine: Engine, worker_a: Session, worker_b: Session
):
    job_id = claimed(db_engine, worker_a, A)
    expire(db_engine, job_id)
    assert JobRepository(worker_b).reclaim_expired(B, max_attempts=3) is not None
    worker_b.commit()

    with pytest.raises(LeaseLost):
        await search_in_job(
            worker_a, job_id, "RAG", client=make_client(ok(), FakeClock()), max_results=50
        )
    worker_a.rollback()
    job = stored(db_engine, job_id)
    assert job.lease_owner == B and "search" not in job.checkpoint
    with Session(db_engine) as check:
        assert check.scalar(select(func.count()).select_from(Paper)) == 0


# ----------------------------------------------------------------------------- rank
def test_rank_in_job_ranks_the_jobs_own_pool_not_the_latest_ingest(
    db_engine: Engine, db_session: Session, worker_a: Session
):
    ids = store_papers(db_session, 8)
    completed_ingest(db_session, ids[4:])  # the topic's latest completed job: another pool
    job_id = claimed(db_engine, worker_a, A, search_ids=ids[:4])

    job = JobRepository(worker_a).ensure_running(job_id)
    search = dict(job.checkpoint["search"])
    ranked = rank_in_job(
        worker_a,
        job_id,
        "rag",
        search=search,
        embedder=embedder(),
        ranking_config=CONFIG,
        k=3,
        now=NOW,
    )

    assert ranked.result.stats.pool_size == 4
    assert {p.paper_id for p in ranked.result.papers} <= set(ids[:4])
    job = stored(db_engine, job_id)
    assert (job.status, job.stage, job.progress) == (JobStatus.RUNNING, JobStage.RANK, 0.0)
    assert job.checkpoint["search"] == search
    selected = job.checkpoint["rank"]["selected"]
    assert [s["paper_id"] for s in selected] == [p.paper_id for p in ranked.result.papers]
    assert set(selected[0]) == {"paper_id", "score", "rank", "role", "breakdown"}


def test_rank_in_job_refuses_an_empty_pool(
    db_engine: Engine, db_session: Session, worker_a: Session
):
    store_papers(db_session, 4)
    job_id = claimed(db_engine, worker_a, A, search_ids=[])
    with pytest.raises(RankError, match="found no papers"):
        rank_in_job(worker_a, job_id, "rag", search={"paper_ids": []}, embedder=embedder())


# -------------------------------------------------------------------------- extract
async def test_extract_in_job_writes_the_same_checkpoint_as_the_cli(
    db_engine: Engine, db_session: Session, worker_a: Session, tmp_path: Path
):
    # The CLI on its own database.
    cli_engine = migrated_engine(tmp_path, "cli.db")
    try:
        with Session(cli_engine) as cli:
            completed_ingest(cli, store_papers(cli, 4))
            cli_report = await extract_topic(
                "rag",
                cli,
                settings=settings(),
                make_client=factory(good()),
                embedder=embedder(),
                ranking_config=CONFIG,
                k=4,
                now=NOW,
            )
            cli_job = cli.get(Job, cli_report.job_id)
            assert cli_job is not None
            cli_checkpoint = dict(cli_job.checkpoint)
    finally:
        cli_engine.dispose()

    # A worker job with the same pool on another database.
    job_id = claimed(db_engine, worker_a, A, search_ids=store_papers(db_session, 4))
    rank(worker_a, job_id)
    provider = good()
    report = await extract(worker_a, job_id, provider)

    job = stored(db_engine, job_id)
    assert (job.status, job.stage, job.progress) == (JobStatus.RUNNING, JobStage.EXTRACT, 1.0)
    assert job.finished_at is None and job.cost_inr == 0.0  # the stage does not complete it
    assert job.checkpoint["rank"] == cli_checkpoint["rank"]
    assert job.checkpoint["extract"] == cli_checkpoint["extract"]
    assert len(provider.requests) == 4 and report.requests == 4
    assert [(r.paper_id, r.source, r.status) for r in report.rows] == [
        (r.paper_id, r.source, r.status) for r in cli_report.rows
    ]
    assert report.cost_inr == pytest.approx(cli_report.cost_inr)


async def test_the_extract_checkpoint_is_committed_by_the_caller_not_the_stage(
    db_engine: Engine, db_session: Session, worker_a: Session
):
    """The CLI completes the job in the same transaction as the checkpoint, as before the
    split: a crash between the two must not leave a running job with a finished stage."""
    job_id = claimed(db_engine, worker_a, A, search_ids=store_papers(db_session, 4))
    rank(worker_a, job_id)
    config = settings()
    await extract_in_job(
        worker_a,
        job_id,
        settings=config,
        policy=BudgetPolicy.from_settings(config),
        prompt=extraction_prompt(),
        make_client=factory(good()),
    )
    assert "extract" not in stored(db_engine, job_id).checkpoint  # not visible yet
    worker_a.commit()
    assert "extract" in stored(db_engine, job_id).checkpoint


async def test_extract_in_job_needs_the_rank_checkpoint(db_engine: Engine, worker_a: Session):
    job_id = claimed(db_engine, worker_a, A, search_ids=IDS)
    with pytest.raises(ExtractError, match="no rank checkpoint"):
        await extract(worker_a, job_id, good())
    assert calls(db_engine, job_id) == []


async def test_a_resumed_job_sends_nothing_for_papers_saved_before_the_interruption(
    db_engine: Engine, db_session: Session, worker_a: Session, worker_b: Session
):
    job_id = claimed(db_engine, worker_a, A, search_ids=store_papers(db_session, 4))
    rank(worker_a, job_id)
    fatal = ProviderError("client_error", "401 invalid key", retryable=False, http_status=401)
    with pytest.raises(FatalProviderError):
        await extract(worker_a, job_id, Recording([reply(GOOD), fatal]))
    with Session(db_engine) as check:
        saved = set(check.scalars(select(Insight.paper_id)))
    assert len(saved) == 1
    before = stored(db_engine, job_id)
    assert (before.stage, before.progress) == (JobStage.EXTRACT, 0.25)

    # Worker A is gone; worker B takes the job over and resumes it at its recorded stage.
    expire(db_engine, job_id)
    assert JobRepository(worker_b).reclaim_expired(B, max_attempts=3) is not None
    worker_b.commit()
    again = good()
    report = await extract(worker_b, job_id, again)

    assert sorted(r.paper_id for r in again.requests) == sorted(set(IDS) - saved)
    per_paper = [c.paper_id for c in calls(db_engine, job_id)]
    assert all(per_paper.count(pid) == 1 for pid in saved)  # no new row for a saved paper
    job = stored(db_engine, job_id)
    assert (job.status, job.stage, job.progress) == (JobStatus.RUNNING, JobStage.EXTRACT, 1.0)
    assert job.checkpoint["extract"]["cached"] == sorted(saved)
    assert len(job.checkpoint["extract"]["insight_ids"]) == 4
    assert [r.source for r in report.rows].count("cached") == 1
    assert insight_count(db_engine) == 4


async def test_landscape_requests_on_the_job_do_not_count_against_extraction(
    db_engine: Engine, db_session: Session, worker_a: Session
):
    job_id = claimed(db_engine, worker_a, A, search_ids=store_papers(db_session, 4))
    rank(worker_a, job_id)
    ledger = LLMCallRepository(worker_a)
    for _ in range(3):  # as if the map stage had already run on this job
        call = ledger.open_request(
            purpose=PURPOSE_LABEL,
            model="claude-haiku-5-5",
            prompt_version="label_v1",
            job_id=job_id,
        )
        ledger.settle(
            call,
            LLMCallStatus.OK,
            latency_ms=5,
            usage=ReportedUsage(input_tokens=10, output_tokens=10, cost_usd=0.01, cost_inr=0.8),
        )
    worker_a.commit()

    provider = good()
    report = await extract(worker_a, job_id, provider, max_llm_requests_per_job=4)

    assert len(provider.requests) == 4 and report.count("skipped_budget") == 0
    assert report.requests == 4 and report.warnings == []  # the label requests are not counted
    extraction = [c for c in calls(db_engine, job_id) if c.purpose in EXTRACTION_PURPOSES]
    assert len(extraction) == 4 and len(calls(db_engine, job_id)) == 7
    expected = LLMCallRepository(worker_a).usage_for_job(job_id, purposes=EXTRACTION_PURPOSES)
    assert report.cost_inr == pytest.approx(expected.cost_inr)


class ReclaimOnSecondSend(Recording):
    """Worker A stalls past its lease during the second request; worker B takes the job."""

    def __init__(self, engine: Engine, job_id: uuid.UUID) -> None:
        super().__init__([reply(GOOD)])
        self.engine, self.job_id = engine, job_id

    async def send(self, request: LLMRequest) -> Any:
        if len(self.requests) == 1:
            expire(self.engine, self.job_id)
            with Session(self.engine) as other:
                bind_lease_owner(other, B)
                assert JobRepository(other).reclaim_expired(B, max_attempts=3) is not None
                other.commit()
        return await super().send(request)


async def test_a_worker_that_lost_its_job_saves_no_further_insight(
    db_engine: Engine, db_session: Session, worker_a: Session
):
    job_id = claimed(db_engine, worker_a, A, search_ids=store_papers(db_session, 4))
    rank(worker_a, job_id)
    provider = ReclaimOnSecondSend(db_engine, job_id)

    with pytest.raises(LeaseLost):
        await extract(worker_a, job_id, provider)

    assert len(provider.requests) == 2  # nothing started after the takeover
    assert insight_count(db_engine) == 1  # the second reply was not saved
    job = stored(db_engine, job_id)
    assert (job.status, job.lease_owner) == (JobStatus.RUNNING, B)
    assert "extract" not in job.checkpoint


async def test_an_unbound_run_keeps_its_insight_when_the_job_is_reaped(
    db_engine: Engine, db_session: Session
):
    """The CLI's rule, inside the in-job function: paid work is kept, then the stage stops."""
    ids = store_papers(db_session, 4)
    topic, _ = TopicRepository(db_session).get_or_create("rag", "RAG", [])
    jobs = JobRepository(db_session)
    job = jobs.create(topic.id)
    jobs.start(job)
    jobs.update_progress(job, checkpoint={"search": {"paper_ids": ids}})
    db_session.commit()
    job_id = job.id
    rank(db_session, job_id)

    provider = ReapOnSecondSend(db_engine, lambda: job_id)
    with pytest.raises(JobAbandoned):
        await extract(db_session, job_id, provider)

    assert len(provider.requests) == 2
    assert insight_count(db_engine) == 2  # both replies saved, the second after the reap
    assert stored(db_engine, job_id).status is JobStatus.FAILED


# ------------------------------------------- review fixes: rank re-entry and topic
def test_rank_in_job_never_reranks_a_job(db_engine: Engine, db_session: Session, worker_a: Session):
    """A worker that died between rank and extract resumes without ranking again: the clock
    has moved, so a new ranking could select papers other than those already paid for."""
    job_id = claimed(db_engine, worker_a, A, search_ids=store_papers(db_session, 4))
    rank(worker_a, job_id)
    before = stored(db_engine, job_id).checkpoint
    with pytest.raises(RankError, match="never recomputed"):
        rank_in_job(
            worker_a,
            job_id,
            "rag",
            search=dict(before["search"]),
            embedder=embedder(),
            ranking_config=CONFIG,
            k=4,
            now=NOW + timedelta(days=400),
        )
    worker_a.rollback()
    assert stored(db_engine, job_id).checkpoint == before


def test_rank_in_job_refuses_another_topics_text(
    db_engine: Engine, db_session: Session, worker_a: Session
):
    job_id = claimed(db_engine, worker_a, A, search_ids=store_papers(db_session, 4))
    with pytest.raises(TopicMismatch, match="the job's topic is 'rag'"):
        rank_in_job(
            worker_a, job_id, "graph neural networks", search={"paper_ids": []}, embedder=embedder()
        )
    assert "rank" not in stored(db_engine, job_id).checkpoint


async def test_search_in_job_refuses_another_topics_text_before_searching(
    db_engine: Engine, worker_a: Session
):
    job_id = claimed(db_engine, worker_a, A)
    with pytest.raises(TopicMismatch):
        await search_in_job(
            worker_a, job_id, "graph neural networks", client=make_client(ok(), FakeClock())
        )
    worker_a.rollback()
    assert "search" not in stored(db_engine, job_id).checkpoint
    with Session(db_engine) as check:
        assert check.scalar(select(func.count()).select_from(Paper)) == 0
