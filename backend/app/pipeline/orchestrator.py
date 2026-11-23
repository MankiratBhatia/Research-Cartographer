"""The pipeline state machine: one job, five stages, a checkpoint after each (plan 14.3).

`PipelineOrchestrator.run(session, job_id)` drives a job that a worker has claimed
(`claim_next` or `reclaim_expired`, on a session bound to the worker with
`bind_lease_owner`) through search -> rank -> extract -> graph -> map. The order is fixed;
there is no planning. A stage whose checkpoint key is already on the job is skipped, so a job
taken over from a dead worker resumes at its recorded stage, and the extract stage reuses
every insight already saved (no request for those papers). The orchestrator commits after
every stage; the map stage persists the landscape and completes the job in one transaction.

Outcomes:

- `completed`: the landscape was stored and the job is `complete` (`landscape_id` set);
- `failed`: a stage raised; the job is `failed` with a `PipelineErrorCode` in `error_type`
  and that code's fixed sentence in `error_message` (`app.pipeline.errors`). Checkpoints of
  the stages that finished stay committed;
- `lost`: the job is no longer this worker's to write: another worker took it over
  (`LeaseLost`), it was cancelled or reaped (`JobAbandoned`), or its lease lapsed
  (`LeaseExpired`; recovery resumes it). Nothing more is written to it;
- `interrupted`: a stage hit a transient database error (`is_transient_database_error`).
  The work is rolled back, the job is left running and still this worker's, and nothing is
  recorded: the worker gives it back (`release(count_attempt=True)`) so it is retried from
  its checkpoint, at most `WORKER_MAX_ATTEMPTS` times in all.

`asyncio.CancelledError` is never swallowed: the session is rolled back and the
cancellation re-raised with the job untouched. The worker (S5) knows why it was cancelled:
on a user cancel the API has already cancelled the row; on shutdown it releases the lease.

Failing a job never masks the original exception: the session is rolled back first, the job
is failed only while it is still running and still this worker's (a fenced write), and a
`JobAbandoned` / `LeaseLost` from that write turns the outcome into `lost`. Every failure is
logged with the job id, stage, code, exception class and traceback; the stored message
carries no exception text.

The job's request. The API (S6) stores what the user asked for in the queued job's
checkpoint under `request` (`JobRequest`); the orchestrator takes the topic text from it,
else from the topic row's `raw_query`. `force_refresh` is the API's concern (whether to
start a job at all); every job builds a new landscape version.

Layering: pipeline; calls the stage adapters of `app.pipeline.stages` and `JobRepository`.
"""

from __future__ import annotations

import asyncio
import enum
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy.orm import Session

from app.pipeline.errors import (
    Failure,
    PipelineErrorCode,
    classify,
    is_transient_database_error,
)
from app.pipeline.landscape import CHECKPOINT as MAP_CHECKPOINT
from app.pipeline.stages import (
    PipelineDeps,
    PreparedDeps,
    Stage,
    StageContext,
    default_stages,
)
from app.storage.models import Job, JobStage, JobStatus, Topic
from app.storage.repositories import LEASE_OWNER_KEY, JobAbandoned, JobRepository

log = structlog.get_logger(__name__)

REQUEST_KEY = "request"


@dataclass(frozen=True)
class JobRequest:
    """What the user asked for, stored in a queued job's checkpoint under `request`."""

    topic: str
    force_refresh: bool = False

    def to_checkpoint(self) -> dict[str, dict[str, Any]]:
        """The checkpoint fragment to store on the job: `{"request": {...}}`."""
        return {REQUEST_KEY: {"topic": self.topic, "force_refresh": self.force_refresh}}

    @classmethod
    def from_checkpoint(cls, checkpoint: Mapping[str, Any]) -> JobRequest | None:
        """The job's request, or None if it has none (a job not created by the API)."""
        record = checkpoint.get(REQUEST_KEY)
        if not isinstance(record, Mapping) or not isinstance(record.get("topic"), str):
            return None
        return cls(topic=record["topic"], force_refresh=record.get("force_refresh") is True)


class OutcomeKind(enum.StrEnum):
    COMPLETED = "completed"
    FAILED = "failed"
    LOST = "lost"
    INTERRUPTED = "interrupted"


@dataclass(frozen=True)
class Outcome:
    kind: OutcomeKind
    job_id: UUID
    landscape_id: int | None = None  # completed only
    failure: Failure | None = None  # failed only
    stage: JobStage | None = None  # the stage running when it failed or was lost

    @property
    def code(self) -> PipelineErrorCode | None:
        return self.failure.code if self.failure is not None else None


class PipelineOrchestrator:
    """Runs claimed jobs through the fixed stages. Holds no per-job state."""

    def __init__(self, deps: PipelineDeps, stages: Sequence[Stage] | None = None) -> None:
        self.deps = deps
        self.stages: tuple[Stage, ...] = tuple(stages) if stages is not None else default_stages()

    async def run(self, session: Session, job_id: UUID) -> Outcome:
        """Run the job to completion, failure or loss (see the module docstring).

        `session` must be bound to the worker that holds the job (`bind_lease_owner`), so
        every job write is fenced on that worker; an unbound session is refused. Raises
        `asyncio.CancelledError` (re-raised untouched) and `LookupError` for a job that does
        not exist; every other exception raised by a stage becomes an outcome. An error while
        recording the outcome itself (a database error in the failure or completion write)
        still escapes: the worker's catch-all leaves that job to lease recovery.
        """
        if not isinstance(session.info.get(LEASE_OWNER_KEY), str):
            raise ValueError("bind the session to its worker (bind_lease_owner) first")
        jobs = JobRepository(session)
        stage: JobStage | None = None
        try:
            job = jobs.ensure_running(job_id)
            topic_text = self._topic_text(session, job)
            session.commit()  # end the read; nothing was written
            prepared = self.deps.prepare()
            for current in self.stages:
                stage = current.name
                job = jobs.ensure_running(job_id)
                if current.checkpoint_key in job.checkpoint:
                    log.info("stage_skipped", job_id=str(job_id), stage=stage.value)
                    continue
                await self._run_stage(current, session, job_id, topic_text, prepared)
        except asyncio.CancelledError:
            session.rollback()
            log.info("pipeline_cancelled", job_id=str(job_id), stage=_value(stage))
            raise
        except JobAbandoned as exc:
            session.rollback()
            return self._lost(job_id, stage, exc)
        except Exception as exc:
            session.rollback()
            if not self._already_complete(session, job_id) and is_transient_database_error(exc):
                log.warning(
                    "pipeline_interrupted",
                    job_id=str(job_id),
                    stage=_value(stage),
                    error_type=type(exc).__name__,
                    exc_info=exc,
                )
                return Outcome(OutcomeKind.INTERRUPTED, job_id, stage=stage)
            if self._already_complete(session, job_id):
                # The map stage commits the landscape and the job's completion, then writes
                # data/out/<slug>.json. An error after that commit (e.g. the file write)
                # does not undo a stored landscape: the run completed.
                log.warning(
                    "pipeline_error_after_completion",
                    job_id=str(job_id),
                    stage=_value(stage),
                    error_type=type(exc).__name__,
                    exc_info=exc,
                )
                return self._completed(session, job_id)
            return self._fail(session, job_id, stage, exc)
        return self._completed(session, job_id)

    @staticmethod
    def _already_complete(session: Session, job_id: UUID) -> bool:
        job = session.get(Job, job_id)
        if job is None:
            return False
        session.refresh(job)
        complete = job.status is JobStatus.COMPLETE
        session.commit()  # end the read
        return complete

    # ----------------------------------------------------------------------- internals
    async def _run_stage(
        self,
        current: Stage,
        session: Session,
        job_id: UUID,
        topic_text: str,
        prepared: PreparedDeps,
    ) -> None:
        stage = current.name.value
        log.info("stage_started", job_id=str(job_id), stage=stage)
        started = time.monotonic()
        result = await current.run(StageContext(session, job_id, topic_text, prepared))
        session.commit()  # the stage's checkpoint, before the next stage starts
        log.info(
            "stage_finished",
            job_id=str(job_id),
            stage=stage,
            seconds=round(time.monotonic() - started, 3),
            **result.facts,
        )

    @staticmethod
    def _topic_text(session: Session, job: Job) -> str:
        request = JobRequest.from_checkpoint(job.checkpoint)
        if request is not None:
            return request.topic
        topic = session.get(Topic, job.topic_id)
        if topic is None:
            raise LookupError(f"job {job.id} names a topic that does not exist")
        return topic.raw_query

    def _completed(self, session: Session, job_id: UUID) -> Outcome:
        job = session.get(Job, job_id)
        assert job is not None
        session.refresh(job)
        record = job.checkpoint.get(MAP_CHECKPOINT)
        landscape_id = record.get("landscape_id") if isinstance(record, Mapping) else None
        session.commit()  # end the read
        if job.status is not JobStatus.COMPLETE or not isinstance(landscape_id, int):
            # Every stage ran but the job did not complete: a stage set is incomplete or a
            # stage broke its contract. Fail it rather than leave a running job behind.
            error = RuntimeError(f"job {job_id} ran every stage but is {job.status.value}")
            return self._fail(session, job_id, JobStage.MAP, error)
        log.info("pipeline_completed", job_id=str(job_id), landscape_id=landscape_id)
        return Outcome(OutcomeKind.COMPLETED, job_id, landscape_id=landscape_id)

    def _lost(self, job_id: UUID, stage: JobStage | None, exc: JobAbandoned) -> Outcome:
        log.warning(
            "pipeline_lost",
            job_id=str(job_id),
            stage=_value(stage),
            error_type=type(exc).__name__,
            error=str(exc),
        )
        return Outcome(OutcomeKind.LOST, job_id, stage=stage)

    def _fail(
        self, session: Session, job_id: UUID, stage: JobStage | None, exc: Exception
    ) -> Outcome:
        """Record `exc` as the job's failure if the job is still this worker's. The caller
        has rolled back, so the checkpoint read here is the committed one."""
        jobs = JobRepository(session)
        try:
            job = jobs.ensure_running(job_id)
            failure = classify(exc, stage, checkpoint=job.checkpoint)
            log.warning(
                "pipeline_failed",
                job_id=str(job_id),
                stage=_value(stage),
                code=failure.code.value,
                error_type=type(exc).__name__,
                exc_info=exc,
            )
            jobs.fail(job, failure.code.value, failure.message)
            session.commit()
        except JobAbandoned as lost:
            session.rollback()
            # The original error still matters to whoever reads the logs.
            log.warning(
                "pipeline_failed_after_loss",
                job_id=str(job_id),
                stage=_value(stage),
                error_type=type(exc).__name__,
                exc_info=exc,
            )
            return self._lost(job_id, stage, lost)
        return Outcome(OutcomeKind.FAILED, job_id, failure=failure, stage=stage)


def _value(stage: JobStage | None) -> str | None:
    return stage.value if stage is not None else None
