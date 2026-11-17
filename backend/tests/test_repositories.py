from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
import pytest
from sqlalchemy import create_engine, func, select, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.ingestion.text_clean import title_key
from app.storage.models import (
    Author,
    EvidenceSource,
    EvidenceSpan,
    Insight,
    InsightStatus,
    Job,
    JobStage,
    JobStatus,
    LLMCall,
    LLMCallStatus,
    Paper,
    PaperAuthor,
    PaperEmbedding,
    PaperType,
    Topic,
    utcnow,
)
from app.storage.repositories import (
    ABANDONED,
    JOB_LEASE,
    ActiveJobExists,
    EmbeddingRecord,
    EmbeddingRepository,
    InsightContent,
    InsightKey,
    InsightRepository,
    InvalidJobTransition,
    InvalidLLMCallTransition,
    JobAbandoned,
    JobRepository,
    LeaseExpired,
    LLMCallRepository,
    PaperRepository,
    ReportedUsage,
    SpanRecord,
    TopicRepository,
    insight_source_hash,
    normalise_key,
)
from tests.factories import make_dto, make_dtos


def count(session: Session, model: type) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


# ================================================================= normalise_key
@pytest.mark.parametrize(
    "title",
    [
        "Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks",
        "  LoRA:  Low-Rank   Adaptation (of LLMs)! ",
        "Ünïcode ＦＵＬＬ width, and 日本語",
        "A Survey",
        "",
    ],
)
def test_normalise_key_matches_the_ingestion_title_key(title: str):
    # Storage may not import ingestion, so it carries a copy; this pins the two together.
    assert normalise_key(title) == title_key(title)


# ================================================================ PaperRepository
def test_upsert_inserts_new_papers(db_session: Session):
    repo = PaperRepository(db_session)
    result = repo.upsert_many(make_dtos(3))
    db_session.commit()
    assert (result.inserted, result.updated, result.stale) == (3, 0, 0)
    row = db_session.get(Paper, "2401.00002")
    assert row is not None
    assert row.title == "Paper number 2" and row.title_norm == "paper number 2"
    assert row.abstract == "Abstract of paper 2."
    assert row.categories == ["cs.CL", "cs.LG"] and row.latest_version == 1
    assert row.citation_count is None


def test_upsert_is_idempotent_100_papers_twice(db_session: Session):
    repo = PaperRepository(db_session)
    papers = make_dtos(100)
    repo.upsert_many(papers)
    db_session.commit()
    created = {p.id: p.created_at for p in db_session.scalars(select(Paper))}
    updated = {p.id: p.updated_at for p in db_session.scalars(select(Paper))}
    time.sleep(0.002)

    result = repo.upsert_many(papers)
    db_session.commit()

    assert (result.inserted, result.updated) == (0, 100)
    assert count(db_session, Paper) == 100
    assert count(db_session, Author) == 100
    assert count(db_session, PaperAuthor) == 100
    db_session.expire_all()
    for paper in db_session.scalars(select(Paper)):
        assert paper.created_at == created[paper.id]  # never changes
        assert paper.updated_at > updated[paper.id]  # moves on every replay


def test_two_papers_sharing_an_author_share_one_author_row(db_session: Session):
    repo = PaperRepository(db_session)
    repo.upsert_many(
        [
            make_dto(1, authors=["Patrick Lewis", "Ethan Perez"]),
            make_dto(2, authors=["patrick  LEWIS", "Douwe Kiela"]),
        ]
    )
    db_session.commit()
    assert count(db_session, Author) == 3
    assert count(db_session, PaperAuthor) == 4
    lewis = db_session.scalar(select(Author).where(Author.name_norm == "patrick lewis"))
    assert lewis is not None and lewis.name == "Patrick Lewis"  # first-seen spelling kept
    linked = db_session.scalars(select(PaperAuthor).where(PaperAuthor.author_id == lewis.id))
    assert {link.paper_id for link in linked} == {"2401.00001", "2401.00002"}


def test_author_order_is_preserved_as_position(db_session: Session):
    PaperRepository(db_session).upsert_many([make_dto(1, authors=["Zed", "Amy", "Bob"])])
    db_session.commit()
    paper = db_session.get(Paper, "2401.00001")
    assert paper is not None
    assert [a.author.name for a in paper.authors] == ["Zed", "Amy", "Bob"]


def test_duplicate_and_blank_authors_on_one_paper_are_dropped(db_session: Session):
    PaperRepository(db_session).upsert_many(
        [make_dto(1, authors=["Amy Lee", "amy  lee", "  ", "Bob"])]
    )
    db_session.commit()
    paper = db_session.get(Paper, "2401.00001")
    assert paper is not None
    assert [(a.author.name, a.position) for a in paper.authors] == [("Amy Lee", 0), ("Bob", 1)]


def test_changed_author_list_replaces_links_but_keeps_author_rows(db_session: Session):
    repo = PaperRepository(db_session)
    repo.upsert_many([make_dto(1, authors=["Amy", "Bob"])])
    db_session.commit()
    repo.upsert_many([make_dto(1, authors=["Bob", "Cat"], updated_days=1)])
    db_session.commit()
    db_session.expire_all()
    paper = db_session.get(Paper, "2401.00001")
    assert paper is not None
    assert [a.author.name for a in paper.authors] == ["Bob", "Cat"]
    assert count(db_session, Author) == 3  # Amy stays; authors outlive their links


def test_newer_version_updates_content(db_session: Session):
    repo = PaperRepository(db_session)
    repo.upsert_many([make_dto(1, title="Old title", version=1)])
    db_session.commit()
    result = repo.upsert_many([make_dto(1, title="New title", version=2, updated_days=5)])
    db_session.commit()
    assert result.updated == 1
    row = db_session.get(Paper, "2401.00001")
    assert row is not None
    assert (row.title, row.title_norm, row.latest_version) == ("New title", "new title", 2)


def test_stale_record_does_not_overwrite_newer_data(db_session: Session):
    repo = PaperRepository(db_session)
    repo.upsert_many([make_dto(1, title="Newer", version=3, updated_days=10)])
    db_session.commit()
    before = db_session.get(Paper, "2401.00001")
    assert before is not None
    stamp = before.updated_at

    result = repo.upsert_many([make_dto(1, title="Older", version=1, updated_days=0)])
    db_session.commit()

    assert (result.updated, result.stale) == (0, 1)
    db_session.expire_all()
    row = db_session.get(Paper, "2401.00001")
    assert row is not None
    assert (row.title, row.latest_version, row.updated_at) == ("Newer", 3, stamp)


def test_sparse_record_never_erases_optional_fields(db_session: Session):
    repo = PaperRepository(db_session)
    repo.upsert_many([make_dto(1, doi="10.1/abc", comment="NeurIPS 2020", journal_ref="J. 1")])
    db_session.commit()
    repo.upsert_many([make_dto(1, doi=None, comment=None, journal_ref=None, updated_days=1)])
    db_session.commit()
    db_session.expire_all()
    row = db_session.get(Paper, "2401.00001")
    assert row is not None
    assert (row.doi, row.comment, row.journal_ref) == ("10.1/abc", "NeurIPS 2020", "J. 1")


def test_citation_data_survives_a_re_ingest(db_session: Session):
    repo = PaperRepository(db_session)
    repo.upsert_many([make_dto(1)])
    row = db_session.get(Paper, "2401.00001")
    assert row is not None
    row.citation_count, row.citation_fetched_at = 42, datetime(2024, 5, 1, tzinfo=UTC)
    db_session.commit()
    repo.upsert_many([make_dto(1, updated_days=1)])
    db_session.commit()
    db_session.expire_all()
    row = db_session.get(Paper, "2401.00001")
    assert row is not None and row.citation_count == 42


def test_duplicate_ids_inside_one_batch_keep_the_most_recent(db_session: Session):
    result = PaperRepository(db_session).upsert_many(
        [
            make_dto(1, title="v2", version=2, updated_days=3),
            make_dto(1, title="v1", version=1, updated_days=0),
        ]
    )
    db_session.commit()
    assert result.inserted == 1
    row = db_session.get(Paper, "2401.00001")
    assert row is not None and row.title == "v2"


def test_empty_batch_is_a_noop(db_session: Session):
    result = PaperRepository(db_session).upsert_many([])
    assert (result.inserted, result.updated, result.stale, result.total) == (0, 0, 0, 0)


def test_upsert_does_not_commit(db_engine):
    with Session(db_engine) as writer:
        PaperRepository(writer).upsert_many(make_dtos(2))
        writer.rollback()  # the caller owns the transaction
    with Session(db_engine) as reader:
        assert count(reader, Paper) == 0


def test_large_batch_exceeds_the_in_clause_chunk(db_session: Session):
    repo = PaperRepository(db_session)
    repo.upsert_many(make_dtos(1100))
    db_session.commit()
    again = repo.upsert_many(make_dtos(1100))
    db_session.commit()
    assert (again.inserted, again.updated) == (0, 1100)
    assert repo.count() == 1100


def test_get_by_ids_preserves_order_and_skips_unknown(db_session: Session):
    repo = PaperRepository(db_session)
    repo.upsert_many(make_dtos(3))
    db_session.commit()
    got = repo.get_by_ids(["2401.00003", "missing", "2401.00001", "2401.00003"])
    assert [p.id for p in got] == ["2401.00003", "2401.00001", "2401.00003"]
    assert repo.get_by_ids([]) == []


def test_search_by_title_norm_ignores_case_and_punctuation(db_session: Session):
    repo = PaperRepository(db_session)
    repo.upsert_many(
        [
            make_dto(1, title="Retrieval-Augmented Generation for NLP"),
            make_dto(2, title="Something else"),
        ]
    )
    db_session.commit()
    hits = repo.search_by_title_norm("  retrieval augmented GENERATION for nlp!! ")
    assert [p.id for p in hits] == ["2401.00001"]
    assert repo.search_by_title_norm("no such title") == []
    assert repo.search_by_title_norm("???") == []


def test_search_by_title_norm_respects_limit(db_session: Session):
    repo = PaperRepository(db_session)
    repo.upsert_many([make_dto(i, title="A Survey") for i in range(1, 6)])
    db_session.commit()
    assert len(repo.search_by_title_norm("a survey", limit=3)) == 3


# ================================================================ TopicRepository
def test_get_or_create_is_idempotent(db_session: Session):
    repo = TopicRepository(db_session)
    first, created = repo.get_or_create("rag", "RAG", ["abs:rag"])
    again, created_again = repo.get_or_create("rag", "retrieval augmented generation")
    assert (created, created_again) == (True, False)
    assert again.id == first.id and again.raw_query == "RAG"  # first spelling wins
    assert first.expanded_queries == ["abs:rag"] and first.build_count == 0
    assert count(db_session, Topic) == 1
    assert repo.get_by_slug("nope") is None


def test_record_build_bumps_count_and_timestamp(db_session: Session):
    repo = TopicRepository(db_session)
    topic, _ = repo.get_or_create("rag", "RAG")
    assert topic.last_built_at is None
    repo.record_build(topic, ["q1", "q2"])
    repo.record_build(topic)
    assert topic.build_count == 2 and topic.last_built_at is not None
    assert topic.expanded_queries == ["q1", "q2"]  # untouched when not supplied


# ================================================================== JobRepository
@pytest.fixture
def topic(db_session: Session) -> Topic:
    return TopicRepository(db_session).get_or_create("rag", "RAG")[0]


def running_job(db_session: Session, topic: Topic) -> tuple[JobRepository, Job]:
    jobs = JobRepository(db_session)
    job = jobs.create(topic.id)
    jobs.start(job)
    return jobs, job


def test_create_starts_queued_at_search(db_session: Session, topic: Topic):
    job = JobRepository(db_session).create(topic.id)
    assert (job.status, job.stage, job.progress) == (JobStatus.QUEUED, JobStage.SEARCH, 0.0)
    assert job.started_at is None and job.finished_at is None


def test_happy_path_through_every_stage(db_session: Session, topic: Topic):
    jobs, job = running_job(db_session, topic)
    assert job.status is JobStatus.RUNNING and job.started_at is not None
    for stage, progress in [
        (JobStage.RANK, 0.2),
        (JobStage.EXTRACT, 0.4),
        (JobStage.GRAPH, 0.7),
        (JobStage.MAP, 0.9),
    ]:
        jobs.advance_stage(job, stage, progress=progress)
        assert (job.stage, job.progress) == (stage, progress)
    jobs.complete(job, cost_inr=3.5)
    db_session.commit()
    db_session.refresh(job)
    assert (job.status, job.stage, job.progress) == (JobStatus.COMPLETE, JobStage.DONE, 1.0)
    assert job.finished_at is not None and job.cost_inr == 3.5


@pytest.mark.parametrize("terminal", ["complete", "fail", "cancel"])
@pytest.mark.parametrize("target", ["start", "complete", "fail", "cancel"])
def test_terminal_jobs_have_no_exit(db_session: Session, topic: Topic, terminal: str, target: str):
    jobs, job = running_job(db_session, topic)
    {
        "complete": jobs.complete,
        "fail": lambda j: jobs.fail(j, "E", "boom"),
        "cancel": jobs.cancel,
    }[terminal](job)
    action = {
        "start": jobs.start,
        "complete": jobs.complete,
        "fail": lambda j: jobs.fail(j, "E", "again"),
        "cancel": jobs.cancel,
    }[target]
    with pytest.raises(InvalidJobTransition):
        action(job)


def test_complete_to_running_is_illegal(db_session: Session, topic: Topic):
    jobs, job = running_job(db_session, topic)
    jobs.complete(job)
    with pytest.raises(InvalidJobTransition, match="complete -> running"):
        jobs.start(job)


def test_queued_job_cannot_complete_or_advance(db_session: Session, topic: Topic):
    jobs = JobRepository(db_session)
    job = jobs.create(topic.id)
    with pytest.raises(InvalidJobTransition):
        jobs.complete(job)
    with pytest.raises(InvalidJobTransition):
        jobs.advance_stage(job, JobStage.RANK)
    with pytest.raises(InvalidJobTransition):
        jobs.start(jobs.start(job))  # running -> running


def test_queued_job_can_be_cancelled_or_failed(db_session: Session, topic: Topic):
    jobs = JobRepository(db_session)
    job = jobs.create(topic.id)
    jobs.cancel(job)
    assert job.status is JobStatus.CANCELLED and job.finished_at is not None
    other = jobs.create(topic.id)  # cancelled job no longer blocks
    jobs.fail(other, "Boom", "queue rejected")
    assert other.status is JobStatus.FAILED


def test_stages_only_move_forward(db_session: Session, topic: Topic):
    jobs, job = running_job(db_session, topic)
    jobs.advance_stage(job, JobStage.EXTRACT)
    for bad in (JobStage.SEARCH, JobStage.RANK, JobStage.EXTRACT):
        with pytest.raises(InvalidJobTransition):
            jobs.advance_stage(job, bad)
    with pytest.raises(InvalidJobTransition, match="complete"):
        jobs.advance_stage(job, JobStage.DONE)


def test_progress_is_validated_and_monotonic(db_session: Session, topic: Topic):
    jobs, job = running_job(db_session, topic)
    jobs.update_progress(job, 0.5)
    with pytest.raises(ValueError, match="decrease"):
        jobs.update_progress(job, 0.4)
    for bad in (-0.1, 1.1):
        with pytest.raises(ValueError, match="within"):
            jobs.update_progress(job, bad)
    assert job.progress == 0.5


def test_detail_and_checkpoint_are_merged_and_persisted(db_session: Session, topic: Topic):
    jobs, job = running_job(db_session, topic)
    jobs.update_progress(job, 0.1, detail={"papers_found": 150}, checkpoint={"search": {"n": 150}})
    jobs.advance_stage(
        job, JobStage.RANK, detail={"papers_ranked": 40}, checkpoint={"rank": {"top": ["a"]}}
    )
    db_session.commit()
    db_session.expire_all()
    fresh = db_session.get(Job, job.id)
    assert fresh is not None
    assert fresh.stage_detail == {"papers_found": 150, "papers_ranked": 40}
    assert fresh.checkpoint == {"search": {"n": 150}, "rank": {"top": ["a"]}}


def test_fail_records_error_and_finish_time(db_session: Session, topic: Topic):
    jobs, job = running_job(db_session, topic)
    jobs.fail(job, "ArxivHTTPError", "HTTP 503")
    assert job.status is JobStatus.FAILED
    assert (job.error_type, job.error_message) == ("ArxivHTTPError", "HTTP 503")
    assert job.finished_at is not None
    with pytest.raises(InvalidJobTransition):
        jobs.update_progress(job, 0.9)


def test_find_active_for_topic_blocks_a_duplicate_concurrent_job(db_session: Session, topic: Topic):
    jobs = JobRepository(db_session)
    assert jobs.find_active_for_topic(topic.id) is None
    first = jobs.create(topic.id)
    assert jobs.find_active_for_topic(topic.id) is first
    with pytest.raises(ActiveJobExists) as excinfo:
        jobs.create(topic.id)
    assert excinfo.value.job is first
    jobs.start(first)
    with pytest.raises(ActiveJobExists):  # running still counts as active
        jobs.create(topic.id)
    jobs.complete(first)
    assert jobs.find_active_for_topic(topic.id) is None
    assert jobs.create(topic.id) is not first  # finished jobs free the topic


def test_other_topics_are_unaffected_by_an_active_job(db_session: Session, topic: Topic):
    other, _ = TopicRepository(db_session).get_or_create("dpo", "DPO")
    jobs = JobRepository(db_session)
    jobs.create(topic.id)
    jobs.create(other.id)
    assert count(db_session, Job) == 2


def test_race_is_caught_by_the_unique_index_and_keeps_caller_work(db_engine):
    """Two sessions pass the pre-check at once; the database still allows only one."""
    with Session(db_engine) as setup:
        topic, _ = TopicRepository(setup).get_or_create("rag", "RAG")
        winner = JobRepository(setup).create(topic.id)
        setup.commit()
        topic_id, winner_id = topic.id, winner.id

    with Session(db_engine) as loser_session:
        PaperRepository(loser_session).upsert_many(make_dtos(2))  # caller's pending work
        loser = JobRepository(loser_session)
        real_lookup = loser.find_active_for_topic
        lookups: list[int] = []

        def blind_first_lookup(tid: int) -> Job | None:
            lookups.append(tid)
            return None if len(lookups) == 1 else real_lookup(tid)

        loser.find_active_for_topic = blind_first_lookup  # type: ignore[method-assign]
        with pytest.raises(ActiveJobExists) as excinfo:
            loser.create(topic_id)
        assert len(lookups) == 2  # pre-check was fooled; the insert itself was rejected
        assert excinfo.value.job.id == winner_id
        loser_session.commit()  # the savepoint undid only the failed insert

    with Session(db_engine) as check:
        assert count(check, Paper) == 2 and count(check, Job) == 1


# ============================================================ stale-job recovery
def lease_expired_ago(job: Job, minutes: float) -> Job:
    """Make the job look like a worker that stopped renewing `minutes` ago."""
    job.lease_expires_at = utcnow() - timedelta(minutes=minutes)
    return job


def test_job_whose_lease_expired_is_failed_as_abandoned_and_frees_the_topic(
    db_session: Session, topic: Topic
):
    jobs, job = running_job(db_session, topic)
    lease_expired_ago(job, 10)

    reaped = jobs.fail_stale()

    assert reaped == [job]
    assert job.status is JobStatus.FAILED and job.error_type == ABANDONED == "Abandoned"
    message = job.error_message or ""
    assert "lease expired 10.0 min ago" in message and "presumed dead" in message
    assert job.finished_at is not None
    assert jobs.find_active_for_topic(topic.id) is None
    with pytest.raises(InvalidJobTransition):  # a reaped job cannot be revived
        jobs.start(job)


def test_job_with_a_live_lease_stays_active_and_still_blocks_the_topic(
    db_session: Session, topic: Topic
):
    jobs, job = running_job(db_session, topic)

    assert jobs.fail_stale() == []

    assert job.status is JobStatus.RUNNING and job.error_type is None
    assert jobs.find_active_for_topic(topic.id) is job
    with pytest.raises(ActiveJobExists):  # the unique-index guard is untouched
        jobs.create(topic.id)


def test_start_grants_a_twenty_minute_lease(db_session: Session, topic: Topic):
    assert timedelta(minutes=20) == JOB_LEASE
    jobs, job = running_job(db_session, topic)
    assert job.started_at is not None
    assert job.lease_expires_at == job.started_at + JOB_LEASE
    assert jobs.fail_stale(now=job.started_at + timedelta(minutes=19)) == []
    assert jobs.fail_stale(now=job.started_at + timedelta(minutes=21)) == [job]


def test_a_job_that_keeps_renewing_is_never_reaped_however_long_it_runs(
    db_session: Session, topic: Topic
):
    jobs, job = running_job(db_session, topic)
    job.started_at = utcnow() - timedelta(hours=3)  # far older than any lease
    lease_expired_ago(job, 1)
    jobs.update_progress(job, 0.5)  # the heartbeat

    assert jobs.fail_stale() == []
    assert job.status is JobStatus.RUNNING


def test_progress_stage_changes_and_renew_lease_all_push_the_lease_forward(
    db_session: Session, topic: Topic
):
    jobs, job = running_job(db_session, topic)

    def renewed_by(action: Callable[[], object]) -> bool:
        soon = utcnow() + timedelta(seconds=1)
        job.lease_expires_at = soon
        action()
        return job.lease_expires_at is not None and job.lease_expires_at > soon + timedelta(
            minutes=19
        )

    assert renewed_by(lambda: jobs.update_progress(job, 0.1))
    assert renewed_by(lambda: jobs.advance_stage(job, JobStage.RANK, progress=0.2))
    assert renewed_by(lambda: jobs.renew_lease(job))


def test_renewing_a_finished_job_is_rejected(db_session: Session, topic: Topic):
    jobs, job = running_job(db_session, topic)
    jobs.complete(job)
    lease = job.lease_expires_at
    with pytest.raises(InvalidJobTransition, match="renew"):
        jobs.renew_lease(job)
    assert job.lease_expires_at == lease


def test_ensure_running_returns_the_job_and_raises_once_it_was_reaped(
    db_session: Session, topic: Topic
):
    jobs, job = running_job(db_session, topic)
    db_session.commit()
    assert jobs.ensure_running(job.id) is job

    lease_expired_ago(job, 5)
    jobs.fail_stale()
    db_session.commit()

    with pytest.raises(JobAbandoned) as excinfo:
        jobs.ensure_running(job.id)
    assert excinfo.value.job is job and "failed" in str(excinfo.value)


def test_ensure_running_sees_a_reap_committed_by_another_session(db_engine):
    with Session(db_engine) as worker:
        topic, _ = TopicRepository(worker).get_or_create("rag", "RAG")
        jobs = JobRepository(worker)
        job = jobs.create(topic.id)
        jobs.start(job)
        worker.commit()
        job_id = job.id

        with Session(db_engine) as reaper:  # e.g. another process's recovery sweep
            stale = reaper.get(Job, job_id)
            assert stale is not None
            lease_expired_ago(stale, 5)
            assert JobRepository(reaper).fail_stale() == [stale]
            reaper.commit()

        assert job.status is JobStatus.RUNNING  # the worker's cached copy is out of date
        with pytest.raises(JobAbandoned):
            jobs.ensure_running(job_id)


@pytest.mark.parametrize(
    "write",
    ["complete", "fail", "cancel", "update_progress", "advance_stage", "renew_lease"],
)
def test_a_reap_committed_after_the_check_still_blocks_every_later_write(db_engine, write: str):
    """`ensure_running` passed, then another session reaped the job before the write."""
    with Session(db_engine) as worker:
        topic, _ = TopicRepository(worker).get_or_create("rag", "RAG")
        jobs = JobRepository(worker)
        job = jobs.create(topic.id)
        jobs.start(job)
        worker.commit()
        job_id = job.id
        job = jobs.ensure_running(job_id)

        with Session(db_engine) as reaper:
            stale = reaper.get(Job, job_id)
            assert stale is not None
            lease_expired_ago(stale, 5)
            assert JobRepository(reaper).fail_stale() == [stale]
            reaper.commit()

        action: Callable[[Job], object] = {
            "complete": jobs.complete,
            "fail": lambda j: jobs.fail(j, "ArxivHTTPError", "HTTP 503"),
            "cancel": jobs.cancel,
            "update_progress": lambda j: jobs.update_progress(j, 0.5),
            "advance_stage": lambda j: jobs.advance_stage(j, JobStage.RANK),
            "renew_lease": jobs.renew_lease,
        }[write]
        with pytest.raises(JobAbandoned, match="is failed, not running") as excinfo:
            action(job)
        assert excinfo.value.job.status is JobStatus.FAILED  # the copy now shows the truth
        worker.rollback()

    with Session(db_engine) as check:
        stored = check.get(Job, job_id)
        assert stored is not None
        assert (stored.status, stored.error_type) == (JobStatus.FAILED, ABANDONED)
        assert (stored.stage, stored.progress) == (JobStage.SEARCH, 0.0)


def test_a_job_renewed_between_the_sweep_and_the_reap_is_not_reaped(db_engine):
    with Session(db_engine) as worker:
        topic, _ = TopicRepository(worker).get_or_create("rag", "RAG")
        jobs = JobRepository(worker)
        job = jobs.create(topic.id)
        jobs.start(job)
        lease_expired_ago(job, 5)
        worker.commit()

        with Session(db_engine) as reaper:
            sweep = JobRepository(reaper)
            real_claim = sweep._claim

            def renew_first(*args: Any) -> bool:  # the worker's heartbeat lands here
                jobs.update_progress(job, 0.5)
                worker.commit()
                return real_claim(*args)

            sweep._claim = renew_first  # type: ignore[method-assign]
            assert sweep.fail_stale() == []
            reaper.commit()

        worker.refresh(job)
        assert job.status is JobStatus.RUNNING and job.progress == 0.5
        lease = _utc_aware(job.lease_expires_at)
        assert lease is not None and lease > utcnow()


def test_hold_extends_a_valid_lease_without_a_pending_write(db_session: Session, topic: Topic):
    jobs, job = running_job(db_session, topic)
    job.lease_expires_at = utcnow() + timedelta(seconds=30)
    db_session.flush()

    assert jobs.hold(job) is job
    lease = _utc_aware(job.lease_expires_at)
    assert lease is not None and lease > utcnow() + timedelta(minutes=19)
    assert job not in db_session.dirty  # the UPDATE already wrote it; nothing is re-sent
    db_session.expire(job)
    stored = _utc_aware(job.lease_expires_at)
    assert stored is not None and stored > utcnow() + timedelta(minutes=19)


def test_hold_refuses_a_running_job_whose_lease_lapsed(db_session: Session, topic: Topic):
    jobs, job = running_job(db_session, topic)
    lease_expired_ago(job, 1)
    db_session.flush()
    lapsed = job.lease_expires_at

    with pytest.raises(LeaseExpired, match="lease expired") as excinfo:
        jobs.hold(job)
    assert isinstance(excinfo.value, JobAbandoned)  # callers stop work the same way
    assert job.status is JobStatus.RUNNING
    assert _utc_aware(job.lease_expires_at) == _utc_aware(lapsed)  # not extended


@pytest.mark.parametrize("finish", ["complete", "fail", "cancel"])
def test_hold_refuses_a_job_that_is_no_longer_running(
    db_session: Session, topic: Topic, finish: str
):
    jobs, job = running_job(db_session, topic)
    {
        "complete": jobs.complete,
        "fail": lambda j: jobs.fail(j, "Boom", "boom"),
        "cancel": jobs.cancel,
    }[finish](job)

    with pytest.raises(JobAbandoned) as excinfo:
        jobs.hold(job)
    assert not isinstance(excinfo.value, LeaseExpired)


def test_hold_sees_a_reap_committed_by_another_session(db_engine):
    with Session(db_engine) as worker:
        topic, _ = TopicRepository(worker).get_or_create("rag", "RAG")
        jobs = JobRepository(worker)
        job = jobs.create(topic.id)
        jobs.start(job)
        worker.commit()
        job_id = job.id

        with Session(db_engine) as reaper:
            stale = reaper.get(Job, job_id)
            assert stale is not None
            lease_expired_ago(stale, 5)
            assert JobRepository(reaper).fail_stale() == [stale]
            reaper.commit()

        assert job.status is JobStatus.RUNNING  # the worker's copy is out of date
        with pytest.raises(JobAbandoned, match="is failed, not running"):
            jobs.hold(job)
        assert job.status is JobStatus.FAILED


def test_a_committed_hold_protects_the_job_from_a_later_sweep(db_engine):
    with Session(db_engine) as worker:
        topic, _ = TopicRepository(worker).get_or_create("rag", "RAG")
        jobs = JobRepository(worker)
        job = jobs.create(topic.id)
        jobs.start(job)
        job.lease_expires_at = utcnow() + timedelta(seconds=1)
        worker.commit()
        jobs.hold(job)
        worker.commit()
        job_id = job.id

    with Session(db_engine) as reaper:
        later = utcnow() + timedelta(minutes=5)  # past the old lease, inside the new one
        assert JobRepository(reaper).fail_stale(now=later) == []
        stored = reaper.get(Job, job_id)
        assert stored is not None and stored.status is JobStatus.RUNNING


def test_an_uncommitted_hold_blocks_other_writers_until_it_commits(db_engine):
    """On SQLite the hold takes the database write lock: a second connection cannot write
    (here, reap the job) until the holder commits, so read-check-insert under a hold is
    atomic across processes."""
    impatient = create_engine(db_engine.url, connect_args={"timeout": 0.05})
    try:
        with Session(db_engine) as worker:
            topic, _ = TopicRepository(worker).get_or_create("rag", "RAG")
            jobs = JobRepository(worker)
            job = jobs.create(topic.id)
            jobs.start(job)
            worker.commit()
            jobs.hold(job)  # not committed: the lock is still held

            with Session(impatient) as other:
                with pytest.raises(OperationalError, match="locked"):
                    other.execute(update(Job).values(error_message="x"))
                other.rollback()

            worker.commit()
            with Session(impatient) as other:
                other.execute(update(Job).values(error_message="x"))  # free once committed
                other.commit()
    finally:
        impatient.dispose()


def _utc_aware(dt: datetime | None) -> datetime | None:
    return None if dt is None else dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


def test_ensure_running_rejects_an_unknown_job(db_session: Session):
    with pytest.raises(LookupError):
        JobRepository(db_session).ensure_running(uuid.uuid4())


def test_topic_can_be_processed_again_after_recovery(db_session: Session, topic: Topic):
    jobs, stale = running_job(db_session, topic)
    lease_expired_ago(stale, 25)
    jobs.fail_stale()
    db_session.commit()

    retry = jobs.create(topic.id)  # no ActiveJobExists any more
    jobs.start(retry)
    db_session.commit()

    assert retry.id != stale.id and retry.status is JobStatus.RUNNING
    assert jobs.find_active_for_topic(topic.id) is retry
    with pytest.raises(ActiveJobExists):  # and the new job is protected like any other
        jobs.create(topic.id)
    jobs.complete(retry)
    assert {j.status for j in db_session.scalars(select(Job))} == {
        JobStatus.FAILED,
        JobStatus.COMPLETE,
    }


@pytest.mark.parametrize("finish", ["complete", "fail", "cancel"])
def test_finished_jobs_are_never_touched(db_session: Session, topic: Topic, finish: str):
    jobs, job = running_job(db_session, topic)
    {
        "complete": jobs.complete,
        "fail": lambda j: jobs.fail(j, "ArxivHTTPError", "HTTP 503"),
        "cancel": jobs.cancel,
    }[finish](job)
    lease_expired_ago(job, 600)
    status, error_type = job.status, job.error_type

    assert jobs.fail_stale() == []
    assert (job.status, job.error_type) == (status, error_type)


def test_latest_complete_returns_the_newest_successful_job(db_session: Session, topic: Topic):
    jobs = JobRepository(db_session)
    assert jobs.latest_complete(topic.id) is None

    first = jobs.create(topic.id)
    jobs.start(first)
    jobs.complete(first)
    failed = jobs.create(topic.id)
    jobs.start(failed)
    jobs.fail(failed, "Boom", "x")
    second = jobs.create(topic.id)
    jobs.start(second)
    jobs.complete(second)
    first.finished_at = utcnow() - timedelta(hours=1)
    db_session.flush()

    assert jobs.latest_complete(topic.id) is second
    other, _ = TopicRepository(db_session).get_or_create("dpo", "DPO")
    assert jobs.latest_complete(other.id) is None


def test_queued_jobs_are_not_reaped_because_they_have_no_lease(db_session: Session, topic: Topic):
    jobs = JobRepository(db_session)
    queued = jobs.create(topic.id)
    assert queued.started_at is None and queued.lease_expires_at is None

    assert jobs.fail_stale(now=utcnow() + timedelta(days=365)) == []
    assert queued.status is JobStatus.QUEUED


def test_sweep_can_be_scoped_to_one_topic(db_session: Session, topic: Topic):
    other, _ = TopicRepository(db_session).get_or_create("dpo", "DPO")
    jobs, mine = running_job(db_session, topic)
    _, theirs = running_job(db_session, other)
    lease_expired_ago(mine, 60)
    lease_expired_ago(theirs, 60)

    assert jobs.fail_stale(topic_id=topic.id) == [mine]
    assert (mine.status, theirs.status) == (JobStatus.FAILED, JobStatus.RUNNING)

    assert jobs.fail_stale() == [theirs]  # an unscoped sweep gets the rest


# ============================================================== EmbeddingRepository
MODEL = "test-model"


def vec(*values: float) -> np.ndarray:
    return np.array(values, dtype=np.float32)


@pytest.fixture
def embeddings(db_session: Session) -> EmbeddingRepository:
    PaperRepository(db_session).upsert_many(make_dtos(3))
    return EmbeddingRepository(db_session)


def test_embedding_round_trips_float32_bytes(db_session: Session, embeddings: EmbeddingRepository):
    original = vec(0.25, -0.5, 1.0)
    written = embeddings.upsert_many(MODEL, [EmbeddingRecord("2401.00001", "h1", original)])
    db_session.commit()

    assert written == 1
    row = db_session.get(PaperEmbedding, "2401.00001")
    assert row is not None and (row.model, row.dim) == (MODEL, 3)
    got = embeddings.get_current(MODEL, {"2401.00001": "h1"})
    assert got["2401.00001"].dtype == np.float32
    assert np.array_equal(got["2401.00001"], original)


def test_get_current_skips_stale_hash_other_model_and_unknown_papers(
    embeddings: EmbeddingRepository,
):
    embeddings.upsert_many(
        MODEL,
        [
            EmbeddingRecord("2401.00001", "h1", vec(1, 0)),
            EmbeddingRecord("2401.00002", "h2", vec(0, 1)),
        ],
    )

    got = embeddings.get_current(
        MODEL, {"2401.00001": "h1", "2401.00002": "CHANGED", "2401.00003": "h3"}
    )
    assert set(got) == {"2401.00001"}  # changed text and a paper with no row are absent
    assert embeddings.get_current("other-model", {"2401.00001": "h1"}) == {}


def test_upsert_replaces_in_place_and_a_new_model_overwrites(
    db_session: Session, embeddings: EmbeddingRepository
):
    embeddings.upsert_many(MODEL, [EmbeddingRecord("2401.00001", "h1", vec(1, 0))])
    embeddings.upsert_many(MODEL, [EmbeddingRecord("2401.00001", "h2", vec(0, 1))])
    assert embeddings.count() == 1  # replaced, not duplicated
    assert np.array_equal(
        embeddings.get_current(MODEL, {"2401.00001": "h2"})["2401.00001"], vec(0, 1)
    )

    # paper_id is the primary key: a different model takes over the single slot.
    embeddings.upsert_many("model-b", [EmbeddingRecord("2401.00001", "h2", vec(1, 1, 1))])
    db_session.commit()
    assert (embeddings.count(), embeddings.count(MODEL), embeddings.count("model-b")) == (1, 0, 1)


def test_upsert_last_record_for_a_paper_wins_within_a_batch(embeddings: EmbeddingRepository):
    embeddings.upsert_many(
        MODEL,
        [
            EmbeddingRecord("2401.00001", "old", vec(1, 0)),
            EmbeddingRecord("2401.00001", "new", vec(0, 1)),
        ],
    )
    assert embeddings.count() == 1
    assert list(embeddings.get_current(MODEL, {"2401.00001": "new"})) == ["2401.00001"]


def test_upsert_rejects_non_1d_or_empty_vectors(embeddings: EmbeddingRepository):
    with pytest.raises(ValueError):
        embeddings.upsert_many(MODEL, [EmbeddingRecord("2401.00001", "h", np.zeros((2, 2)))])
    with pytest.raises(ValueError):
        embeddings.upsert_many(MODEL, [EmbeddingRecord("2401.00001", "h", np.zeros(0))])
    assert embeddings.count() == 0


def test_empty_inputs_are_no_ops(embeddings: EmbeddingRepository):
    assert embeddings.upsert_many(MODEL, []) == 0
    assert embeddings.get_current(MODEL, {}) == {}


# ============================================================== InsightRepository
KEY = InsightKey("2401.00001", "extract_v1", "claude-haiku-5-5")
HASH = insight_source_hash("Title 1", "Abstract 1")


@pytest.fixture
def insights(db_session: Session) -> InsightRepository:
    PaperRepository(db_session).upsert_many(make_dtos(2))
    return InsightRepository(db_session)


def span(field: str, start: int = 0) -> SpanRecord:
    return SpanRecord(field, "a verbatim quote", EvidenceSource.ABSTRACT, start, start + 16, 1.0)


def content(**overrides: Any) -> InsightContent:
    fields: dict[str, Any] = {
        "confidence": 0.8,
        "verified": True,
        "problem": "Retrieval is slow",
        "method_summary": "Index the corpus once",
        "contributions": ["A faster index"],
        "paper_type": PaperType.METHOD,
        "spans": [span("problem"), span("method_summary", 20), span("contributions[0]", 40)],
    }
    fields.update(overrides)
    return InsightContent(**fields)


def test_source_hash_tracks_the_exact_title_and_abstract():
    assert insight_source_hash("T", "A") == insight_source_hash("T", "A")
    assert insight_source_hash("T", "A") != insight_source_hash("T", "A.")
    assert insight_source_hash("T", "A") != insight_source_hash("T2", "A")
    assert insight_source_hash("ab", "c") != insight_source_hash("a", "bc")  # boundary kept


def test_saved_insight_is_reused_only_with_the_same_key_and_text(
    insights: InsightRepository, db_session: Session
):
    saved = insights.save_ok(KEY, HASH, content(), input_tokens=900, output_tokens=450)
    db_session.commit()

    found = insights.get_reusable(KEY, HASH)
    assert found is saved and found.status is InsightStatus.OK
    assert [s.field for s in found.spans] == ["problem", "method_summary", "contributions[0]"]
    assert (found.input_tokens, found.output_tokens) == (900, 450)

    assert insights.get_reusable(KEY, insight_source_hash("Title 1", "Edited")) is None
    assert insights.get_reusable(InsightKey(KEY.paper_id, "extract_v2", KEY.model), HASH) is None
    assert insights.get_reusable(InsightKey(KEY.paper_id, KEY.prompt_version, "x"), HASH) is None
    assert insights.get_reusable(InsightKey("2401.00002", "extract_v1", KEY.model), HASH) is None


def test_saving_over_a_stale_row_replaces_it_and_its_spans(
    insights: InsightRepository, db_session: Session
):
    insights.save_ok(KEY, "old-hash", content(), input_tokens=1, output_tokens=1)
    db_session.commit()

    fresh = insights.save_ok(
        KEY,
        HASH,
        content(problem="Retrieval is costly", spans=[span("problem")]),
        input_tokens=2,
        output_tokens=2,
    )
    db_session.commit()

    assert count(db_session, Insight) == 1 and count(db_session, EvidenceSpan) == 1
    assert insights.get_reusable(KEY, HASH) is fresh
    assert fresh.problem == "Retrieval is costly"


def test_a_failed_extraction_is_cached_without_any_content(
    insights: InsightRepository, db_session: Session
):
    insights.save_failed(KEY, HASH, input_tokens=1800, output_tokens=0)
    db_session.commit()

    row = insights.get_reusable(KEY, HASH)  # cached, so a re-run does not pay again
    assert row is not None and row.status is InsightStatus.FAILED
    assert (row.problem, row.method_summary, row.paper_type, row.metrics) == (None,) * 4
    assert row.contributions == [] and row.spans == [] and row.verified is False
    assert row.input_tokens == 1800


def test_an_unusable_insight_keeps_what_survived_and_what_was_dropped(
    insights: InsightRepository, db_session: Session
):
    kept = content(
        verified=False,
        problem=None,
        method_summary=None,
        dropped_fields=["problem", "method_summary"],
        spans=[span("contributions[0]")],
    )
    row = insights.save_unusable(KEY, HASH, kept, input_tokens=900, output_tokens=450)
    db_session.commit()
    db_session.expire_all()

    assert row.status is InsightStatus.UNUSABLE and row.verified is False
    assert (row.problem, row.method_summary) == (None, None)  # dropped is NULL, not text
    assert row.dropped_fields == ["problem", "method_summary"]
    assert row.contributions == ["A faster index"]


def test_absent_metrics_are_sql_null_and_present_ones_round_trip(
    insights: InsightRepository, db_session: Session
):
    insights.save_ok(KEY, HASH, content(), input_tokens=1, output_tokens=1)
    other = InsightKey("2401.00002", KEY.prompt_version, KEY.model)
    metric = {"name": "EM", "value": "41.5", "dataset": "NQ"}
    insights.save_ok(other, HASH, content(metrics=[metric]), input_tokens=1, output_tokens=1)
    db_session.commit()

    stored = dict(db_session.execute(text("SELECT paper_id, metrics IS NULL FROM insights")).all())
    assert stored == {KEY.paper_id: 1, other.paper_id: 0}  # NULL, not the JSON text 'null'
    row = insights.get_reusable(other, HASH)
    assert row is not None and row.metrics == [metric]


def test_insight_content_rejects_inconsistent_values():
    with pytest.raises(ValueError, match="cannot be verified"):
        content(dropped_fields=["problem"])
    with pytest.raises(ValueError, match="confidence"):
        content(confidence=1.5)


def test_negative_token_counts_are_rejected(insights: InsightRepository):
    with pytest.raises(ValueError, match="negative"):
        insights.save_failed(KEY, HASH, input_tokens=-1, output_tokens=0)


def test_a_key_written_by_another_session_meanwhile_is_replaced_not_duplicated(db_engine):
    with Session(db_engine) as setup:
        PaperRepository(setup).upsert_many(make_dtos(1))
        setup.commit()

    with Session(db_engine) as late, Session(db_engine) as early:
        assert InsightRepository(late).get_reusable(KEY, HASH) is None  # nothing cached yet
        InsightRepository(early).save_ok(KEY, HASH, content(), input_tokens=1, output_tokens=1)
        early.commit()

        InsightRepository(late).save_failed(KEY, HASH, input_tokens=2, output_tokens=0)
        late.commit()

    with Session(db_engine) as check:
        assert count(check, Insight) == 1 and count(check, EvidenceSpan) == 0
        row = InsightRepository(check).get_reusable(KEY, HASH)
        assert row is not None and row.status is InsightStatus.FAILED


def test_saving_an_insight_does_not_commit(insights: InsightRepository, db_session: Session):
    insights.save_ok(KEY, HASH, content(), input_tokens=1, output_tokens=1)
    db_session.rollback()
    assert count(db_session, Insight) == 0 and count(db_session, EvidenceSpan) == 0


# ============================================================== LLMCallRepository
USAGE = ReportedUsage(input_tokens=900, output_tokens=450, cost_usd=0.000315, cost_inr=0.03)


@pytest.fixture
def ledger(db_session: Session) -> LLMCallRepository:
    return LLMCallRepository(db_session)


def open_extract(ledger: LLMCallRepository, job_id: uuid.UUID | None = None, attempt: int = 1):
    return ledger.open_request(
        purpose="extract",
        model="claude-haiku-5-5",
        prompt_version="extract_v1",
        job_id=job_id,
        attempt=attempt,
    )


def test_a_request_is_recorded_in_flight_before_it_is_sent(ledger: LLMCallRepository):
    call = open_extract(ledger, attempt=2)
    assert call.id is not None and call.status is LLMCallStatus.IN_FLIGHT
    assert (call.attempt, call.cached) == (2, False)
    assert (call.input_tokens, call.output_tokens, call.latency_ms) == (None, None, None)
    assert (call.cost_usd, call.cost_inr) == (None, None)
    with pytest.raises(ValueError, match="attempt"):
        open_extract(ledger, attempt=0)


def test_an_answered_request_records_usage_and_an_error_records_none(
    ledger: LLMCallRepository,
):
    answered = ledger.settle(open_extract(ledger), LLMCallStatus.OK, latency_ms=1200, usage=USAGE)
    assert (answered.input_tokens, answered.output_tokens) == (900, 450)
    assert (answered.cost_usd, answered.cost_inr, answered.latency_ms) == (0.000315, 0.03, 1200)

    failed = ledger.settle(
        open_extract(ledger), LLMCallStatus.RATE_LIMITED, latency_ms=80, error="HTTP 429"
    )
    assert (failed.input_tokens, failed.cost_usd, failed.error) == (None, None, "HTTP 429")


@pytest.mark.parametrize(
    ("status", "usage"),
    [
        (LLMCallStatus.OK, None),  # a response always reports usage
        (LLMCallStatus.REFUSED, None),
        (LLMCallStatus.TIMEOUT, USAGE),  # an error never does: that usage would be invented
        (LLMCallStatus.IN_FLIGHT, None),
    ],
)
def test_settling_with_inconsistent_usage_is_rejected(
    ledger: LLMCallRepository, status: LLMCallStatus, usage: ReportedUsage | None
):
    call = open_extract(ledger)
    with pytest.raises(InvalidLLMCallTransition):
        ledger.settle(call, status, latency_ms=10, usage=usage)
    assert call.status is LLMCallStatus.IN_FLIGHT


def test_a_request_is_settled_only_once(ledger: LLMCallRepository):
    call = ledger.settle(open_extract(ledger), LLMCallStatus.OK, latency_ms=10, usage=USAGE)
    with pytest.raises(InvalidLLMCallTransition, match="already ok"):
        ledger.settle(call, LLMCallStatus.TIMEOUT, latency_ms=10)
    with pytest.raises(ValueError, match="latency"):
        ledger.settle(open_extract(ledger), LLMCallStatus.TIMEOUT, latency_ms=-1)
    with pytest.raises(ValueError, match="negative"):
        ReportedUsage(input_tokens=-1, output_tokens=0, cost_usd=0.0, cost_inr=0.0)


def test_job_usage_counts_every_request_and_only_known_spend(
    db_session: Session, topic: Topic, ledger: LLMCallRepository
):
    _, job = running_job(db_session, topic)
    _, other = running_job(db_session, TopicRepository(db_session).get_or_create("dpo", "DPO")[0])
    assert ledger.usage_for_job(job.id).requests == 0

    ledger.settle(open_extract(ledger, job.id), LLMCallStatus.OVERLOADED, latency_ms=50)
    ledger.settle(
        open_extract(ledger, job.id, attempt=2), LLMCallStatus.OK, latency_ms=900, usage=USAGE
    )
    ledger.settle(
        open_extract(ledger, job.id), LLMCallStatus.INVALID_OUTPUT, latency_ms=800, usage=USAGE
    )
    open_extract(ledger, job.id)  # still in flight
    ledger.settle(open_extract(ledger, other.id), LLMCallStatus.OK, latency_ms=1, usage=USAGE)

    usage = ledger.usage_for_job(job.id)
    assert (usage.requests, usage.unsettled, usage.unknown_cost) == (4, 1, 2)
    assert usage.cost_usd == pytest.approx(2 * USAGE.cost_usd)
    assert usage.cost_inr == pytest.approx(2 * USAGE.cost_inr)
    empty = ledger.usage_for_job(uuid.uuid4())
    assert (empty.requests, empty.cost_usd, empty.cost_inr) == (0, 0.0, 0.0)


def test_a_request_recorded_before_a_crash_still_counts_after_restart(db_engine):
    with Session(db_engine) as worker:
        topic, _ = TopicRepository(worker).get_or_create("rag", "RAG")
        jobs = JobRepository(worker)
        job = jobs.create(topic.id)
        jobs.start(job)
        open_extract(LLMCallRepository(worker), job.id)
        worker.commit()  # recorded, then the process dies before the response arrives
        job_id = job.id

    with Session(db_engine) as restarted:
        usage = LLMCallRepository(restarted).usage_for_job(job_id)
        assert (usage.requests, usage.unsettled, usage.unknown_cost) == (1, 1, 1)
        assert restarted.scalar(select(LLMCall.cached)) is False  # never a cache event


# ------------------------------------------------ Phase 7: stages of one long job
def test_progress_is_per_stage_and_resets_when_a_stage_begins(db_session: Session, topic: Topic):
    jobs, job = running_job(db_session, topic)
    jobs.update_progress(job, 1.0)
    jobs.advance_stage(job, JobStage.RANK)
    assert (job.stage, job.progress) == (JobStage.RANK, 0.0)
    jobs.update_progress(job, 0.6)
    jobs.advance_stage(job, JobStage.EXTRACT, progress=0.25)
    assert job.progress == 0.25
    with pytest.raises(ValueError, match="decrease"):
        jobs.update_progress(job, 0.1)


def test_enter_stage_advances_or_continues_a_resumed_stage(db_session: Session, topic: Topic):
    jobs, job = running_job(db_session, topic)
    jobs.enter_stage(job, JobStage.RANK, checkpoint={"rank": {"selected": [1]}})
    assert (job.stage, job.progress) == (JobStage.RANK, 0.0)
    jobs.enter_stage(job, JobStage.EXTRACT, progress=0.5, detail={"papers_done": 20})

    # A resumed extraction re-enters its stage: no error, progress never goes back.
    jobs.enter_stage(job, JobStage.EXTRACT, progress=0.3, detail={"papers_cached": 12})
    assert (job.stage, job.progress) == (JobStage.EXTRACT, 0.5)
    assert job.stage_detail == {"papers_done": 20, "papers_cached": 12}
    assert job.checkpoint == {"rank": {"selected": [1]}}
    jobs.enter_stage(job, JobStage.EXTRACT, progress=0.8)
    assert job.progress == 0.8

    with pytest.raises(InvalidJobTransition, match="cannot move from extract to rank"):
        jobs.enter_stage(job, JobStage.RANK)
    with pytest.raises(InvalidJobTransition, match="complete"):
        jobs.enter_stage(job, JobStage.DONE)
    with pytest.raises(ValueError, match="within"):
        jobs.enter_stage(job, JobStage.EXTRACT, progress=1.5)


def test_enter_stage_refuses_a_job_that_is_not_running(db_session: Session, topic: Topic):
    jobs = JobRepository(db_session)
    job = jobs.create(topic.id)
    with pytest.raises(InvalidJobTransition, match="queued"):
        jobs.enter_stage(job, JobStage.RANK)
