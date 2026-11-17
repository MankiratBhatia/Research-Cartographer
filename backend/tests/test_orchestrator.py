"""Phase 7 step S4: `PipelineOrchestrator` driving stub stages, and `classify`.

The stages here are stubs that write their checkpoint through `JobRepository`, like the real
adapters do; the real stages are driven in `test_resume.py`. Sessions bound to a lease owner
stand in for worker processes, an unbound session for the API. Nothing reaches the network.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable, Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import structlog
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from structlog.testing import capture_logs

from app.config import Settings
from app.core.topic import TopicError
from app.ingestion.arxiv_client import ArxivHTTPError, ArxivParseError
from app.llm.pricing import UnknownModelPrice
from app.llm.types import BudgetExhausted, FatalProviderError, LLMConfigError, ProviderError
from app.pipeline.errors import (
    MESSAGES,
    Failure,
    NoPapersFound,
    PipelineErrorCode,
    classify,
    code_for_error_type,
)
from app.pipeline.extract import ExtractError
from app.pipeline.graph import GraphError
from app.pipeline.ingest import TopicMismatch
from app.pipeline.landscape import InsufficientCoverage, LandscapeNotReady
from app.pipeline.orchestrator import JobRequest, Outcome, OutcomeKind, PipelineOrchestrator
from app.pipeline.rank import RankError
from app.pipeline.stages import PipelineDeps, StageContext, StageResult, default_stages
from app.storage.models import Job, JobStage, JobStatus
from app.storage.repositories import (
    ABANDONED,
    JobAbandoned,
    JobRepository,
    LeaseExpired,
    LeaseLost,
    TopicRepository,
    bind_lease_owner,
    utcnow,
)
from tests.test_pipeline_landscape import Provider, factory, never

A, B = "worker-a", "worker-b"
KEYS = ("search", "rank", "extract", "graph", "map")
LANDSCAPE_ID = 7  # what the stub map stage records


@pytest.fixture(autouse=True)
def fresh_structlog() -> None:
    structlog.reset_defaults()


@pytest.fixture
def worker_a(db_engine: Engine) -> Iterator[Session]:
    with Session(db_engine) as session:
        bind_lease_owner(session, A)
        yield session


# ------------------------------------------------------------------------- helpers
def settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {"usd_to_inr": 80.0, "data_dir": tmp_path / "data", **overrides}
    return Settings(_env_file=None, **values)


def deps(tmp_path: Path, *, priced: bool = False, **overrides: Any) -> PipelineDeps:
    """Dependencies whose LLM client never sends (the stubs make no request)."""
    return PipelineDeps(
        settings=settings(tmp_path, **overrides),
        make_client=factory(Provider(never, priced=priced)),
    )


def queue(engine: Engine, *, topic: str | None = "RAG", raw_query: str = "RAG") -> uuid.UUID:
    """Queue a `rag` job as the API will: the request in the checkpoint (set directly here;
    the repository has no call for it yet, see S6)."""
    with Session(engine) as api:
        row, _ = TopicRepository(api).get_or_create("rag", raw_query, [])
        job = JobRepository(api).create(row.id)
        if topic is not None:
            job.checkpoint = JobRequest(topic).to_checkpoint()
        api.commit()
        return job.id


def claim(engine: Engine, worker: Session, owner: str = A, **queue_kw: Any) -> uuid.UUID:
    job_id = queue(engine, **queue_kw)
    job = JobRepository(worker).claim_next(owner)
    assert job is not None and job.id == job_id
    worker.commit()
    return job_id


def stored(engine: Engine, job_id: uuid.UUID) -> Job:
    with Session(engine) as session:
        job = session.get(Job, job_id)
        assert job is not None
        session.expunge(job)
        return job


def take_over(engine: Engine, job_id: uuid.UUID) -> None:
    """Worker A's lease lapses and worker B takes the job over."""
    with Session(engine) as other:
        bind_lease_owner(other, B)
        job = other.get(Job, job_id)
        assert job is not None
        job.lease_expires_at = utcnow() - timedelta(minutes=5)
        other.commit()
        assert JobRepository(other).reclaim_expired(B, max_attempts=3) is not None
        other.commit()


def cancel_from_api(engine: Engine, job_id: uuid.UUID) -> None:
    with Session(engine) as api:
        jobs = JobRepository(api)
        job = jobs.get(job_id)
        assert job is not None
        jobs.cancel(job)
        api.commit()


Action = Callable[[StageContext], Awaitable[None] | None]


class Stub:
    """A stage that records what it saw and writes its checkpoint like a real adapter.

    `before` runs first (it may raise or disturb the job from another session); `payload`
    is the checkpoint value. The map stub also records a landscape id and completes the job.
    Nothing is committed: that is the orchestrator's job.
    """

    def __init__(
        self,
        name: JobStage,
        engine: Engine,
        trace: list[tuple[str, tuple[str, ...]]],
        *,
        before: Action | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        self.name = name
        self.checkpoint_key = name.value
        self.engine, self.trace, self.before = engine, trace, before
        self.payload = payload if payload is not None else {"by": name.value}
        self.topics: list[str] = []

    async def run(self, ctx: StageContext) -> StageResult:
        # What another session can see when this stage starts: only committed stages.
        committed = tuple(k for k in KEYS if k in stored(self.engine, ctx.job_id).checkpoint)
        self.trace.append((self.name.value, committed))
        self.topics.append(ctx.topic_text)
        if self.before is not None:
            result = self.before(ctx)
            if result is not None:
                await result
        jobs = JobRepository(ctx.session)
        job = jobs.ensure_running(ctx.job_id)
        jobs.enter_stage(job, self.name, checkpoint={self.checkpoint_key: self.payload})
        if self.name is JobStage.MAP:
            jobs.update_progress(job, checkpoint={"map": {"landscape_id": LANDSCAPE_ID}})
            jobs.complete(job)
        return StageResult({"stub": True})


def stubs(
    engine: Engine,
    trace: list[tuple[str, tuple[str, ...]]],
    **per_stage: dict[str, Any],
) -> list[Stub]:
    return [Stub(stage, engine, trace, **per_stage.get(stage.value, {})) for stage in KEYS_STAGES]


KEYS_STAGES = (JobStage.SEARCH, JobStage.RANK, JobStage.EXTRACT, JobStage.GRAPH, JobStage.MAP)


def raising(exc: BaseException) -> Action:
    def action(ctx: StageContext) -> None:
        raise exc

    return action


async def run(
    worker: Session, job_id: uuid.UUID, tmp_path: Path, stages: list[Stub], **kw: Any
) -> Outcome:
    return await PipelineOrchestrator(deps(tmp_path, **kw), stages).run(worker, job_id)


# ------------------------------------------------------------------------ happy path
async def test_stages_run_in_order_and_each_is_committed_before_the_next(
    db_engine: Engine, worker_a: Session, tmp_path: Path
) -> None:
    job_id = claim(db_engine, worker_a)
    trace: list[tuple[str, tuple[str, ...]]] = []
    outcome = await run(worker_a, job_id, tmp_path, stubs(db_engine, trace))

    assert outcome == Outcome(OutcomeKind.COMPLETED, job_id, landscape_id=LANDSCAPE_ID)
    assert trace == [
        ("search", ()),
        ("rank", ("search",)),
        ("extract", ("search", "rank")),
        ("graph", ("search", "rank", "extract")),
        ("map", ("search", "rank", "extract", "graph")),
    ]
    job = stored(db_engine, job_id)
    assert (job.status, job.stage, job.error_type) == (JobStatus.COMPLETE, JobStage.DONE, None)
    assert set(KEYS) | {"request"} == set(job.checkpoint)


def test_the_default_stages_are_the_fixed_pipeline() -> None:
    assert [(s.name, s.checkpoint_key) for s in default_stages()] == list(
        zip(KEYS_STAGES, KEYS, strict=True)
    )


async def test_the_topic_text_is_the_requests_else_the_topics_raw_query(
    db_engine: Engine, worker_a: Session, tmp_path: Path
) -> None:
    trace: list[tuple[str, tuple[str, ...]]] = []
    first = stubs(db_engine, trace)
    job_id = claim(db_engine, worker_a, topic="retrieval augmented generation")
    await run(worker_a, job_id, tmp_path, first)
    assert first[0].topics == ["retrieval augmented generation"]

    second = stubs(db_engine, trace)
    job_id = claim(db_engine, worker_a, topic=None)  # no request: a job not from the API
    await run(worker_a, job_id, tmp_path, second)
    assert second[0].topics == ["RAG"]


async def test_an_unbound_session_is_refused(
    db_engine: Engine, db_session: Session, tmp_path: Path
) -> None:
    job_id = queue(db_engine)
    with pytest.raises(ValueError, match="bind_lease_owner"):
        await run(db_session, job_id, tmp_path, stubs(db_engine, []))
    assert stored(db_engine, job_id).status is JobStatus.QUEUED


# --------------------------------------------------------------------------- failure
async def test_a_failing_third_stage_fails_the_job_and_keeps_the_first_two_checkpoints(
    db_engine: Engine, worker_a: Session, tmp_path: Path
) -> None:
    """The plan's test: stage 3 raises -> `failed`, `error_type` set, stages 1-2 kept."""
    job_id = claim(db_engine, worker_a)
    trace: list[tuple[str, tuple[str, ...]]] = []
    stages = stubs(db_engine, trace, extract={"before": raising(RuntimeError("boom"))})
    outcome = await run(worker_a, job_id, tmp_path, stages)

    internal = Failure(PipelineErrorCode.INTERNAL_ERROR, MESSAGES[PipelineErrorCode.INTERNAL_ERROR])
    assert outcome == Outcome(OutcomeKind.FAILED, job_id, failure=internal, stage=JobStage.EXTRACT)
    assert [name for name, _ in trace] == ["search", "rank", "extract"]
    job = stored(db_engine, job_id)
    assert job.status is JobStatus.FAILED and job.finished_at is not None
    assert (job.error_type, job.error_message) == ("INTERNAL_ERROR", internal.message)
    assert job.checkpoint["search"] == {"by": "search"}
    assert job.checkpoint["rank"] == {"by": "rank"}
    assert "extract" not in job.checkpoint and job.stage is JobStage.RANK


INSUFFICIENT = InsufficientCoverage("rag", 3, 6)


@pytest.mark.parametrize(
    ("stage", "exc", "payloads", "code"),
    [
        ("search", NoPapersFound("none"), {}, PipelineErrorCode.NO_PAPERS_FOUND),
        ("search", ArxivHTTPError("503 at http://x", 503), {}, "UPSTREAM_ARXIV_ERROR"),
        ("search", httpx.ConnectError("refused"), {}, "UPSTREAM_ARXIV_ERROR"),
        ("search", TopicError("empty"), {}, "INVALID_TOPIC"),
        ("rank", TopicMismatch("other"), {}, "INTERNAL_ERROR"),
        ("rank", RankError("found no papers"), {"search": {"paper_ids": []}}, "NO_PAPERS_FOUND"),
        ("rank", RankError("missing rows"), {}, "INTERNAL_ERROR"),
        (
            "extract",
            FatalProviderError(ProviderError("client_error", "401", retryable=False)),
            {},
            "UPSTREAM_LLM_ERROR",
        ),
        ("extract", ExtractError("no rank checkpoint"), {}, "INTERNAL_ERROR"),
        ("graph", GraphError("bad checkpoint"), {}, "INTERNAL_ERROR"),
        ("map", LandscapeNotReady("no graph"), {}, "INTERNAL_ERROR"),
        (
            "map",
            INSUFFICIENT,
            {"extract": {"skipped_budget": ["2401.00001"]}},
            "LLM_BUDGET_EXCEEDED",
        ),
        ("map", INSUFFICIENT, {"extract": {"skipped_budget": []}}, "EXTRACTION_MOSTLY_FAILED"),
    ],
)
async def test_each_failure_is_stored_with_its_code(
    db_engine: Engine,
    worker_a: Session,
    tmp_path: Path,
    stage: str,
    exc: Exception,
    payloads: dict[str, dict[str, Any]],
    code: str,
) -> None:
    job_id = claim(db_engine, worker_a)
    per_stage: dict[str, dict[str, Any]] = {k: {"payload": v} for k, v in payloads.items()}
    per_stage.setdefault(stage, {})["before"] = raising(exc)
    outcome = await run(worker_a, job_id, tmp_path, stubs(db_engine, [], **per_stage))

    assert (outcome.kind, outcome.code, outcome.stage) == (
        OutcomeKind.FAILED,
        PipelineErrorCode(code),
        JobStage(stage),
    )
    job = stored(db_engine, job_id)
    assert (job.status, job.error_type) == (JobStatus.FAILED, code)
    assert job.error_message is not None
    assert job.error_message.startswith(MESSAGES[PipelineErrorCode(code)])


async def test_the_stored_message_never_carries_the_exceptions_text(
    db_engine: Engine, worker_a: Session, tmp_path: Path
) -> None:
    secret = "sk-ant-api03-SECRETSECRET"
    text = f"401 from https://api.anthropic.com/v1/messages?key={secret}: invalid x-api-key"
    exc = FatalProviderError(ProviderError("client_error", text, retryable=False, http_status=401))
    job_id = claim(db_engine, worker_a)
    with capture_logs() as logs:
        await run(
            worker_a, job_id, tmp_path, stubs(db_engine, [], extract={"before": raising(exc)})
        )
    job = stored(db_engine, job_id)
    assert job.error_type == "UPSTREAM_LLM_ERROR"
    assert job.error_message == MESSAGES[PipelineErrorCode.UPSTREAM_LLM_ERROR]
    for forbidden in (secret, "https://", "anthropic.com", "401"):
        assert forbidden not in (job.error_message or "")
    # The full exception goes to the log, with the classified code, never to the job row.
    failed = [e for e in logs if e["event"] == "pipeline_failed"]
    assert len(failed) == 1
    assert failed[0]["code"] == "UPSTREAM_LLM_ERROR" and failed[0]["stage"] == "extract"
    assert failed[0]["job_id"] == str(job_id) and failed[0]["exc_info"] is exc


async def test_stage_logs_carry_job_stage_and_seconds_but_no_topic_text(
    db_engine: Engine, worker_a: Session, tmp_path: Path
) -> None:
    job_id = claim(db_engine, worker_a, topic="a very particular phrasing of rag")
    with capture_logs() as logs:
        await run(worker_a, job_id, tmp_path, stubs(db_engine, []))
    finished = [e for e in logs if e["event"] == "stage_finished"]
    assert [e["stage"] for e in finished] == list(KEYS)
    assert all(e["job_id"] == str(job_id) and e["seconds"] >= 0 for e in finished)
    assert all("particular" not in str(e) for e in logs)


# ---------------------------------------------------------------------- configuration
@pytest.mark.parametrize(
    ("overrides", "make_client"),
    [
        ({"usd_to_inr": None}, True),  # no exchange rate: the INR cap means nothing
        ({"extraction_model": "mystery-model"}, True),  # no price for the model
        ({"landscape_model": "mystery-model"}, True),
        ({"anthropic_api_key": "", "use_llm_fixtures": False}, False),  # the real provider
        ({"llm_provider": "gemini", "use_llm_fixtures": False}, False),  # deferred
    ],
)
async def test_configuration_errors_fail_the_job_before_any_stage(
    db_engine: Engine,
    worker_a: Session,
    tmp_path: Path,
    overrides: dict[str, Any],
    make_client: bool,
) -> None:
    job_id = claim(db_engine, worker_a)
    trace: list[tuple[str, tuple[str, ...]]] = []
    config = PipelineDeps(
        settings=settings(tmp_path, **overrides),
        make_client=factory(Provider(never, priced=True)) if make_client else None,
    )
    outcome = await PipelineOrchestrator(config, stubs(db_engine, trace)).run(worker_a, job_id)

    assert (outcome.kind, outcome.code, outcome.stage) == (
        OutcomeKind.FAILED,
        PipelineErrorCode.SERVICE_NOT_CONFIGURED,
        None,
    )
    assert trace == []
    job = stored(db_engine, job_id)
    assert (job.status, job.error_type) == (JobStatus.FAILED, "SERVICE_NOT_CONFIGURED")
    assert set(job.checkpoint) == {"request"}


# --------------------------------------------------------------------------- resume
async def test_a_job_with_search_and_rank_checkpoints_resumes_at_extract(
    db_engine: Engine, worker_a: Session, tmp_path: Path
) -> None:
    job_id = claim(db_engine, worker_a)
    jobs = JobRepository(worker_a)
    job = jobs.ensure_running(job_id)
    jobs.update_progress(job, checkpoint={"search": {"paper_ids": ["2401.00001"]}})
    jobs.enter_stage(job, JobStage.RANK, checkpoint={"rank": {"selected": []}})
    worker_a.commit()

    trace: list[tuple[str, tuple[str, ...]]] = []
    stages = stubs(db_engine, trace)
    with capture_logs() as logs:
        outcome = await run(worker_a, job_id, tmp_path, stages)

    assert outcome.kind is OutcomeKind.COMPLETED
    assert [name for name, _ in trace] == ["extract", "graph", "map"]
    assert stages[0].topics == stages[1].topics == []  # never called
    skipped = [e["stage"] for e in logs if e["event"] == "stage_skipped"]
    assert skipped == ["search", "rank"]
    job = stored(db_engine, job_id)
    assert job.checkpoint["search"] == {"paper_ids": ["2401.00001"]}  # untouched
    assert job.checkpoint["rank"] == {"selected": []}


async def test_a_job_resumed_by_another_worker_runs_only_the_rest(
    db_engine: Engine, worker_a: Session, tmp_path: Path
) -> None:
    job_id = claim(db_engine, worker_a)
    stop = stubs(db_engine, [], graph={"before": raising(asyncio.CancelledError())})
    with pytest.raises(asyncio.CancelledError):
        await run(worker_a, job_id, tmp_path, stop)  # worker A dies during the graph stage
    take_over(db_engine, job_id)

    trace: list[tuple[str, tuple[str, ...]]] = []
    with Session(db_engine) as worker_b:
        bind_lease_owner(worker_b, B)
        outcome = await run(worker_b, job_id, tmp_path, stubs(db_engine, trace))
    assert outcome.kind is OutcomeKind.COMPLETED
    assert [name for name, _ in trace] == ["graph", "map"]
    job = stored(db_engine, job_id)
    assert (job.status, job.lease_owner, job.attempts) == (JobStatus.COMPLETE, B, 2)


# ----------------------------------------------------------------- lost and cancelled
async def test_a_lease_lost_during_a_stage_is_lost_and_nothing_is_written(
    db_engine: Engine, worker_a: Session, tmp_path: Path
) -> None:
    job_id = claim(db_engine, worker_a)
    trace: list[tuple[str, tuple[str, ...]]] = []
    stages = stubs(db_engine, trace, extract={"before": lambda ctx: take_over(db_engine, job_id)})
    outcome = await run(worker_a, job_id, tmp_path, stages)

    assert outcome == Outcome(OutcomeKind.LOST, job_id, stage=JobStage.EXTRACT)
    assert [name for name, _ in trace] == ["search", "rank", "extract"]
    job = stored(db_engine, job_id)
    assert (job.status, job.lease_owner, job.error_type) == (JobStatus.RUNNING, B, None)
    assert "extract" not in job.checkpoint and job.stage is JobStage.RANK


async def test_a_job_cancelled_by_the_api_mid_stage_is_lost_not_overwritten(
    db_engine: Engine, worker_a: Session, tmp_path: Path
) -> None:
    job_id = claim(db_engine, worker_a)
    stages = stubs(db_engine, [], rank={"before": lambda ctx: cancel_from_api(db_engine, job_id)})
    outcome = await run(worker_a, job_id, tmp_path, stages)

    assert (outcome.kind, outcome.stage) == (OutcomeKind.LOST, JobStage.RANK)
    job = stored(db_engine, job_id)
    assert (job.status, job.error_type, job.error_message) == (JobStatus.CANCELLED, None, None)
    assert "rank" not in job.checkpoint


async def test_an_error_after_a_cancel_does_not_overwrite_the_cancel(
    db_engine: Engine, worker_a: Session, tmp_path: Path
) -> None:
    """Failing the job must never mask what happened: the job is already cancelled."""

    def cancel_then_fail(ctx: StageContext) -> None:
        cancel_from_api(db_engine, job_id)
        raise FatalProviderError(ProviderError("client_error", "401", retryable=False))

    job_id = claim(db_engine, worker_a)
    with capture_logs() as logs:
        outcome = await run(
            worker_a, job_id, tmp_path, stubs(db_engine, [], extract={"before": cancel_then_fail})
        )
    assert (outcome.kind, outcome.failure) == (OutcomeKind.LOST, None)
    job = stored(db_engine, job_id)
    assert (job.status, job.error_type) == (JobStatus.CANCELLED, None)
    # The original error is still logged.
    assert any(e["event"] == "pipeline_failed_after_loss" for e in logs)


async def test_a_job_taken_over_before_the_run_starts_is_lost(
    db_engine: Engine, worker_a: Session, tmp_path: Path
) -> None:
    job_id = claim(db_engine, worker_a)
    take_over(db_engine, job_id)
    trace: list[tuple[str, tuple[str, ...]]] = []
    outcome = await run(worker_a, job_id, tmp_path, stubs(db_engine, trace))
    assert (outcome.kind, outcome.stage) == (OutcomeKind.LOST, None)
    assert trace == []


async def test_a_lapsed_lease_is_lost_and_left_for_recovery(
    db_engine: Engine, worker_a: Session, tmp_path: Path
) -> None:
    job_id = claim(db_engine, worker_a)

    def lapse(ctx: StageContext) -> None:
        job = JobRepository(ctx.session).ensure_running(ctx.job_id)
        raise LeaseExpired(job)

    outcome = await run(worker_a, job_id, tmp_path, stubs(db_engine, [], graph={"before": lapse}))
    assert (outcome.kind, outcome.stage) == (OutcomeKind.LOST, JobStage.GRAPH)
    job = stored(db_engine, job_id)
    assert (job.status, job.lease_owner, job.error_type) == (JobStatus.RUNNING, A, None)
    assert "extract" in job.checkpoint and "graph" not in job.checkpoint


async def test_cancellation_propagates_and_leaves_the_job_as_it_was(
    db_engine: Engine, worker_a: Session, tmp_path: Path
) -> None:
    job_id = claim(db_engine, worker_a)
    before_cancel: dict[str, Any] = {}

    async def stop(ctx: StageContext) -> None:
        JobRepository(ctx.session).update_progress(
            JobRepository(ctx.session).ensure_running(ctx.job_id), detail={"half": "written"}
        )  # pending, never committed
        before_cancel.update(stored(db_engine, ctx.job_id).checkpoint)
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await run(worker_a, job_id, tmp_path, stubs(db_engine, [], rank={"before": stop}))
    job = stored(db_engine, job_id)
    assert (job.status, job.lease_owner, job.error_type) == (JobStatus.RUNNING, A, None)
    assert job.checkpoint == before_cancel and "rank" not in job.checkpoint
    assert "half" not in job.stage_detail


async def test_a_task_cancelled_mid_stage_propagates(
    db_engine: Engine, worker_a: Session, tmp_path: Path
) -> None:
    job_id = claim(db_engine, worker_a)
    entered = asyncio.Event()

    async def hang(ctx: StageContext) -> None:
        entered.set()
        await asyncio.Event().wait()

    task = asyncio.create_task(
        run(worker_a, job_id, tmp_path, stubs(db_engine, [], extract={"before": hang}))
    )
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    job = stored(db_engine, job_id)
    assert (job.status, job.stage, job.error_type) == (JobStatus.RUNNING, JobStage.RANK, None)


async def test_a_stage_set_that_never_completes_the_job_fails_it(
    db_engine: Engine, worker_a: Session, tmp_path: Path
) -> None:
    job_id = claim(db_engine, worker_a)
    outcome = await run(worker_a, job_id, tmp_path, stubs(db_engine, [])[:2])
    assert (outcome.kind, outcome.code) == (OutcomeKind.FAILED, PipelineErrorCode.INTERNAL_ERROR)
    assert stored(db_engine, job_id).status is JobStatus.FAILED


# --------------------------------------------------------------------------- classify
def job_stub() -> Job:
    return Job(id=uuid.uuid4(), topic_id=1, status=JobStatus.CANCELLED)


@pytest.mark.parametrize(
    ("exc", "stage", "checkpoint", "code"),
    [
        (NoPapersFound("x"), JobStage.SEARCH, {}, "NO_PAPERS_FOUND"),
        (RankError("x"), JobStage.RANK, {"search": {"paper_ids": []}}, "NO_PAPERS_FOUND"),
        (RankError("x"), JobStage.RANK, {"search": {"paper_ids": ["1"]}}, "INTERNAL_ERROR"),
        (RankError("x"), JobStage.RANK, {}, "INTERNAL_ERROR"),
        (RankError("x"), JobStage.EXTRACT, {"search": {"paper_ids": []}}, "INTERNAL_ERROR"),
        (ArxivHTTPError("x", 500), JobStage.SEARCH, {}, "UPSTREAM_ARXIV_ERROR"),
        (ArxivParseError("x"), JobStage.SEARCH, {}, "UPSTREAM_ARXIV_ERROR"),
        (httpx.ReadTimeout("x"), JobStage.SEARCH, {}, "UPSTREAM_ARXIV_ERROR"),
        (httpx.ReadTimeout("x"), JobStage.MAP, {}, "INTERNAL_ERROR"),
        (ArxivHTTPError("x", 500), JobStage.RANK, {}, "INTERNAL_ERROR"),
        (
            FatalProviderError(ProviderError("client_error", "x", retryable=False)),
            JobStage.MAP,
            {},
            "UPSTREAM_LLM_ERROR",
        ),
        (BudgetExhausted("x"), JobStage.EXTRACT, {}, "LLM_BUDGET_EXCEEDED"),
        (INSUFFICIENT, JobStage.MAP, {"extract": {"skipped_budget": ["1"]}}, "LLM_BUDGET_EXCEEDED"),
        (INSUFFICIENT, JobStage.MAP, {"extract": {}}, "EXTRACTION_MOSTLY_FAILED"),
        (INSUFFICIENT, JobStage.MAP, {}, "EXTRACTION_MOSTLY_FAILED"),
        (LLMConfigError("x"), None, {}, "SERVICE_NOT_CONFIGURED"),
        (UnknownModelPrice("x"), None, {}, "SERVICE_NOT_CONFIGURED"),
        (TopicError("x"), JobStage.SEARCH, {}, "INVALID_TOPIC"),
        (TopicMismatch("x"), JobStage.RANK, {}, "INTERNAL_ERROR"),
        (JobAbandoned(job_stub()), JobStage.RANK, {}, "JOB_ABANDONED"),
        (LeaseLost(job_stub(), A), JobStage.RANK, {}, "JOB_ABANDONED"),
        (LandscapeNotReady("x"), JobStage.MAP, {}, "INTERNAL_ERROR"),
        (GraphError("x"), JobStage.GRAPH, {}, "INTERNAL_ERROR"),
        (ExtractError("x"), JobStage.EXTRACT, {}, "INTERNAL_ERROR"),
        (ValueError("x"), None, {}, "INTERNAL_ERROR"),
        (KeyError("x"), JobStage.MAP, {}, "INTERNAL_ERROR"),
    ],
)
def test_classify(
    exc: BaseException, stage: JobStage | None, checkpoint: dict[str, Any], code: str
) -> None:
    failure = classify(exc, stage, checkpoint=checkpoint)
    assert failure.code is PipelineErrorCode(code)
    assert failure.message.startswith(MESSAGES[failure.code])


def test_coverage_failures_state_their_counts_and_nothing_else() -> None:
    failure = classify(INSUFFICIENT, JobStage.MAP)
    assert failure.message == (
        MESSAGES[PipelineErrorCode.EXTRACTION_MOSTLY_FAILED] + " 3 usable papers, 6 needed."
    )


def test_no_exception_text_reaches_a_message() -> None:
    marker = "https://leak.example/sk-ant-0000"
    exceptions: list[BaseException] = [
        NoPapersFound(marker),
        ArxivHTTPError(marker, 500),
        FatalProviderError(ProviderError("client_error", marker, retryable=False)),
        LLMConfigError(marker),
        TopicMismatch(marker),
        RuntimeError(marker),
    ]
    for exc in exceptions:
        for stage in (None, *KEYS_STAGES):
            assert marker not in classify(exc, stage).message


def test_topic_too_broad_is_catalogued_but_never_emitted() -> None:
    assert PipelineErrorCode.TOPIC_TOO_BROAD in MESSAGES
    from app.pipeline.errors import RULES

    assert all(rule.code is not PipelineErrorCode.TOPIC_TOO_BROAD for rule in RULES)


@pytest.mark.parametrize(
    ("error_type", "code"),
    [
        (None, None),
        ("UPSTREAM_ARXIV_ERROR", PipelineErrorCode.UPSTREAM_ARXIV_ERROR),
        ("NO_PAPERS_FOUND", PipelineErrorCode.NO_PAPERS_FOUND),
        (ABANDONED, PipelineErrorCode.JOB_ABANDONED),
        ("ArxivHTTPError", PipelineErrorCode.INTERNAL_ERROR),  # a CLI job's class name
    ],
)
def test_code_for_error_type(error_type: str | None, code: PipelineErrorCode | None) -> None:
    assert code_for_error_type(error_type) is code


def test_the_job_request_round_trips_through_the_checkpoint() -> None:
    request = JobRequest("mixture of experts", force_refresh=True)
    checkpoint = request.to_checkpoint()
    assert checkpoint == {"request": {"topic": "mixture of experts", "force_refresh": True}}
    assert JobRequest.from_checkpoint(checkpoint) == request
    assert JobRequest.from_checkpoint({}) is None
    assert JobRequest.from_checkpoint({"request": {"topic": 3}}) is None
    assert JobRequest.from_checkpoint({"request": {"topic": "x"}}) == JobRequest("x", False)


# ------------------------------------------------------------------ review fixes (S4)
class CommitsThenRaises(Stub):
    """A map stage that stores the landscape and completes the job (committed), then fails
    writing data/out/<slug>.json, as `build_landscape_in_job` can."""

    async def run(self, ctx: StageContext) -> StageResult:
        await super().run(ctx)
        ctx.session.commit()
        raise OSError("disk full")


async def test_an_error_after_the_landscape_is_committed_still_completes_the_run(
    db_engine: Engine, worker_a: Session, tmp_path: Path
) -> None:
    job_id = claim(db_engine, worker_a)
    trace: list[tuple[str, tuple[str, ...]]] = []
    stages: list[Stub] = [
        *stubs(db_engine, trace)[:4],
        CommitsThenRaises(JobStage.MAP, db_engine, trace),
    ]
    outcome = await run(worker_a, job_id, tmp_path, stages)
    assert outcome == Outcome(OutcomeKind.COMPLETED, job_id, landscape_id=LANDSCAPE_ID)
    job = stored(db_engine, job_id)
    assert (job.status, job.error_type) == (JobStatus.COMPLETE, None)


async def test_an_invalid_alias_table_fails_the_job_before_any_stage(
    db_engine: Engine, worker_a: Session, tmp_path: Path
) -> None:
    """The graph stage reads the alias table only after paid extraction: it is checked first."""
    bad = tmp_path / "aliases.yaml"
    bad.write_text("not: [valid", encoding="utf-8")
    job_id = claim(db_engine, worker_a)
    trace: list[tuple[str, tuple[str, ...]]] = []
    outcome = await run(
        worker_a, job_id, tmp_path, stubs(db_engine, trace), concept_aliases_path=bad
    )
    assert outcome.code is PipelineErrorCode.SERVICE_NOT_CONFIGURED and outcome.stage is None
    assert trace == []
    assert stored(db_engine, job_id).checkpoint == JobRequest("RAG").to_checkpoint()
