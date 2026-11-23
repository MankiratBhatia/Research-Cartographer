"""The asyncio worker: claims queued jobs and runs them through the pipeline (Phase 7, S5).

One `Worker` runs one job at a time. Each turn of its loop:

1. **Recovery.** Running jobs whose lease expired and that no worker may resume are failed
   (`fail_unresumable`: CLI jobs, and worker jobs already claimed `WORKER_MAX_ATTEMPTS`
   times). With `RESUME_JOBS=false`, every expired running job is failed instead
   (`fail_stale(include_worker_jobs=True)`), including one released at shutdown or given
   back for a retry: resume off means no job is ever continued, so neither path retries.
   Only expired leases are ever touched, so another worker's live job is never killed
   (plan 14.3, CLAUDE.md "Phase 7 worker startup recovery").
   The sweep runs every turn, not only at startup, so it also covers workers that die while
   this one keeps running.
2. **Take a job.** With `RESUME_JOBS=true`, the oldest resumable expired job first
   (`reclaim_expired`), else the oldest queued job (`claim_next`). Both are one conditional
   UPDATE, so racing workers cannot take the same job.
3. **Run it** with `PipelineOrchestrator.run` on a fresh session bound to this worker
   (`bind_lease_owner`), so every job write is fenced on this worker still holding the lease.

If there was nothing to do, the worker waits `WORKER_POLL_SECONDS` (or until it is stopped).

While a job runs, a watcher reads the job's row every `WORKER_POLL_SECONDS` on its own
session and cancels the run when the API cancelled the job or another worker took it over.
The rank and graph stages are synchronous and CPU-bound and block the event loop while they
run, so the watcher (and anything else on the loop) waits for them: their duration is far
below the 20-minute lease, and every progress update renews the lease.

How a run ends (`RunResult`) and what the worker then writes:

| result | cause | the worker writes |
|---|---|---|
| `completed` / `failed` | the orchestrator's outcome | nothing more (the orchestrator did) |
| `lost` | another worker took the job, or it was reaped | nothing |
| `cancelled` | the API cancelled the job | nothing (the API already did) |
| `released` | the worker is stopping | `release()`: lease ended now, attempt refunded |
| `retry` | a transient database error (`interrupted`) | `release(count_attempt=True)` |
| `crashed` | any other error escaping the orchestrator | nothing: lease recovery resumes it |

`released` and `retry` become `lost` when the job could not be given back (it had completed,
been reaped or been taken over meanwhile). After a `retry` the loop waits one poll before
its next turn.

A `released` or `retry` job is reclaimed at once by the next worker turn and resumes from its
checkpoint; `retry` keeps its attempt counted, so a job that keeps failing that way ends
`Abandoned` after `WORKER_MAX_ATTEMPTS`. A `crashed` job keeps its lease until it expires
(20 minutes), then is resumed the same way.

`run_worker` is the worker process's entry point (`scripts/worker.py`): it configures
logging, builds the LLM provider ONCE for the process (closed on exit), checks the
configuration with `PipelineDeps.prepare()` before claiming anything and refuses to start if
it fails, and runs until the stop event is set.

Layering: the worker sits beside `app.api` at the top; it wires the pipeline and storage
together (the LLM provider comes from `app.pipeline.extract`, inside the LLM call boundary)
and holds no domain logic.
"""

from __future__ import annotations

import asyncio
import contextlib
import enum
import os
import socket
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy.orm import Session

from app.config import Settings
from app.logging_conf import bind_job_id, clear_log_context, configure_logging
from app.pipeline.extract import shared_client_factory
from app.pipeline.orchestrator import Outcome, OutcomeKind, PipelineOrchestrator
from app.pipeline.stages import PipelineDeps
from app.storage.db import make_engine, make_session_factory
from app.storage.models import Job, JobStatus
from app.storage.repositories import (
    InvalidJobTransition,
    JobAbandoned,
    JobRepository,
    bind_lease_owner,
)

log = structlog.get_logger(__name__)

SessionFactory = Callable[[], Session]


def worker_identity() -> str:
    """A lease owner unique to this process: host, pid and a random part (never reused by a
    restarted process, which fencing requires; see `bind_lease_owner`)."""
    return f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex}"


class WorkerNotReady(RuntimeError):
    """The configuration check failed: the worker refuses to claim any job."""


class RunResult(enum.StrEnum):
    COMPLETED = "completed"
    FAILED = "failed"
    LOST = "lost"
    CANCELLED = "cancelled"
    RELEASED = "released"
    RETRY = "retry"
    CRASHED = "crashed"


@dataclass(frozen=True)
class JobRun:
    """One job run by this worker, for logs and tests."""

    job_id: UUID
    result: RunResult
    resumed: bool  # taken over from an expired lease rather than claimed from the queue
    outcome: Outcome | None = None  # the orchestrator's, when it returned one


@dataclass(frozen=True)
class WorkerConfig:
    poll_seconds: float
    max_attempts: int
    resume_jobs: bool

    @classmethod
    def from_settings(cls, settings: Settings) -> WorkerConfig:
        return cls(
            poll_seconds=settings.worker_poll_seconds,
            max_attempts=settings.worker_max_attempts,
            resume_jobs=settings.resume_jobs,
        )


class _Stop(enum.StrEnum):
    """Why the worker cancelled a running job."""

    SHUTDOWN = "shutdown"
    CANCELLED = "cancelled"  # by the API
    LOST = "lost"  # another worker holds the job, or its row is gone


@dataclass
class _Reason:
    value: _Stop | None = field(default=None)

    def set_once(self, value: _Stop) -> None:
        if self.value is None:
            self.value = value


class Worker:
    """Runs jobs one at a time until stopped. See the module docstring."""

    def __init__(
        self,
        sessions: SessionFactory,
        orchestrator: PipelineOrchestrator,
        config: WorkerConfig,
        *,
        owner: str | None = None,
    ) -> None:
        self._sessions = sessions
        self._orchestrator = orchestrator
        self.config = config
        self.owner = owner or worker_identity()

    # ------------------------------------------------------------------------- the loop
    def check_ready(self) -> None:
        """Check the configuration once (`PipelineDeps.prepare()`; sends nothing). Raises
        `WorkerNotReady` so a misconfigured worker claims no job: claiming would only fail
        every queued job with SERVICE_NOT_CONFIGURED."""
        try:
            self._orchestrator.deps.prepare()
        except Exception as exc:
            log.error("worker_not_ready", error_type=type(exc).__name__, exc_info=exc)
            raise WorkerNotReady(f"{type(exc).__name__}: {exc}") from exc

    async def run(self, stop: asyncio.Event) -> None:
        """Check the configuration, then run jobs until `stop` is set. A job running when
        `stop` is set is cancelled and released, so another worker resumes it at once."""
        self.check_ready()
        log.info(
            "worker_started",
            owner=self.owner,
            resume_jobs=self.config.resume_jobs,
            max_attempts=self.config.max_attempts,
        )
        while not stop.is_set():
            run = await self.run_once(stop)
            # Wait when idle, and after a retry, so a lock gets time to clear before the job's
            # next (counted) attempt.
            if run is None or run.result is RunResult.RETRY:
                await _wait(stop, self.config.poll_seconds)
        log.info("worker_stopped", owner=self.owner)

    async def run_once(self, stop: asyncio.Event | None = None) -> JobRun | None:
        """Recover, take one job and run it to its end; None if there was nothing to do (or
        the queue could not be read, which is logged and retried on the next turn)."""
        taken = self._take()
        if taken is None:
            return None
        job_id, resumed = taken
        return await self._run_job(job_id, resumed, stop or asyncio.Event())

    # --------------------------------------------------------------------- taking a job
    def _take(self) -> tuple[UUID, bool] | None:
        with self._sessions() as session:
            bind_lease_owner(session, self.owner)
            jobs = JobRepository(session)
            try:
                self._recover(jobs)
                session.commit()
                job, resumed = None, False
                if self.config.resume_jobs:
                    job = jobs.reclaim_expired(self.owner, max_attempts=self.config.max_attempts)
                    resumed = job is not None
                if job is None:
                    job = jobs.claim_next(self.owner)
                session.commit()
            except Exception as exc:
                with contextlib.suppress(Exception):
                    session.rollback()
                log.warning("worker_claim_failed", error_type=type(exc).__name__, exc_info=exc)
                return None
            return (job.id, resumed) if job is not None else None

    def _recover(self, jobs: JobRepository) -> None:
        reaped = jobs.fail_unresumable(max_attempts=self.config.max_attempts)
        if not self.config.resume_jobs:
            reaped += jobs.fail_stale(include_worker_jobs=True)
        for job in reaped:
            log.warning(
                "job_reaped",
                job_id=str(job.id),
                stage=job.stage.value,
                attempts=job.attempts,
                worker_job=job.lease_owner is not None,
            )

    # -------------------------------------------------------------------- running a job
    async def _run_job(self, job_id: UUID, resumed: bool, stop: asyncio.Event) -> JobRun:
        session = self._sessions()
        bind_lease_owner(session, self.owner)
        bind_job_id(str(job_id))
        log.info("job_taken", owner=self.owner, resumed=resumed)
        reason = _Reason()
        task = asyncio.create_task(self._orchestrator.run(session, job_id))
        watcher = asyncio.create_task(self._watch(job_id, task, reason))
        stopper = asyncio.create_task(stop.wait())
        try:
            try:
                await asyncio.wait({task, stopper}, return_when=asyncio.FIRST_COMPLETED)
            except asyncio.CancelledError:
                # This worker itself is being cancelled: stop the job and give it back.
                reason.set_once(_Stop.SHUTDOWN)
                await _cancel(task)
                self._give_back(session, job_id, count_attempt=False)
                raise
            if not task.done():
                reason.set_once(_Stop.SHUTDOWN)
                task.cancel()
            run = await self._settle(session, job_id, resumed, task, reason)
            log.info("job_run_finished", result=run.result.value, resumed=resumed)
            return run
        finally:
            for helper in (watcher, stopper):
                await _cancel(helper)
            with contextlib.suppress(Exception):
                session.close()
            clear_log_context()

    async def _settle(
        self,
        session: Session,
        job_id: UUID,
        resumed: bool,
        task: asyncio.Task[Outcome],
        reason: _Reason,
    ) -> JobRun:
        try:
            outcome = await task
        except asyncio.CancelledError:
            if reason.value is None:
                raise  # not cancelled by this worker: propagate
            if reason.value is _Stop.SHUTDOWN:
                released = self._give_back(session, job_id, count_attempt=False)
                return JobRun(job_id, RunResult.RELEASED if released else RunResult.LOST, resumed)
            result = RunResult.CANCELLED if reason.value is _Stop.CANCELLED else RunResult.LOST
            return JobRun(job_id, result, resumed)
        except Exception as exc:
            # The orchestrator turns every stage error into an outcome; what reaches here is a
            # database error while recording an outcome, a missing job row, or a bug. Nothing
            # is written: the job keeps its lease and recovery resumes it once that expires.
            with contextlib.suppress(Exception):
                session.rollback()
            log.error("job_run_crashed", error_type=type(exc).__name__, exc_info=exc)
            return JobRun(job_id, RunResult.CRASHED, resumed)
        except BaseException as exc:
            # KeyboardInterrupt, SystemExit and the like end the process: roll back, log, and
            # let them through. The job is left to lease recovery, as for a crash.
            with contextlib.suppress(Exception):
                session.rollback()
            log.error("job_run_aborted", error_type=type(exc).__name__)
            raise
        if outcome.kind is OutcomeKind.INTERRUPTED:
            given_back = self._give_back(session, job_id, count_attempt=True)
            result = RunResult.RETRY if given_back else RunResult.LOST
            return JobRun(job_id, result, resumed, outcome)
        result = {
            OutcomeKind.COMPLETED: RunResult.COMPLETED,
            OutcomeKind.FAILED: RunResult.FAILED,
            OutcomeKind.LOST: RunResult.LOST,
        }[outcome.kind]
        return JobRun(job_id, result, resumed, outcome)

    def _give_back(self, session: Session, job_id: UUID, *, count_attempt: bool) -> bool:
        """Release the job if it is still running and this worker's; whether it was."""
        jobs = JobRepository(session)
        try:
            session.rollback()
            job = jobs.ensure_running(job_id)
            jobs.release(job, count_attempt=count_attempt)
            session.commit()
        except (JobAbandoned, InvalidJobTransition, LookupError) as exc:
            with contextlib.suppress(Exception):
                session.rollback()
            log.info("job_not_released", reason=type(exc).__name__)
            return False
        except Exception as exc:
            with contextlib.suppress(Exception):
                session.rollback()
            # The lease still expires on its own and recovery resumes the job then.
            log.warning("job_release_failed", error_type=type(exc).__name__, exc_info=exc)
            return False
        log.info("job_released", count_attempt=count_attempt)
        return True

    # ------------------------------------------------------------------------ watching
    async def _watch(self, job_id: UUID, task: asyncio.Task[Outcome], reason: _Reason) -> None:
        """Cancel `task` when the API cancelled the job or another worker took it over.

        A job that is complete or failed is left alone: either this worker's own run did
        that (and is finishing), or a reaper did, and then the run's next fenced write ends
        it as `lost` before any further work or request.
        """
        while not task.done():
            await asyncio.sleep(self.config.poll_seconds)
            try:
                verdict = self._check(job_id)
            except Exception as exc:
                log.warning("job_watch_failed", error_type=type(exc).__name__, exc_info=exc)
                continue
            if verdict is not None and not task.done():
                reason.set_once(verdict)
                log.info("job_run_stopping", reason=verdict.value)
                task.cancel()
                return

    def _check(self, job_id: UUID) -> _Stop | None:
        with self._sessions() as session:
            job = session.get(Job, job_id)
            if job is None:
                return _Stop.LOST
            if job.status is JobStatus.CANCELLED:
                return _Stop.CANCELLED
            if job.status is JobStatus.RUNNING and job.lease_owner != self.owner:
                return _Stop.LOST
            return None


async def _wait(stop: asyncio.Event, seconds: float) -> None:
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), timeout=seconds)


async def _cancel(task: asyncio.Task[Any]) -> None:
    """Cancel `task` and wait for it, swallowing its cancellation or error: the caller has
    already decided the outcome, and a helper's error must not mask the caller's own."""
    if not task.done():
        task.cancel()
    with contextlib.suppress(Exception, asyncio.CancelledError):
        await task


async def run_worker(settings: Settings, stop: asyncio.Event) -> None:
    """The worker process: logging, one LLM provider for the process, the configuration
    check, then jobs until `stop` is set. Raises `WorkerNotReady` (or the provider's
    `LLMConfigError`) without claiming anything when the configuration is unusable."""
    configure_logging(settings.log_level)
    clients = shared_client_factory(settings)
    try:
        engine = make_engine(settings.database_url)
        try:
            deps = PipelineDeps(settings=settings, make_client=clients.make_client)
            worker = Worker(
                make_session_factory(engine),
                PipelineOrchestrator(deps),
                WorkerConfig.from_settings(settings),
            )
            await worker.run(stop)
        finally:
            engine.dispose()
    finally:
        await clients.close()


class BackgroundWorker:
    """`run_worker` on its own thread and event loop, for running inside the API process.

    Its own loop keeps the API responsive: the rank and graph stages are synchronous and
    block whatever loop runs them, so they must not run on the server's. The worker's
    sessions, LLM client and embedder live on that thread only. `stop()` asks it to finish
    (the running job is released) and waits up to `timeout` seconds; the thread is a daemon,
    so a stage that is still blocking cannot hold the process open.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop: asyncio.Event | None = None
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._main, name="pipeline-worker", daemon=True)
        self.error: BaseException | None = None

    def start(self) -> None:
        self._thread.start()
        self._ready.wait(timeout=5)

    def is_alive(self) -> bool:
        return self._thread.is_alive()

    def stop(self, timeout: float = 30.0) -> None:
        loop, stop = self._loop, self._stop
        if loop is not None and stop is not None and not loop.is_closed():
            with contextlib.suppress(RuntimeError):  # the loop closed meanwhile
                loop.call_soon_threadsafe(stop.set)
        self._thread.join(timeout)
        if self._thread.is_alive():
            log.warning("worker_thread_still_running", timeout=timeout)

    def _main(self) -> None:
        try:
            asyncio.run(self._run())
        except BaseException as exc:  # recorded and logged; the API keeps serving
            self.error = exc
            log.error("worker_thread_stopped", error_type=type(exc).__name__, exc_info=exc)
        finally:
            self._ready.set()

    async def _run(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop = asyncio.Event()
        self._ready.set()
        await run_worker(self._settings, self._stop)
