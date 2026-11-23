"""Phase 7 step S5: the asyncio worker (`app.worker.runner`).

The worker drives the orchestrator with the stub stages of `test_orchestrator.py` (the real
stages are driven in `test_resume.py`). Sessions bound to other owners stand in for other
worker processes, an unbound session for the API. Nothing reaches the network.
"""

from __future__ import annotations

import asyncio
import sqlite3
import uuid
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import structlog
from sqlalchemy import Engine, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.config import Settings
from app.pipeline import extract
from app.pipeline.errors import is_transient_database_error
from app.pipeline.orchestrator import Outcome, OutcomeKind, PipelineOrchestrator
from app.pipeline.stages import StageContext
from app.storage.db import make_session_factory
from app.storage.models import Insight, Job, JobStage, JobStatus
from app.storage.repositories import (
    ABANDONED,
    JobRepository,
    TopicRepository,
    bind_lease_owner,
    utcnow,
)
from app.worker import runner
from app.worker.runner import JobRun, RunResult, Worker, WorkerConfig, WorkerNotReady
from tests.test_orchestrator import (
    KEYS_STAGES,
    Action,
    Stub,
    cancel_from_api,
    deps,
    queue,
    stored,
    take_over,
)

A, B = "worker-a", "worker-b"
POLL = 0.01


@pytest.fixture(autouse=True)
def fresh_structlog() -> None:
    structlog.reset_defaults()


# ------------------------------------------------------------------------- helpers
def config(**overrides: Any) -> WorkerConfig:
    values: dict[str, Any] = {"poll_seconds": POLL, "max_attempts": 3, "resume_jobs": True}
    return WorkerConfig(**{**values, **overrides})


def stages(engine: Engine, **before: Action) -> list[Stub]:
    trace: list[tuple[str, tuple[str, ...]]] = []
    return [Stub(s, engine, trace, before=before.get(s.value)) for s in KEYS_STAGES]


def worker(
    engine: Engine,
    tmp_path: Path,
    stage_list: list[Stub] | None = None,
    *,
    owner: str = A,
    **cfg: Any,
) -> Worker:
    orchestrator = PipelineOrchestrator(deps(tmp_path), stage_list or stages(engine))
    return Worker(make_session_factory(engine), orchestrator, config(**cfg), owner=owner)


def ran(stage_list: list[Stub]) -> list[str]:
    return [s.name.value for s in stage_list if s.topics]


def hang(
    started: asyncio.Event | None = None, *, first: Callable[[], None] | None = None
) -> Action:
    """A stage action that (optionally) disturbs the job, then waits forever."""

    async def action(ctx: StageContext) -> None:
        if first is not None:
            first()
        if started is not None:
            started.set()
        await asyncio.Event().wait()

    return action


def expire(engine: Engine, job_id: uuid.UUID, *, owner: str | None, attempts: int = 1) -> None:
    """Make the job a running job whose lease expired, held by `owner` (None: the CLI)."""
    with Session(engine) as admin:
        job = admin.get(Job, job_id)
        assert job is not None
        job.status, job.stage = JobStatus.RUNNING, JobStage.SEARCH
        job.started_at = utcnow() - timedelta(hours=1)
        job.lease_expires_at = utcnow() - timedelta(minutes=5)
        job.lease_owner, job.attempts = owner, attempts
        admin.commit()


def queue_topic(engine: Engine, slug: str) -> uuid.UUID:
    with Session(engine) as api:
        row, _ = TopicRepository(api).get_or_create(slug, slug, [])
        job = JobRepository(api).create(row.id)
        job.checkpoint = {"request": {"topic": slug, "force_refresh": False}}
        api.commit()
        return job.id


def locked() -> OperationalError:
    return OperationalError("UPDATE jobs", None, sqlite3.OperationalError("database is locked"))


# ---------------------------------------------------------------- taking and running
async def test_an_idle_worker_finds_nothing(db_engine: Engine, tmp_path: Path) -> None:
    assert await worker(db_engine, tmp_path).run_once() is None


async def test_a_queued_job_is_claimed_and_run_to_completion(
    db_engine: Engine, tmp_path: Path
) -> None:
    job_id = queue(db_engine)
    stage_list = stages(db_engine)
    run = await worker(db_engine, tmp_path, stage_list).run_once()

    assert run is not None and run.job_id == job_id
    assert (run.result, run.resumed) == (RunResult.COMPLETED, False)
    assert run.outcome is not None and run.outcome.kind is OutcomeKind.COMPLETED
    assert ran(stage_list) == ["search", "rank", "extract", "graph", "map"]
    job = stored(db_engine, job_id)
    assert (job.status, job.lease_owner, job.attempts) == (JobStatus.COMPLETE, A, 1)


async def test_a_stage_failure_is_recorded_by_the_orchestrator(
    db_engine: Engine, tmp_path: Path
) -> None:
    job_id = queue(db_engine)

    def boom(ctx: StageContext) -> None:
        raise RuntimeError("bug")

    run = await worker(db_engine, tmp_path, stages(db_engine, extract=boom)).run_once()

    assert run is not None and run.result is RunResult.FAILED
    job = stored(db_engine, job_id)
    assert (job.status, job.error_type) == (JobStatus.FAILED, "INTERNAL_ERROR")
    assert set(job.checkpoint) == {"request", "search", "rank"}


async def test_an_expired_worker_job_is_resumed_before_a_queued_one(
    db_engine: Engine, tmp_path: Path
) -> None:
    dead = queue_topic(db_engine, "older")
    expire(db_engine, dead, owner="dead-worker")
    with Session(db_engine) as admin:  # the dead worker had finished search and rank
        job = admin.get(Job, dead)
        assert job is not None
        job.checkpoint = {**job.checkpoint, "search": {"by": "x"}, "rank": {"by": "x"}}
        admin.commit()
    waiting = queue(db_engine)
    stage_list = stages(db_engine)
    run = await worker(db_engine, tmp_path, stage_list).run_once()

    assert run is not None and (run.job_id, run.resumed) == (dead, True)
    assert run.result is RunResult.COMPLETED
    assert ran(stage_list) == ["extract", "graph", "map"]  # resumed at its checkpoint
    job = stored(db_engine, dead)
    assert (job.status, job.lease_owner, job.attempts) == (JobStatus.COMPLETE, A, 2)
    assert stored(db_engine, waiting).status is JobStatus.QUEUED


async def test_recovery_fails_unresumable_jobs_and_spares_a_live_one(
    db_engine: Engine, tmp_path: Path
) -> None:
    cli = queue_topic(db_engine, "cli")
    expire(db_engine, cli, owner=None)
    worn_out = queue_topic(db_engine, "worn")
    expire(db_engine, worn_out, owner="dead-worker", attempts=3)
    live = queue_topic(db_engine, "live")
    with Session(db_engine) as other:
        bind_lease_owner(other, B)
        assert JobRepository(other).claim_next(B) is not None
        other.commit()

    assert await worker(db_engine, tmp_path).run_once() is None

    for job_id in (cli, worn_out):
        job = stored(db_engine, job_id)
        assert (job.status, job.error_type) == (JobStatus.FAILED, ABANDONED)
    job = stored(db_engine, live)
    assert (job.status, job.lease_owner) == (JobStatus.RUNNING, B)


async def test_with_resume_off_an_expired_worker_job_is_failed_not_resumed(
    db_engine: Engine, tmp_path: Path
) -> None:
    dead = queue_topic(db_engine, "dead")
    expire(db_engine, dead, owner="dead-worker")
    stage_list = stages(db_engine)

    assert await worker(db_engine, tmp_path, stage_list, resume_jobs=False).run_once() is None

    job = stored(db_engine, dead)
    assert (job.status, job.error_type) == (JobStatus.FAILED, ABANDONED)
    assert ran(stage_list) == []


# ----------------------------------------------------------- stopping a running job
async def test_an_api_cancel_stops_the_run_and_writes_nothing(
    db_engine: Engine, tmp_path: Path
) -> None:
    job_id = queue(db_engine)
    stage_list = stages(db_engine, extract=hang(first=lambda: cancel_from_api(db_engine, job_id)))
    run = await asyncio.wait_for(worker(db_engine, tmp_path, stage_list).run_once(), 5)

    assert run is not None and run.result is RunResult.CANCELLED
    job = stored(db_engine, job_id)
    assert job.status is JobStatus.CANCELLED and job.error_type is None
    assert set(job.checkpoint) == {"request", "search", "rank"}
    assert ran(stage_list) == ["search", "rank", "extract"]


async def test_a_job_taken_over_by_another_worker_is_dropped(
    db_engine: Engine, tmp_path: Path
) -> None:
    job_id = queue(db_engine)
    stage_list = stages(db_engine, graph=hang(first=lambda: take_over(db_engine, job_id)))
    run = await asyncio.wait_for(worker(db_engine, tmp_path, stage_list).run_once(), 5)

    assert run is not None and run.result is RunResult.LOST
    job = stored(db_engine, job_id)
    assert (job.status, job.lease_owner) == (JobStatus.RUNNING, B)
    assert "graph" not in job.checkpoint


async def test_a_shutdown_releases_the_job_and_the_next_worker_resumes_it(
    db_engine: Engine, tmp_path: Path
) -> None:
    job_id = queue(db_engine)
    started, stop = asyncio.Event(), asyncio.Event()
    first = worker(db_engine, tmp_path, stages(db_engine, extract=hang(started)))
    task = asyncio.create_task(first.run_once(stop))
    await asyncio.wait_for(started.wait(), 5)
    stop.set()
    run = await asyncio.wait_for(task, 5)

    assert run is not None and run.result is RunResult.RELEASED
    job = stored(db_engine, job_id)
    assert (job.status, job.lease_owner, job.attempts) == (JobStatus.RUNNING, A, 0)

    # The lease ended at release, so the next worker resumes the job at once.
    stage_list = stages(db_engine)
    again = await worker(db_engine, tmp_path, stage_list, owner=B).run_once()
    assert again is not None and (again.job_id, again.resumed) == (job_id, True)
    assert again.result is RunResult.COMPLETED
    assert ran(stage_list) == ["extract", "graph", "map"]
    assert stored(db_engine, job_id).attempts == 1


async def test_cancelling_the_worker_itself_releases_its_job(
    db_engine: Engine, tmp_path: Path
) -> None:
    job_id = queue(db_engine)
    started = asyncio.Event()
    task = asyncio.create_task(
        worker(db_engine, tmp_path, stages(db_engine, rank=hang(started))).run_once()
    )
    await asyncio.wait_for(started.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    job = stored(db_engine, job_id)
    assert (job.status, job.attempts) == (JobStatus.RUNNING, 0)
    with Session(db_engine) as other:  # released: any worker may reclaim it at once
        bind_lease_owner(other, B)
        assert JobRepository(other).reclaim_expired(B, max_attempts=3) is not None


# -------------------------------------------------------- transient database errors
async def test_a_database_lock_gives_the_job_back_for_a_counted_retry(
    db_engine: Engine, tmp_path: Path
) -> None:
    job_id = queue(db_engine)
    calls = 0

    def locked_once(ctx: StageContext) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise locked()

    stage_list = stages(db_engine, extract=locked_once)
    w = worker(db_engine, tmp_path, stage_list)
    run = await w.run_once()

    assert run is not None and run.result is RunResult.RETRY
    assert run.outcome is not None and run.outcome.kind is OutcomeKind.INTERRUPTED
    job = stored(db_engine, job_id)
    assert (job.status, job.attempts, job.error_type) == (JobStatus.RUNNING, 1, None)
    assert set(job.checkpoint) == {"request", "search", "rank"}

    again = await w.run_once()
    assert again is not None and (again.result, again.resumed) == (RunResult.COMPLETED, True)
    assert stored(db_engine, job_id).attempts == 2


async def test_a_job_that_keeps_hitting_locks_ends_abandoned_after_max_attempts(
    db_engine: Engine, tmp_path: Path
) -> None:
    job_id = queue(db_engine)

    def always_locked(ctx: StageContext) -> None:
        raise locked()

    w = worker(db_engine, tmp_path, stages(db_engine, search=always_locked), max_attempts=2)
    results = [await w.run_once() for _ in range(3)]

    assert [r.result if r else None for r in results] == [RunResult.RETRY, RunResult.RETRY, None]
    job = stored(db_engine, job_id)
    assert (job.status, job.error_type, job.attempts) == (JobStatus.FAILED, ABANDONED, 2)


@pytest.mark.parametrize(
    ("exc", "transient"),
    [
        (locked(), True),
        (OperationalError("x", None, sqlite3.OperationalError("database table is locked")), True),
        (OperationalError("x", None, sqlite3.OperationalError("no such table: jobs")), False),
        (OperationalError("x", None, sqlite3.OperationalError("disk I/O error")), False),
        (IntegrityError("x", None, sqlite3.IntegrityError("database is locked")), False),
        (RuntimeError("database is locked"), False),
    ],
)
def test_only_lock_errors_are_transient(exc: BaseException, transient: bool) -> None:
    assert is_transient_database_error(exc) is transient


def test_the_sqlite_error_code_decides_when_the_driver_reports_one() -> None:
    busy = sqlite3.OperationalError("whatever the message")
    busy.sqlite_errorcode = 5 | (2 << 8)  # an extended SQLITE_BUSY code
    full = sqlite3.OperationalError("database is locked")  # the code wins over the text
    full.sqlite_errorcode = 13  # SQLITE_FULL
    assert is_transient_database_error(OperationalError("x", None, busy))
    assert not is_transient_database_error(OperationalError("x", None, full))


# ----------------------------------------------------------------- the catch-all
class Exploding(PipelineOrchestrator):
    """An orchestrator whose run escapes with an error (a database error while recording an
    outcome, for instance)."""

    def __init__(self, inner: PipelineOrchestrator, exc: BaseException) -> None:
        super().__init__(inner.deps, inner.stages)
        self.exc = exc
        self.sessions: list[Session] = []

    async def run(self, session: Session, job_id: uuid.UUID) -> Outcome:
        self.sessions.append(session)
        raise self.exc


async def test_an_error_escaping_the_orchestrator_leaves_the_job_to_lease_recovery(
    db_engine: Engine, tmp_path: Path
) -> None:
    job_id = queue(db_engine)
    inner = PipelineOrchestrator(deps(tmp_path), stages(db_engine))
    exploding = Exploding(inner, RuntimeError("could not record the outcome"))
    w = Worker(make_session_factory(db_engine), exploding, config(), owner=A)
    run = await w.run_once()

    assert run is not None and run.result is RunResult.CRASHED
    job = stored(db_engine, job_id)
    assert (job.status, job.lease_owner, job.attempts) == (JobStatus.RUNNING, A, 1)
    assert job.lease_expires_at is not None  # kept: recovery resumes it once it expires
    assert await w.run_once() is None  # the lease is live, so nobody takes it yet
    assert len(exploding.sessions) == 1


async def test_a_queue_read_failure_is_logged_and_the_worker_carries_on(
    db_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    queue(db_engine)

    def broken(self: JobRepository, owner: str, **kw: Any) -> None:
        raise locked()

    w = worker(db_engine, tmp_path)
    with monkeypatch.context() as patch:
        patch.setattr(JobRepository, "claim_next", broken)
        assert await w.run_once() is None
    run = await w.run_once()
    assert run is not None and run.result is RunResult.COMPLETED


# ------------------------------------------------------------- the loop and startup
async def test_a_misconfigured_worker_refuses_to_start_and_claims_nothing(
    db_engine: Engine, tmp_path: Path
) -> None:
    job_id = queue(db_engine)
    orchestrator = PipelineOrchestrator(deps(tmp_path, usd_to_inr=None), stages(db_engine))
    w = Worker(make_session_factory(db_engine), orchestrator, config(), owner=A)

    with pytest.raises(WorkerNotReady, match="USD_TO_INR"):
        await w.run(asyncio.Event())
    assert stored(db_engine, job_id).status is JobStatus.QUEUED


async def test_the_loop_runs_every_queued_job_then_stops_when_asked(
    db_engine: Engine, tmp_path: Path
) -> None:
    first, second = queue_topic(db_engine, "one"), queue_topic(db_engine, "two")
    w = worker(db_engine, tmp_path)
    finished: list[JobRun] = []
    real = w.run_once

    async def recording(stop: asyncio.Event | None = None) -> JobRun | None:
        run = await real(stop)
        if run is not None:
            finished.append(run)
        return run

    w.run_once = recording  # type: ignore[method-assign]
    stop = asyncio.Event()
    loop = asyncio.create_task(w.run(stop))
    for _ in range(500):
        if len(finished) == 2:
            break
        await asyncio.sleep(POLL)
    stop.set()
    await asyncio.wait_for(loop, 5)

    assert [r.job_id for r in finished] == [first, second]
    assert all(r.result is RunResult.COMPLETED for r in finished)


def test_worker_identities_are_unique_per_process_start() -> None:
    assert runner.worker_identity() != runner.worker_identity()


async def test_run_worker_builds_one_provider_and_closes_it(
    db_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_id = queue(db_engine)
    built: list[Any] = []

    class Closable:
        name = "closable"

        def __init__(self) -> None:
            self.closed = False
            built.append(self)

        def ledger_model(self, model: str) -> str:
            return f"fixture/{model}"

        async def send(self, request: Any) -> Any:
            raise AssertionError("no request expected")

        async def aclose(self) -> None:
            self.closed = True

    monkeypatch.setattr(extract, "make_provider", lambda settings: Closable())
    settings = Settings(
        _env_file=None,
        usd_to_inr=80.0,
        data_dir=tmp_path / "data",
        database_url=db_engine.url.render_as_string(hide_password=False),
    )
    stop = asyncio.Event()
    stop.set()  # stop at once: only startup and shutdown are exercised
    await runner.run_worker(settings, stop)

    assert len(built) == 1 and built[0].closed
    assert stored(db_engine, job_id).status is JobStatus.QUEUED


# --------------------------------------------------------- the API key is a secret
def test_the_api_key_is_masked_everywhere_but_where_it_is_read() -> None:
    settings = Settings(_env_file=None, anthropic_api_key="sk-secret-value")
    assert settings.anthropic_api_key.get_secret_value() == "sk-secret-value"
    for shown in (repr(settings), str(settings), settings.model_dump_json()):
        assert "sk-secret-value" not in shown


def test_release_can_keep_the_attempt_counted(db_engine: Engine) -> None:
    queue(db_engine)
    with Session(db_engine) as session:
        bind_lease_owner(session, A)
        jobs = JobRepository(session)
        job = jobs.claim_next(A)
        assert job is not None and job.attempts == 1
        jobs.release(job, count_attempt=True)
        session.commit()
        assert job.attempts == 1
    with Session(db_engine) as other:  # the lease ended: another worker may take it now
        bind_lease_owner(other, B)
        taken = JobRepository(other).reclaim_expired(B, max_attempts=3)
        assert taken is not None and taken.attempts == 2


# ------------------------------------------------------------- review follow-ups
async def test_a_job_reaped_mid_run_ends_lost_and_stays_failed(
    db_engine: Engine, tmp_path: Path
) -> None:
    job_id = queue(db_engine)

    def reap(ctx: StageContext) -> None:
        expire(db_engine, job_id, owner=A)
        with Session(db_engine) as sweeper:
            assert JobRepository(sweeper).fail_stale(include_worker_jobs=True)
            sweeper.commit()

    run = await worker(db_engine, tmp_path, stages(db_engine, rank=reap)).run_once()

    assert run is not None and run.result is RunResult.LOST
    job = stored(db_engine, job_id)
    assert (job.status, job.error_type) == (JobStatus.FAILED, ABANDONED)
    assert "rank" not in job.checkpoint


async def test_a_shutdown_after_a_takeover_releases_nothing(
    db_engine: Engine, tmp_path: Path
) -> None:
    job_id = queue(db_engine)
    stop = asyncio.Event()

    def taken_then_stopped() -> None:
        take_over(db_engine, job_id)
        stop.set()

    stage_list = stages(db_engine, extract=hang(first=taken_then_stopped))
    run = await asyncio.wait_for(worker(db_engine, tmp_path, stage_list).run_once(stop), 5)

    assert run is not None and run.result is RunResult.LOST
    job = stored(db_engine, job_id)
    assert (job.status, job.lease_owner, job.attempts) == (JobStatus.RUNNING, B, 2)


async def test_with_resume_off_a_released_job_is_failed_on_the_next_turn(
    db_engine: Engine, tmp_path: Path
) -> None:
    job_id = queue(db_engine)
    started, stop = asyncio.Event(), asyncio.Event()
    first = worker(db_engine, tmp_path, stages(db_engine, rank=hang(started)), resume_jobs=False)
    task = asyncio.create_task(first.run_once(stop))
    await asyncio.wait_for(started.wait(), 5)
    stop.set()
    run = await asyncio.wait_for(task, 5)
    assert run is not None and run.result is RunResult.RELEASED

    stage_list = stages(db_engine)
    assert await worker(db_engine, tmp_path, stage_list, resume_jobs=False).run_once() is None
    job = stored(db_engine, job_id)
    assert (job.status, job.error_type) == (JobStatus.FAILED, ABANDONED)
    assert ran(stage_list) == []


class CommitThenLock(Stub):
    """A map stage that commits the landscape and the job's completion, then hits a lock
    (as a later write would)."""

    async def run(self, ctx: StageContext) -> Any:
        result = await super().run(ctx)
        ctx.session.commit()
        raise locked()
        return result  # pragma: no cover


async def test_a_lock_after_completion_is_still_completed(
    db_engine: Engine, tmp_path: Path
) -> None:
    job_id = queue(db_engine)
    stage_list = stages(db_engine)
    trace: list[tuple[str, tuple[str, ...]]] = []
    stage_list[-1] = CommitThenLock(JobStage.MAP, db_engine, trace)
    run = await worker(db_engine, tmp_path, stage_list).run_once()

    assert run is not None and run.result is RunResult.COMPLETED
    assert stored(db_engine, job_id).status is JobStatus.COMPLETE


async def test_a_worker_stopped_mid_extraction_is_resumed_by_another_without_paying_twice(
    db_engine: Engine, tmp_path: Path
) -> None:
    """The plan's resume test, through the worker loop and the real stages: the job resumes at
    `extract` and sends no request for a paper whose insight was already saved."""
    from tests import test_resume as real

    job_id = queue(db_engine)
    hung = real.Scripted(hang_after=3)
    first = Worker(
        make_session_factory(db_engine),
        PipelineOrchestrator(real.deps(tmp_path, hung)),
        config(),
        owner=A,
    )
    task = asyncio.create_task(first.run_once())
    await asyncio.wait_for(hung.hanging.wait(), 30)
    task.cancel()  # the worker is stopped with a request in flight
    with pytest.raises(asyncio.CancelledError):
        await task

    with Session(db_engine) as check:
        saved = set(check.scalars(select(Insight.paper_id)))
    assert len(saved) == 3
    before = real.calls_by_paper(db_engine, job_id)

    fresh = real.Scripted()
    second = Worker(
        make_session_factory(db_engine),
        PipelineOrchestrator(real.deps(tmp_path, fresh, real.arxiv(status=500))),
        config(),
        owner=B,
    )
    run = await second.run_once()

    assert run is not None and (run.result, run.resumed) == (RunResult.COMPLETED, True)
    job = stored(db_engine, job_id)
    selected = {s["paper_id"] for s in job.checkpoint["rank"]["selected"]}
    assert sorted(fresh.extractions()) == sorted(selected - saved)
    after = real.calls_by_paper(db_engine, job_id)
    assert all(after[pid] == before[pid] for pid in saved)
    assert (job.status, job.lease_owner) == (JobStatus.COMPLETE, B)
