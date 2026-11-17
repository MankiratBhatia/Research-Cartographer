"""Stage 1 of the pipeline: search arXiv and persist the result.

This is where ingestion (network, no database) meets storage (database, no network);
the layering rules let only `pipeline` import both. The job row records the run, so a
failed ingest leaves an auditable `failed` job instead of silence.

Transaction shape: the job is committed as `running` *before* the slow network call (so
other callers see it and the unique index blocks a duplicate); everything the run
produces is then committed in a single transaction at the end.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from uuid import UUID

import structlog
from sqlalchemy.orm import Session

from app.core.topic import expand_topic
from app.ingestion.arxiv_client import ArxivClient
from app.ingestion.models import SearchResult
from app.storage.models import JobStatus, Topic
from app.storage.repositories import (
    JobRepository,
    PaperRepository,
    TopicRepository,
    UpsertResult,
)

log = structlog.get_logger(__name__)


class TopicMismatch(ValueError):
    """An in-job stage was given topic text whose slug is not the job's topic."""


def check_job_topic(session: Session, topic_id: int, topic_text: str) -> None:
    """Raise `TopicMismatch` unless `topic_text` resolves to the job's own topic.

    The in-job stages take the topic text (the search needs it), but write to the topic the
    text resolves to: text for another topic would store papers under that topic while the
    checkpoint is recorded on this job.
    """
    topic = session.get(Topic, topic_id)
    slug = expand_topic(topic_text).slug
    if topic is None or topic.slug != slug:
        found = topic.slug if topic is not None else None
        raise TopicMismatch(
            f"topic text {topic_text!r} is {slug!r}, but the job's topic is {found!r}"
        )


@dataclass(frozen=True)
class IngestReport:
    topic_slug: str
    job_id: UUID
    raw_count: int
    unique_count: int
    inserted: int
    updated: int
    stale: int
    requests_made: int
    cache_hits: int
    learned_expansions: list[tuple[str, int]]
    warnings: list[str]


def store_search_result(session: Session, result: SearchResult) -> tuple[Topic, UpsertResult]:
    """Write a `SearchResult` (topic row + papers). Does not commit."""
    topics = TopicRepository(session)
    topic, _ = topics.get_or_create(result.slug, result.topic, result.queries)
    upsert = PaperRepository(session).upsert_many(result.papers)
    topics.record_build(topic, result.queries)
    return topic, upsert


def _checkpoint(topic_id: int, result: SearchResult) -> dict[str, object]:
    """Stage output kept on the job so a later stage can resume without re-searching."""
    return {
        "topic_id": topic_id,
        "queries_used": result.queries,
        "raw_count": result.raw_count,
        "unique_count": result.unique_count,
        "paper_ids": [p.id for p in result.papers],
        "warnings": result.warnings,
    }


def _still_running(jobs: JobRepository, job_id: UUID) -> bool:
    """Whether the job row is still `running` (it is not if it was reaped underneath us)."""
    job = jobs.get(job_id)
    return job is not None and job.status is JobStatus.RUNNING


async def search_in_job(
    session: Session,
    job_id: UUID,
    topic_text: str,
    *,
    client: ArxivClient | None = None,
    max_results: int | None = None,
) -> IngestReport:
    """Run the search stage inside an existing `running` job (the worker's, or the CLI's).

    Searches arXiv, then checks the job is still running (and, in a session bound to a
    worker, still this worker's), stores topic and papers, and records the `search`
    checkpoint on the job. Creates no job, does not complete it and does not commit: the
    caller commits, together with whatever it records next. Exceptions propagate; handling
    them (rollback, fail or cancel) is the caller's job. Closes a client it created.
    """
    slug = expand_topic(topic_text).slug
    jobs = JobRepository(session)
    check_job_topic(session, jobs.ensure_running(job_id).topic_id, topic_text)
    owns_client = client is None
    arxiv = client or ArxivClient.from_settings()
    try:
        result = await arxiv.search_papers(topic_text, max_results)
    finally:
        if owns_client:
            await arxiv.aclose()
    # The search can outlast the lease; if the job was reaped meanwhile, a newer job may own
    # this topic, so write nothing.
    job = jobs.ensure_running(job_id)
    _, upsert = store_search_result(session, result)
    jobs.update_progress(
        job,
        detail={"papers_found": result.unique_count, "papers_stored": upsert.total},
        checkpoint={"search": _checkpoint(job.topic_id, result)},
    )
    return IngestReport(
        topic_slug=slug,
        job_id=job_id,
        raw_count=result.raw_count,
        unique_count=result.unique_count,
        inserted=upsert.inserted,
        updated=upsert.updated,
        stale=upsert.stale,
        requests_made=result.requests_made,
        cache_hits=result.cache_hits,
        learned_expansions=result.learned_expansions,
        warnings=result.warnings,
    )


async def ingest_topic(
    topic_text: str,
    session: Session,
    *,
    client: ArxivClient | None = None,
    max_results: int | None = None,
) -> IngestReport:
    """Search arXiv for `topic_text` and persist topic, papers, authors and a job record.

    Idempotent: re-running adds no rows (existing papers are touched, not duplicated).
    Raises `ActiveJobExists` if the topic already has a queued or running job, and
    `JobAbandoned` (writing nothing) if this job's lease expired and it was reaped while
    the search was in flight.
    """
    expanded = expand_topic(topic_text)
    topics, jobs = TopicRepository(session), JobRepository(session)

    topic, _ = topics.get_or_create(expanded.slug, expanded.display)
    # A previous run killed mid-flight would otherwise block this topic forever.
    if abandoned := jobs.fail_stale(topic_id=topic.id):
        session.commit()  # keep the recovery even if create() below finds a live job
        log.warning(
            "stale_jobs_reaped", topic=expanded.slug, job_ids=[str(j.id) for j in abandoned]
        )
    job = jobs.create(topic.id)
    jobs.start(job)
    session.commit()  # visible to other callers before the long network call
    job_id = job.id

    owns_client = client is None
    arxiv = client or ArxivClient.from_settings()
    try:
        # The search, the stored results and the completion commit as one transaction.
        report = await search_in_job(
            session, job_id, topic_text, client=arxiv, max_results=max_results
        )
        jobs.complete(job)
        session.commit()
    except asyncio.CancelledError:
        session.rollback()
        if _still_running(jobs, job_id):
            jobs.cancel(jobs.get(job_id) or job)
            session.commit()
        raise
    except Exception as exc:
        session.rollback()  # discard a half-written batch; the job row below is separate
        # A reaped job is already `failed`; recording another failure would raise and hide `exc`.
        if _still_running(jobs, job_id):
            jobs.fail(jobs.get(job_id) or job, type(exc).__name__, str(exc))
            session.commit()
        log.warning("ingest_failed", topic=expanded.slug, job_id=str(job_id), error=str(exc))
        raise
    finally:
        if owns_client:
            await arxiv.aclose()

    log.info(
        "ingest_done",
        topic=expanded.slug,
        job_id=str(job_id),
        inserted=report.inserted,
        updated=report.updated,
    )
    return report
