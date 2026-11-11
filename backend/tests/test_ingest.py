from __future__ import annotations

import asyncio
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from app.ingestion.arxiv_client import ArxivHTTPError, parse_atom
from app.ingestion.models import SearchResult
from app.pipeline import ingest as ingest_module
from app.pipeline.ingest import ingest_topic
from app.storage.models import (
    Author,
    Job,
    JobStage,
    JobStatus,
    Paper,
    PaperAuthor,
    Topic,
    utcnow,
)
from app.storage.repositories import (
    ActiveJobExists,
    JobAbandoned,
    JobRepository,
    PaperRepository,
    TopicRepository,
)
from tests.test_arxiv_client import RAG_XML, FakeClock, make_client, ok

RAG_IDS = {p.id for p in parse_atom(RAG_XML).papers}


def count(session: Session, model: type) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


async def test_first_ingest_persists_topic_papers_authors_and_a_complete_job(
    db_session: Session,
):
    report = await ingest_topic(
        "RAG", db_session, client=make_client(ok(), FakeClock()), max_results=50
    )

    assert report.topic_slug == "rag"
    assert (report.inserted, report.updated, report.stale) == (50, 0, 0)
    assert {p.id for p in db_session.scalars(select(Paper))} == RAG_IDS
    assert count(db_session, Author) > 0
    assert count(db_session, PaperAuthor) >= count(db_session, Paper)

    topic = db_session.scalar(select(Topic))
    assert topic is not None
    assert (topic.slug, topic.raw_query, topic.build_count) == ("rag", "RAG", 1)
    assert (
        topic.last_built_at is not None and len(topic.expanded_queries) == 4
    )  # 5 requests, 4 distinct

    job = db_session.get(Job, report.job_id)
    assert job is not None
    assert (job.status, job.stage, job.progress) == (JobStatus.COMPLETE, JobStage.DONE, 1.0)
    assert job.started_at is not None and job.finished_at is not None
    assert job.stage_detail == {"papers_found": 50, "papers_stored": 50}
    search = job.checkpoint["search"]
    assert set(search["paper_ids"]) == RAG_IDS and search["unique_count"] == 50
    assert search["topic_id"] == topic.id and search["queries_used"] == topic.expanded_queries


async def test_second_ingest_adds_zero_rows(db_session: Session):
    """The plan's acceptance test: a second run for the same topic adds no rows."""
    await ingest_topic("rag", db_session, client=make_client(ok(), FakeClock()), max_results=50)
    before = {m: count(db_session, m) for m in (Paper, Author, PaperAuthor, Topic)}

    report = await ingest_topic(
        " RAG ",  # different spelling, same slug
        db_session,
        client=make_client(ok(), FakeClock()),
        max_results=50,
    )

    assert (report.inserted, report.updated) == (0, 50)
    after = {m: count(db_session, m) for m in (Paper, Author, PaperAuthor, Topic)}
    assert after == before
    topic = db_session.scalar(select(Topic))
    assert topic is not None and topic.build_count == 2
    # Each run keeps its own audit row; only the content tables are unchanged.
    assert count(db_session, Job) == 2
    assert {j.status for j in db_session.scalars(select(Job))} == {JobStatus.COMPLETE}


async def test_alias_spellings_ingest_into_one_topic(db_session: Session):
    """Regression: 'RAG' and its long form used to create two topic rows."""
    for spelling in ("RAG", "retrieval augmented generation", "Retrieval-Augmented Generation"):
        await ingest_topic(
            spelling, db_session, client=make_client(ok(), FakeClock()), max_results=50
        )
    topics = list(db_session.scalars(select(Topic)))
    assert [(t.slug, t.raw_query, t.build_count) for t in topics] == [("rag", "RAG", 3)]
    assert count(db_session, Paper) == 50 and count(db_session, Job) == 3


async def test_failed_search_marks_job_failed_and_stores_no_papers(db_engine: Engine):
    client = make_client(httpx.MockTransport(lambda r: httpx.Response(500)), FakeClock())
    with Session(db_engine) as session, pytest.raises(ArxivHTTPError):
        await ingest_topic("rag", session, client=client)

    with Session(db_engine) as check:
        job = check.scalar(select(Job))
        assert job is not None
        assert job.status is JobStatus.FAILED and job.finished_at is not None
        assert job.error_type == "ArxivHTTPError" and "HTTP 500" in (job.error_message or "")
        assert count(check, Paper) == 0
        topic = check.scalar(select(Topic))
        assert topic is not None and topic.build_count == 0  # never completed a build
        # The failed job no longer blocks a retry.
        assert JobRepository(check).find_active_for_topic(topic.id) is None


async def test_storage_failure_rolls_back_papers_but_keeps_a_failed_job(
    db_engine: Engine, monkeypatch: pytest.MonkeyPatch
):
    real_upsert = PaperRepository.upsert_many

    def explode_after_writing(self: PaperRepository, papers):  # type: ignore[no-untyped-def]
        real_upsert(self, papers)  # rows are flushed, then the step blows up
        raise RuntimeError("disk full")

    monkeypatch.setattr(PaperRepository, "upsert_many", explode_after_writing)
    with Session(db_engine) as session, pytest.raises(RuntimeError, match="disk full"):
        await ingest_topic("rag", session, client=make_client(ok(), FakeClock()), max_results=50)

    with Session(db_engine) as check:
        assert count(check, Paper) == 0 and count(check, Author) == 0  # rolled back
        job = check.scalar(select(Job))
        assert job is not None and job.status is JobStatus.FAILED
        assert (job.error_type, job.error_message) == ("RuntimeError", "disk full")


async def test_active_job_blocks_ingest_before_any_request(db_session: Session):
    topic, _ = TopicRepository(db_session).get_or_create("rag", "RAG")
    jobs = JobRepository(db_session)
    jobs.start(jobs.create(topic.id))
    db_session.commit()

    client = make_client(httpx.MockTransport(lambda r: pytest.fail("network used")), FakeClock())
    with pytest.raises(ActiveJobExists):
        await ingest_topic("rag", db_session, client=client)
    assert count(db_session, Job) == 1 and count(db_session, Paper) == 0


async def test_cancellation_marks_job_cancelled(db_engine: Engine):
    def cancelled(request: httpx.Request) -> httpx.Response:
        raise asyncio.CancelledError

    client = make_client(httpx.MockTransport(cancelled), FakeClock())
    with Session(db_engine) as session, pytest.raises(asyncio.CancelledError):
        await ingest_topic("rag", session, client=client)

    with Session(db_engine) as check:
        job = check.scalar(select(Job))
        assert job is not None and job.status is JobStatus.CANCELLED
        assert count(check, Paper) == 0


async def test_empty_result_still_completes_with_warning(db_session: Session):
    empty = await _empty_body()
    report = await ingest_topic(
        "zzz qqq", db_session, client=make_client(ok(empty), FakeClock()), max_results=10
    )
    assert (report.unique_count, report.inserted) == (0, 0)
    assert any("no papers found" in w for w in report.warnings)
    job = db_session.get(Job, report.job_id)
    assert job is not None and job.status is JobStatus.COMPLETE
    assert job.checkpoint["search"]["paper_ids"] == []


async def _empty_body() -> str:
    from tests.test_arxiv_client import EMPTY_XML

    return EMPTY_XML


# ============================================================ stale-job recovery
def _running_job(session: Session, lease_minutes_from_now: float) -> Job:
    """A job as a killed process would have left it: committed `running`, never finished.

    A negative `lease_minutes_from_now` means the worker stopped renewing that long ago.
    """
    topic, _ = TopicRepository(session).get_or_create("rag", "RAG")
    jobs = JobRepository(session)
    job = jobs.create(topic.id)
    jobs.start(job)
    job.lease_expires_at = utcnow() + timedelta(minutes=lease_minutes_from_now)
    session.commit()
    return job


async def test_ingest_recovers_a_topic_blocked_by_a_killed_run(db_session: Session):
    abandoned = _running_job(db_session, lease_minutes_from_now=-25)

    report = await ingest_topic(
        "rag", db_session, client=make_client(ok(), FakeClock()), max_results=50
    )

    db_session.refresh(abandoned)
    assert abandoned.status is JobStatus.FAILED and abandoned.error_type == "Abandoned"
    fresh = db_session.get(Job, report.job_id)
    assert fresh is not None and fresh.id != abandoned.id
    assert fresh.status is JobStatus.COMPLETE
    assert report.inserted == 50 and count(db_session, Paper) == 50
    assert count(db_session, Job) == 2
    assert JobRepository(db_session).find_active_for_topic(fresh.topic_id) is None


async def test_ingest_refuses_while_a_run_still_holds_its_lease(db_session: Session):
    live = _running_job(db_session, lease_minutes_from_now=15)
    client = make_client(httpx.MockTransport(lambda r: pytest.fail("network used")), FakeClock())

    with pytest.raises(ActiveJobExists) as excinfo:
        await ingest_topic("rag", db_session, client=client)

    assert excinfo.value.job.id == live.id
    db_session.refresh(live)
    assert live.status is JobStatus.RUNNING and live.error_type is None
    assert count(db_session, Job) == 1


async def test_recovery_only_touches_the_requested_topic(db_session: Session):
    other_topic, _ = TopicRepository(db_session).get_or_create("dpo", "DPO")
    jobs = JobRepository(db_session)
    other = jobs.create(other_topic.id)
    jobs.start(other)
    other.lease_expires_at = utcnow() - timedelta(minutes=70)
    db_session.commit()

    await ingest_topic("rag", db_session, client=make_client(ok(), FakeClock()), max_results=50)

    db_session.refresh(other)
    assert other.status is JobStatus.RUNNING  # a different topic's job is left alone


async def test_repeated_runs_work_after_recovery(db_session: Session):
    _running_job(db_session, lease_minutes_from_now=-10)
    for _ in range(2):
        report = await ingest_topic(
            "rag", db_session, client=make_client(ok(), FakeClock()), max_results=50
        )
    assert report.inserted == 0 and report.updated == 50  # second run is a clean re-ingest
    statuses = sorted(j.status.value for j in db_session.scalars(select(Job)))
    assert statuses == ["complete", "complete", "failed"]


# ============================================ job reaped while its search is in flight
def _reap_from_elsewhere(engine: Engine) -> None:
    """What another process's recovery sweep does once this job's lease has run out."""
    with Session(engine) as other:
        job = other.scalar(select(Job))
        assert job is not None
        job.lease_expires_at = utcnow() - timedelta(minutes=1)
        JobRepository(other).fail_stale()
        other.commit()


def _reaping(engine: Engine, respond: httpx.Response | BaseException) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        _reap_from_elsewhere(engine)
        if isinstance(respond, BaseException):
            raise respond
        return respond

    return httpx.MockTransport(handler)


def _assert_only_the_reap_was_recorded(engine: Engine) -> None:
    with Session(engine) as check:
        job = check.scalar(select(Job))
        assert job is not None and job.status is JobStatus.FAILED
        assert job.error_type == "Abandoned"  # not overwritten by the worker's own outcome
        assert count(check, Paper) == 0 and count(check, Author) == 0
        topic = check.scalar(select(Topic))
        assert topic is not None and topic.build_count == 0
        assert JobRepository(check).find_active_for_topic(topic.id) is None


async def test_job_reaped_during_a_successful_search_discards_the_results(db_engine: Engine):
    client = make_client(_reaping(db_engine, httpx.Response(200, text=RAG_XML)), FakeClock())

    with Session(db_engine) as session, pytest.raises(JobAbandoned) as excinfo:
        await ingest_topic("rag", session, client=client, max_results=50)

    assert excinfo.value.job.error_type == "Abandoned"
    _assert_only_the_reap_was_recorded(db_engine)


async def test_job_reaped_during_a_failing_search_keeps_the_original_error(db_engine: Engine):
    client = make_client(_reaping(db_engine, httpx.Response(500)), FakeClock())

    # Recording a second failure on the reaped job would raise InvalidJobTransition here.
    with Session(db_engine) as session, pytest.raises(ArxivHTTPError):
        await ingest_topic("rag", session, client=client)

    _assert_only_the_reap_was_recorded(db_engine)


async def test_job_reaped_before_cancellation_still_propagates_the_cancellation(
    db_engine: Engine,
):
    client = make_client(_reaping(db_engine, asyncio.CancelledError()), FakeClock())

    with Session(db_engine) as session, pytest.raises(asyncio.CancelledError):
        await ingest_topic("rag", session, client=client)

    _assert_only_the_reap_was_recorded(db_engine)


async def test_job_reaped_after_the_running_check_still_discards_the_results(
    db_engine: Engine, monkeypatch: pytest.MonkeyPatch
):
    """The reap lands between `ensure_running` and the write, not during the search."""
    real_store = ingest_module.store_search_result

    def reap_then_store(session: Session, result: SearchResult) -> object:
        _reap_from_elsewhere(db_engine)
        return real_store(session, result)

    monkeypatch.setattr(ingest_module, "store_search_result", reap_then_store)

    with Session(db_engine) as session, pytest.raises(JobAbandoned) as excinfo:
        await ingest_topic("rag", session, client=make_client(ok(), FakeClock()), max_results=50)

    assert excinfo.value.job.error_type == "Abandoned"
    _assert_only_the_reap_was_recorded(db_engine)


async def test_topic_can_be_ingested_again_after_its_job_was_reaped_mid_run(db_engine: Engine):
    with Session(db_engine) as session, pytest.raises(JobAbandoned):
        await ingest_topic(
            "rag",
            session,
            client=make_client(_reaping(db_engine, httpx.Response(200, text=RAG_XML)), FakeClock()),
            max_results=50,
        )

    with Session(db_engine) as session:
        report = await ingest_topic(
            "rag", session, client=make_client(ok(), FakeClock()), max_results=50
        )
        assert report.inserted == 50 and count(session, Job) == 2
