"""Jobs: poll one, or cancel it (plan 14.1, step B6).

A failed job's error is reported by code with that code's title and a fixed sentence. The
stored message is shown only when the orchestrator wrote it (its `error_type` is a pipeline
code, and its message is that code's sentence plus counted facts); jobs failed by the CLI or
by recovery store other text, which is never shown.

Only jobs of the landscape pipeline are served (`app.api.job_kinds.is_landscape_job`). A course
or deep-extraction job (migration 0008) answers 404 like an unknown job, whatever its status,
a completed one included: the API never creates them, and its stage values are the landscape
pipeline's (learning step A4.6).

Layering: api.
"""

from __future__ import annotations

import hmac
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Response
from sqlalchemy.orm import Session

from app.api.deps import CANCEL_KEY, cancel_token_hash, get_session
from app.api.errors import PIPELINE_TITLES, RETRY_SECONDS, ApiError, ApiErrorCode, problems
from app.api.job_kinds import is_landscape_job
from app.api.schemas import JobErrorDTO, JobStatusDTO, StageValue
from app.pipeline.errors import MESSAGES, PipelineErrorCode, code_for_error_type
from app.pipeline.landscape import CHECKPOINT as MAP_CHECKPOINT
from app.pipeline.orchestrator import JobRequest
from app.storage.models import Job, JobStage, JobStatus, Topic
from app.storage.repositories import JobAbandoned, JobRepository

router = APIRouter(prefix="/api/jobs", tags=["jobs"])

SessionDep = Annotated[Session, Depends(get_session)]
ACTIVE = (JobStatus.QUEUED, JobStatus.RUNNING)
_LANDSCAPE_STAGES: dict[JobStage, StageValue] = {
    JobStage.SEARCH: "search",
    JobStage.RANK: "rank",
    JobStage.EXTRACT: "extract",
    JobStage.GRAPH: "graph",
    JobStage.MAP: "map",
    JobStage.DONE: "done",
}


def _error(job: Job) -> JobErrorDTO | None:
    code = code_for_error_type(job.error_type)
    if code is None:
        return None
    stored_by_orchestrator = job.error_type in {c.value for c in PipelineErrorCode}
    message = job.error_message or ""
    detail = (
        message if stored_by_orchestrator and message.startswith(MESSAGES[code]) else MESSAGES[code]
    )
    return JobErrorDTO(code=code.value, title=PIPELINE_TITLES[code], detail=detail)


def _counts(detail: dict[str, Any]) -> dict[str, int | float | bool]:
    """Only the numeric facts a stage reports; anything else stays internal."""
    return {k: v for k, v in detail.items() if isinstance(v, int | float | bool) and len(k) <= 64}


def _landscape_id(job: Job) -> int | None:
    if job.status is not JobStatus.COMPLETE:
        return None
    record = job.checkpoint.get(MAP_CHECKPOINT)
    value = record.get("landscape_id") if isinstance(record, dict) else None
    return value if isinstance(value, int) else None


def status_of(session: Session, job: Job) -> JobStatusDTO:
    topic = session.get(Topic, job.topic_id)
    assert topic is not None  # a foreign key
    request = JobRequest.from_checkpoint(job.checkpoint)
    return JobStatusDTO(
        job_id=job.id,
        slug=topic.slug,
        topic=request.topic if request is not None else topic.raw_query,
        status=job.status.value,
        stage=_LANDSCAPE_STAGES[job.stage],  # `_get` serves no other job
        progress=job.progress,
        stage_detail=_counts(job.stage_detail),
        error=_error(job),
        landscape_id=_landscape_id(job),
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


def _get(session: Session, job_id: UUID) -> Job:
    job = JobRepository(session).get(job_id)
    if job is None or job.stage not in _LANDSCAPE_STAGES or not is_landscape_job(job):
        raise ApiError(ApiErrorCode.JOB_NOT_FOUND, 404)
    return job


@router.get(
    "/{job_id}",
    response_model=JobStatusDTO,
    summary="Poll a job",
    responses=problems(404, 422),
)
def get_job(job_id: UUID, session: SessionDep, response: Response) -> JobStatusDTO:
    job = _get(session, job_id)
    if job.status in ACTIVE:
        response.headers["Retry-After"] = str(RETRY_SECONDS)
    return status_of(session, job)


def _may_cancel(job: Job, token: str | None) -> bool:
    """Only the request that created the job holds its cancel token: the job id alone is
    not secret (every request that joins the job is told it)."""
    record = job.checkpoint.get(CANCEL_KEY)
    expected = record.get("token_sha256") if isinstance(record, dict) else None
    if not token or not isinstance(expected, str):
        return False
    return hmac.compare_digest(cancel_token_hash(token), expected)


@router.delete(
    "/{job_id}",
    status_code=204,
    summary="Cancel a queued or running job (needs its cancel token)",
    responses=problems(403, 404, 409, 422),
)
def cancel_job(
    job_id: UUID,
    session: SessionDep,
    cancel_token: Annotated[
        str | None,
        Header(
            alias="X-Cancel-Token",
            max_length=200,
            description="The `cancel_token` the job's creating request was given.",
        ),
    ] = None,
) -> Response:
    """Cancelling twice is fine (204); a finished job cannot be cancelled (409). A running
    job's worker notices within one poll and stops; it writes nothing more."""
    jobs = JobRepository(session)
    job = _get(session, job_id)
    if not _may_cancel(job, cancel_token):
        raise ApiError(ApiErrorCode.CANCEL_FORBIDDEN, 403)
    for _ in range(3):  # queued -> running between the read and the write: try again
        if job.status not in ACTIVE:
            break
        try:
            jobs.cancel(job)
            session.commit()
            break
        except JobAbandoned:  # it changed state between the read and the write
            session.rollback()
            job = _get(session, job_id)
            session.refresh(job)
    if job.status is JobStatus.CANCELLED:
        return Response(status_code=204)
    if job.status in ACTIVE:
        raise ApiError(ApiErrorCode.JOB_NOT_CANCELLED, 409)
    raise ApiError(ApiErrorCode.JOB_NOT_ACTIVE, 409)
