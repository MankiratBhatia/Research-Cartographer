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
    job_id, topic_id = job.id, topic.id

    owns_client = client is None
    arxiv = client or ArxivClient.from_settings()
    try:
        result = await arxiv.search_papers(topic_text, max_results)
        # The search can outlast the lease; if the job was reaped meanwhile, a newer job may
        # own this topic, so write nothing.
        job = jobs.ensure_running(job_id)
        _, upsert = store_search_result(session, result)
        jobs.update_progress(
            job,
            detail={"papers_found": result.unique_count, "papers_stored": upsert.total},
            checkpoint={"search": _checkpoint(topic_id, result)},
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
        inserted=upsert.inserted,
        updated=upsert.updated,
    )
    return IngestReport(
        topic_slug=expanded.slug,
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
