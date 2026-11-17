"""`extract_topic` end to end on a real (temporary) database. Nothing reaches a provider:
replies come from scripted fakes or recorded fixtures."""

from __future__ import annotations

import asyncio
import json
import random
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import structlog
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.llm.client import LLMClient
from app.llm.ledger import RequestLedger
from app.llm.prompts.registry import EXTRACTION_PROMPT_VERSION
from app.llm.types import FatalProviderError, LLMConfigError, LLMRequest, ProviderError
from app.ml.embedder import Embedder
from app.pipeline.extract import ClientFactory, ExtractError, ExtractReport, extract_topic
from app.pipeline.rank import rank_topic
from app.storage.models import (
    Insight,
    InsightStatus,
    Job,
    JobStage,
    JobStatus,
    LLMCall,
    LLMCallStatus,
    Paper,
    PaperRole,
)
from app.storage.repositories import (
    ABANDONED,
    ActiveJobExists,
    JobAbandoned,
    JobRepository,
    PaperRepository,
    TopicRepository,
    utcnow,
)
from tests.factories import make_dto
from tests.test_embedder import FakeBackend
from tests.test_extractor import GOOD, PAPER, Recording
from tests.test_llm_client import Clock, overloaded, reply
from tests.test_rank_pipeline import CONFIG
from tests.test_rank_pipeline import MODEL as EMBEDDING_MODEL

MODEL = "claude-haiku-5-5"
IDS = [f"2401.{n:05d}" for n in range(1, 5)]


@pytest.fixture(autouse=True)
def fresh_structlog() -> None:
    """`test_logging` leaves structlog writing to a closed stream; start from the defaults."""
    structlog.reset_defaults()


def settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {"usd_to_inr": 80.0, "llm_concurrency": 1, **overrides}
    return Settings(_env_file=None, **values)


def seed(session: Session, count: int = 4) -> Job:
    """A topic whose papers carry the SparseRAG text, and a completed ingest job."""
    dtos = [make_dto(n, title=PAPER.title, abstract=PAPER.abstract) for n in range(1, count + 1)]
    PaperRepository(session).upsert_many(dtos)
    topic, _ = TopicRepository(session).get_or_create("rag", "RAG", [])
    jobs = JobRepository(session)
    job = jobs.create(topic.id)
    jobs.start(job)
    jobs.update_progress(job, checkpoint={"search": {"paper_ids": [d.id for d in dtos]}})
    jobs.complete(job)
    session.commit()
    return job


def factory(provider: Recording) -> ClientFactory:
    clock = Clock()

    def make(ledger: RequestLedger) -> LLMClient:
        return LLMClient(
            provider,
            ledger,
            concurrency=5,
            clock=clock.time,
            sleep=clock.sleep,
            rng=random.Random(0),
        )

    return make


async def run(
    session: Session,
    provider: Recording | None = None,
    *,
    config: Settings | None = None,
    k: int = 4,
) -> ExtractReport:
    return await extract_topic(
        "rag",
        session,
        settings=config or settings(),
        make_client=factory(provider) if provider is not None else None,
        embedder=Embedder(EMBEDDING_MODEL, backend=FakeBackend()),
        ranking_config=CONFIG,
        k=k,
    )


def good() -> Recording:
    return Recording([reply(GOOD)])


def calls_for(session: Session, job_id: Any) -> list[LLMCall]:
    stmt = select(LLMCall).where(LLMCall.job_id == job_id).order_by(LLMCall.id)
    return list(session.scalars(stmt))


def insight_rows(session: Session) -> dict[str, Insight]:
    return {row.paper_id: row for row in session.scalars(select(Insight))}


# ----------------------------------------------------------------------- happy path
async def test_extracting_ranks_extracts_saves_and_completes_one_job(db_session: Session):
    ingest = seed(db_session, count=6)
    provider = good()
    report = await run(db_session, provider, k=4)

    assert [row.source for row in report.rows] == ["new"] * 4
    assert all(row.status == "ok" and row.verified for row in report.rows)
    assert report.rows[0].method_name == "SparseRAG" and report.rows[0].spans == 13
    assert len(provider.requests) == 4 and report.requests == 4
    assert report.cost_inr == pytest.approx(4 * (1200 * 0.10 + 800 * 0.50) / 1e6 * 80)
    assert report.model == MODEL and report.prompt_version == EXTRACTION_PROMPT_VERSION

    saved = insight_rows(db_session)
    assert set(saved) == {row.paper_id for row in report.rows}  # only the selected four
    assert all(r.status is InsightStatus.OK and len(r.spans) == 13 for r in saved.values())
    calls = calls_for(db_session, report.job_id)
    assert [c.status for c in calls] == [LLMCallStatus.OK] * 4
    assert all(c.cost_inr == pytest.approx(c.cost_usd * 80) for c in calls)  # type: ignore[operator]

    job = db_session.get(Job, report.job_id)
    assert job is not None
    assert (job.status, job.stage, job.progress) == (JobStatus.COMPLETE, JobStage.DONE, 1.0)
    assert job.cost_inr == pytest.approx(report.cost_inr)
    assert set(job.checkpoint) == {"search", "rank", "extract"}
    assert job.checkpoint["search"]["source_job_id"] == str(ingest.id)
    assert len(job.checkpoint["search"]["paper_ids"]) == 6
    assert len(job.checkpoint["rank"]["selected"]) == 4
    # What the landscape stage stores per paper: position, role and the score breakdown.
    selected = job.checkpoint["rank"]["selected"]
    assert [s["rank"] for s in selected] == [1, 2, 3, 4]
    assert all(s["role"] in {r.value for r in PaperRole} for s in selected)
    assert all(
        {"semantic", "lexical", "weights", "mmr_penalty"} <= set(s["breakdown"]) for s in selected
    )
    assert sorted(job.checkpoint["extract"]["insight_ids"]) == sorted(r.id for r in saved.values())


async def test_the_ranking_clock_is_passed_through(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
):
    """A replay of a recorded run ranks with the recorded time, not today's."""
    import app.pipeline.extract as stage

    seen: list[Any] = []
    real = stage.rank_topic

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs.get("now"))
        return real(*args, **kwargs)

    monkeypatch.setattr(stage, "rank_topic", spy)
    seed(db_session)
    recorded = datetime(2026, 11, 11, tzinfo=UTC)
    await extract_topic(
        "rag",
        db_session,
        settings=settings(),
        make_client=factory(good()),
        embedder=Embedder(EMBEDDING_MODEL, backend=FakeBackend()),
        ranking_config=CONFIG,
        k=4,
        now=recorded,
    )
    assert seen == [recorded]


async def test_a_second_run_reuses_every_insight_and_sends_nothing(db_session: Session):
    seed(db_session)
    await run(db_session, good())
    again = good()
    report = await run(db_session, again)

    assert again.requests == [] and report.requests == 0 and report.cost_inr == 0.0
    assert [row.source for row in report.rows] == ["cached"] * 4
    assert calls_for(db_session, report.job_id) == []
    job = db_session.get(Job, report.job_id)
    assert job is not None and job.status is JobStatus.COMPLETE
    assert sorted(job.checkpoint["extract"]["cached"]) == IDS


async def test_ranking_still_finds_its_pool_after_an_extract_job_completes(db_session: Session):
    seed(db_session, count=6)
    await run(db_session, good(), k=4)
    ranked = rank_topic(
        "rag", db_session, embedder=Embedder(EMBEDDING_MODEL, backend=FakeBackend()), config=CONFIG
    )
    assert ranked.result.stats.pool_size == 6


# ------------------------------------------------------------ reuse and retry rules
async def test_a_deterministic_failure_is_cached_and_not_retried(db_session: Session):
    seed(db_session)
    first = await run(db_session, Recording([reply("", "refusal"), reply(GOOD)]))
    refused = first.rows[0].paper_id
    assert (first.rows[0].source, first.rows[0].status) == ("new", "failed")
    assert insight_rows(db_session)[refused].status is InsightStatus.FAILED

    again = good()
    report = await run(db_session, again)
    assert again.requests == []
    assert (report.rows[0].source, report.rows[0].status) == ("cached", "failed")


async def test_an_unusable_insight_is_cached_as_unusable(db_session: Session):
    seed(db_session, count=1)
    data = json.loads(GOOD)
    for key in ("problem", "method_name", "method_summary", "novelty_claim"):
        data[key] = None
    for key in ("contributions", "techniques", "tasks", "datasets", "metrics", "limitations"):
        data[key] = []
    data["builds_on"] = []
    report = await run(db_session, Recording([reply(json.dumps(data))]), k=1)

    assert report.rows[0].status == "unusable"
    assert insight_rows(db_session)[IDS[0]].status is InsightStatus.UNUSABLE
    job = db_session.get(Job, report.job_id)
    assert job is not None and job.checkpoint["extract"]["unusable"] == [IDS[0]]


async def test_a_stale_insight_is_extracted_again(db_session: Session):
    seed(db_session)
    await run(db_session, good())
    old_id = insight_rows(db_session)[IDS[2]].id
    paper = db_session.get(Paper, IDS[2])
    assert paper is not None
    paper.abstract = PAPER.abstract + " We also release our code."
    db_session.commit()

    again = good()
    report = await run(db_session, again)
    assert [r.paper_id for r in again.requests] == [IDS[2]]
    assert {row.paper_id: row.source for row in report.rows}[IDS[2]] == "new"
    rows = db_session.scalars(select(Insight).where(Insight.paper_id == IDS[2])).all()
    assert len(rows) == 1 and rows[0].id != old_id  # replaced, not duplicated


async def test_a_transport_failure_is_not_cached_and_is_retried(db_session: Session):
    seed(db_session)
    script = [overloaded(), overloaded(), overloaded(), overloaded(), reply(GOOD)]
    first = await run(db_session, Recording(script))
    failed = first.rows[0].paper_id

    assert (first.rows[0].source, first.rows[0].status) == ("transport_failed", None)
    assert failed not in insight_rows(db_session)
    assert any("transport" in w for w in first.warnings)
    job = db_session.get(Job, first.job_id)
    assert job is not None and job.status is JobStatus.COMPLETE
    assert job.checkpoint["extract"]["transport_failed"] == [failed]

    again = good()
    await run(db_session, again)
    assert [r.paper_id for r in again.requests] == [failed]


async def test_papers_skipped_by_the_budget_are_not_cached_and_are_retried(db_session: Session):
    seed(db_session)
    first = await run(db_session, good(), config=settings(max_llm_requests_per_job=2))

    assert [row.source for row in first.rows] == ["new", "new"] + ["skipped_budget"] * 2
    assert first.requests == 2 and any("budget" in w for w in first.warnings)
    skipped = [row.paper_id for row in first.rows[2:]]
    assert set(insight_rows(db_session)).isdisjoint(skipped)
    job = db_session.get(Job, first.job_id)
    assert job is not None and job.status is JobStatus.COMPLETE  # partial, not failed
    assert job.checkpoint["extract"]["skipped_budget"] == skipped

    again = good()
    await run(db_session, again)
    assert sorted(r.paper_id for r in again.requests) == sorted(skipped)


async def test_fixture_insights_never_satisfy_a_real_run(db_session: Session, tmp_path: Path):
    seed(db_session)
    folder = tmp_path / EXTRACTION_PROMPT_VERSION
    folder.mkdir()
    for paper_id in IDS:
        (folder / f"{paper_id}.json").write_text(
            json.dumps({"responses": [{"output": json.loads(GOOD)}]})
        )
    fixture_run = await run(
        db_session, config=settings(use_llm_fixtures=True, llm_fixtures_dir=tmp_path)
    )
    assert fixture_run.model == "fixture/claude-haiku-5-5" and fixture_run.cost_inr == 0.0
    assert {r.model for r in insight_rows(db_session).values()} == {"fixture/claude-haiku-5-5"}

    real = good()
    report = await run(db_session, real)
    assert len(real.requests) == 4 and [row.source for row in report.rows] == ["new"] * 4


# ------------------------------------------------------------ stops and refusals
async def test_a_fatal_error_fails_the_job_and_keeps_what_was_saved(db_session: Session):
    seed(db_session)
    fatal = ProviderError("client_error", "401 invalid key", retryable=False, http_status=401)
    with pytest.raises(FatalProviderError):
        await run(db_session, Recording([reply(GOOD), fatal]))

    job = db_session.scalars(select(Job).order_by(Job.started_at.desc())).first()
    assert job is not None and job.status is JobStatus.FAILED
    assert job.error_type == "FatalProviderError"
    assert len(insight_rows(db_session)) == 1  # the first paper's insight survives
    statuses = [c.status for c in calls_for(db_session, job.id)]
    assert statuses == [LLMCallStatus.OK, LLMCallStatus.CLIENT_ERROR]


class ReapOnSecondSend(Recording):
    """Another process reaps the job while the second request is in flight."""

    def __init__(self, engine: Engine, job_of: Callable[[], Any]) -> None:
        super().__init__([reply(GOOD)])
        self.engine = engine
        self.job_of = job_of

    async def send(self, request: LLMRequest) -> Any:
        if len(self.requests) == 1:
            with Session(self.engine) as reaper:
                job = reaper.get(Job, self.job_of())
                assert job is not None
                job.lease_expires_at = utcnow() - timedelta(minutes=1)
                reaper.flush()
                assert JobRepository(reaper).fail_stale() == [job]
                reaper.commit()
        return await super().send(request)


async def test_a_job_reaped_mid_run_stops_keeps_its_insights_and_its_reaped_state(
    db_engine: Engine,
):
    with Session(db_engine) as session:
        seed(session)

        def current_job() -> Any:
            return session.scalar(select(Job.id).where(Job.status == JobStatus.RUNNING))

        provider = ReapOnSecondSend(db_engine, current_job)
        with pytest.raises(JobAbandoned):
            await run(session, provider)

    with Session(db_engine) as check:
        job = check.scalars(select(Job).order_by(Job.started_at.desc())).first()
        assert job is not None
        assert (job.status, job.error_type) == (JobStatus.FAILED, ABANDONED)  # not overwritten
        assert check.scalar(select(func.count()).select_from(Insight)) == 2  # both kept
        assert len(provider.requests) == 2  # nothing started after the reap


async def test_missing_settings_are_refused_before_a_job_exists(db_session: Session):
    seed(db_session)
    with pytest.raises(LLMConfigError, match="USD_TO_INR"):
        await run(db_session, good(), config=settings(usd_to_inr=None))
    with pytest.raises(LLMConfigError, match="ANTHROPIC_API_KEY"):
        await run(db_session, None, config=settings(anthropic_api_key=""))
    assert db_session.scalar(select(func.count()).select_from(Job)) == 1  # the ingest job


async def test_a_topic_that_was_never_ingested_is_refused(db_session: Session):
    with pytest.raises(ExtractError, match="not been ingested"):
        await run(db_session, good())
    assert db_session.scalar(select(func.count()).select_from(Job)) == 0


async def test_a_topic_with_a_live_job_is_refused(db_session: Session):
    ingest = seed(db_session)
    jobs = JobRepository(db_session)
    live = jobs.create(ingest.topic_id)
    jobs.start(live)
    db_session.commit()
    with pytest.raises(ActiveJobExists):
        await run(db_session, good())


async def test_cancelling_a_run_cancels_the_job_and_settles_its_requests(db_session: Session):
    seed(db_session)
    gate = asyncio.Event()
    provider = Recording([reply(GOOD)])
    provider.gate = gate
    task = asyncio.create_task(run(db_session, provider))
    while not provider.requests:
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    job = db_session.scalars(select(Job).order_by(Job.started_at.desc())).first()
    assert job is not None and job.status is JobStatus.CANCELLED
    assert [c.status for c in calls_for(db_session, job.id)] == [LLMCallStatus.CLIENT_ERROR]
    assert insight_rows(db_session) == {}
