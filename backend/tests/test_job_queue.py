"""Phase 7 step S1: the job queue, takeover and fencing in `JobRepository`, migration 0005,
and the SQLite journal mode the API and the worker share.

Two `Session`s on one SQLite file stand in for two worker processes.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect, text
from sqlalchemy.orm import Session

from app.storage.db import make_engine
from app.storage.models import Job, JobStage, JobStatus, Topic, utcnow
from app.storage.repositories import (
    ABANDONED,
    JOB_LEASE,
    ActiveJobExists,
    InvalidJobTransition,
    JobAbandoned,
    JobRepository,
    LeaseExpired,
    LeaseLost,
    TopicRepository,
    bind_lease_owner,
)

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"
A, B = "worker-a", "worker-b"


def _aware(dt: datetime | None) -> datetime | None:
    return None if dt is None else dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


def _topic(session: Session, slug: str = "rag") -> Topic:
    return TopicRepository(session).get_or_create(slug, slug.upper())[0]


def _queue(session: Session, slug: str = "rag", *, created_at: datetime | None = None) -> Job:
    job = JobRepository(session).create(_topic(session, slug).id)
    if created_at is not None:
        job.created_at = created_at
    session.commit()
    return _detach(session, job)


def _detach(session: Session, job: Job) -> Job:
    """Load the job and take it out of the session, so later commits there leave it readable
    after the session closes (it is only read, never written through, by the tests)."""
    session.refresh(job)
    session.expunge(job)
    return job


@pytest.fixture
def worker_a(db_engine: Engine) -> Iterator[Session]:
    with Session(db_engine) as session:
        bind_lease_owner(session, A)
        yield session


@pytest.fixture
def worker_b(db_engine: Engine) -> Iterator[Session]:
    with Session(db_engine) as session:
        bind_lease_owner(session, B)
        yield session


def _expire(engine: Engine, job_id: uuid.UUID, minutes: float = 5) -> None:
    """Make the job look like its worker stopped renewing `minutes` ago."""
    with Session(engine) as session:
        job = session.get(Job, job_id)
        assert job is not None
        job.lease_expires_at = utcnow() - timedelta(minutes=minutes)
        session.commit()


def _stored(engine: Engine, job_id: uuid.UUID) -> Job:
    with Session(engine) as session:
        job = session.get(Job, job_id)
        assert job is not None
        session.expunge(job)
        return job


# ------------------------------------------------------------------------- claim_next
def test_create_records_when_the_job_was_queued(db_session: Session):
    before = utcnow()
    job = _queue(db_session)
    created = _aware(job.created_at)
    assert created is not None and before <= created <= utcnow()
    assert (job.lease_owner, job.attempts) == (None, 0)


def test_claim_next_starts_the_oldest_queued_job_for_the_worker(db_engine, worker_a):
    now = utcnow()
    with Session(db_engine) as api:
        newer = _queue(api, "newer", created_at=now - timedelta(minutes=1))
        older = _queue(api, "older", created_at=now - timedelta(minutes=5))

    job = JobRepository(worker_a).claim_next(A)
    worker_a.commit()

    assert job is not None and job.id == older.id
    assert (job.status, job.lease_owner, job.attempts) == (JobStatus.RUNNING, A, 1)
    started, lease = _aware(job.started_at), _aware(job.lease_expires_at)
    assert started is not None and lease is not None
    assert lease - started == JOB_LEASE
    assert _stored(db_engine, newer.id).status is JobStatus.QUEUED


def test_claim_next_returns_none_when_nothing_is_queued(db_engine, worker_a):
    with Session(db_engine) as cli:  # a running CLI job is not in the queue
        jobs = JobRepository(cli)
        jobs.start(jobs.create(_topic(cli).id))
        cli.commit()
    assert JobRepository(worker_a).claim_next(A) is None


def test_claiming_needs_a_session_bound_to_the_same_owner(db_session: Session):
    _queue(db_session)
    with pytest.raises(ValueError, match="bind the session"):
        JobRepository(db_session).claim_next(A)
    bind_lease_owner(db_session, A)
    with pytest.raises(ValueError, match="bind the session"):
        JobRepository(db_session).claim_next(B)
    with pytest.raises(ValueError, match="non-empty"):
        bind_lease_owner(db_session, "")


def test_of_two_workers_racing_for_one_job_exactly_one_gets_it(db_engine, worker_a, worker_b):
    with Session(db_engine) as api:
        queued = _queue(api)

    jobs_a = JobRepository(worker_a)
    real_take = jobs_a._take

    def b_claims_first(*args: Any, **kwargs: Any) -> Job | None:
        # Worker A has selected the candidate; worker B claims it before A's UPDATE runs.
        assert JobRepository(worker_b).claim_next(B) is not None
        worker_b.commit()
        return real_take(*args, **kwargs)

    jobs_a._take = b_claims_first  # type: ignore[method-assign]
    assert jobs_a.claim_next(A) is None
    worker_a.commit()

    stored = _stored(db_engine, queued.id)
    assert (stored.status, stored.lease_owner, stored.attempts) == (JobStatus.RUNNING, B, 1)


def test_a_worker_that_loses_a_race_takes_the_next_job(db_engine, worker_a, worker_b):
    now = utcnow()
    with Session(db_engine) as api:
        first = _queue(api, "first", created_at=now - timedelta(minutes=2))
        second = _queue(api, "second", created_at=now - timedelta(minutes=1))

    jobs_a = JobRepository(worker_a)
    real_take = jobs_a._take
    raced = False

    def b_claims_first(*args: Any, **kwargs: Any) -> Job | None:
        nonlocal raced
        if not raced:
            raced = True
            assert JobRepository(worker_b).claim_next(B) is not None
            worker_b.commit()
        return real_take(*args, **kwargs)

    jobs_a._take = b_claims_first  # type: ignore[method-assign]
    job = jobs_a.claim_next(A)
    worker_a.commit()

    assert job is not None and job.id == second.id
    assert _stored(db_engine, first.id).lease_owner == B


# ----------------------------------------------------------------------------- fencing
def _taken_over(db_engine: Engine, worker_a: Session, worker_b: Session) -> Job:
    """A claims the job, its lease lapses, B reclaims it. Returns A's (stale) copy."""
    with Session(db_engine) as api:
        _queue(api)
    job = JobRepository(worker_a).claim_next(A)
    assert job is not None
    worker_a.commit()
    _expire(db_engine, job.id)
    reclaimed = JobRepository(worker_b).reclaim_expired(B, max_attempts=3)
    assert reclaimed is not None and reclaimed.id == job.id
    worker_b.commit()
    return job


@pytest.mark.parametrize(
    "write",
    ["update_progress", "advance_stage", "renew_lease", "complete", "fail", "cancel", "hold"],
)
def test_a_worker_that_lost_its_job_cannot_write_to_it(db_engine, worker_a, worker_b, write: str):
    stale = _taken_over(db_engine, worker_a, worker_b)
    jobs = JobRepository(worker_a)
    action = {
        "update_progress": lambda j: jobs.update_progress(j, 0.9, checkpoint={"x": 1}),
        "advance_stage": lambda j: jobs.advance_stage(j, JobStage.RANK),
        "renew_lease": jobs.renew_lease,
        "complete": jobs.complete,
        "fail": lambda j: jobs.fail(j, "Boom", "boom"),
        "cancel": jobs.cancel,
        "hold": jobs.hold,
    }[write]

    with pytest.raises(LeaseLost, match=f"held by worker {B}, not {A}") as excinfo:
        action(stale)
    assert isinstance(excinfo.value, JobAbandoned)  # callers stop work the same way
    worker_a.rollback()

    stored = _stored(db_engine, stale.id)
    assert (stored.status, stored.lease_owner, stored.attempts) == (JobStatus.RUNNING, B, 2)
    assert (stored.stage, stored.progress, stored.checkpoint) == (JobStage.SEARCH, 0.0, {})


def test_ensure_running_tells_a_worker_it_lost_the_job(db_engine, worker_a, worker_b):
    stale = _taken_over(db_engine, worker_a, worker_b)
    with pytest.raises(LeaseLost):
        JobRepository(worker_a).ensure_running(stale.id)
    assert JobRepository(worker_b).ensure_running(stale.id).lease_owner == B


def test_the_new_owner_writes_normally(db_engine, worker_a, worker_b):
    stale = _taken_over(db_engine, worker_a, worker_b)
    jobs = JobRepository(worker_b)
    job = jobs.ensure_running(stale.id)
    jobs.advance_stage(job, JobStage.RANK, progress=0.5)
    jobs.hold(job)
    jobs.complete(job)
    worker_b.commit()
    assert _stored(db_engine, stale.id).status is JobStatus.COMPLETE


def test_an_unbound_session_can_still_cancel_a_worker_job(db_engine, worker_a):
    with Session(db_engine) as api:
        queued = _queue(api)
    job = JobRepository(worker_a).claim_next(A)
    assert job is not None
    worker_a.commit()

    with Session(db_engine) as api:  # the API's DELETE /api/jobs/{id}
        jobs = JobRepository(api)
        target = jobs.get(queued.id)
        assert target is not None
        jobs.cancel(target)
        api.commit()

    with pytest.raises(JobAbandoned, match="is cancelled, not running") as excinfo:
        JobRepository(worker_a).hold(job)
    assert not isinstance(excinfo.value, LeaseLost)


def test_hold_reports_an_expired_lease_to_its_own_worker(db_engine, worker_a):
    with Session(db_engine) as api:
        _queue(api)
    job = JobRepository(worker_a).claim_next(A)
    assert job is not None
    worker_a.commit()
    _expire(db_engine, job.id)
    with pytest.raises(LeaseExpired):
        JobRepository(worker_a).hold(job)


def test_a_bound_session_cannot_start_a_job_it_could_never_write_to(worker_a):
    jobs = JobRepository(worker_a)
    job = jobs.create(_topic(worker_a).id)
    with pytest.raises(InvalidJobTransition, match="claim_next, not start"):
        jobs.start(job)
    assert job.status is JobStatus.QUEUED


def test_an_unbound_session_reads_and_holds_a_worker_job_unfenced(db_engine, worker_a):
    with Session(db_engine) as api:
        queued = _queue(api)
    assert JobRepository(worker_a).claim_next(A) is not None
    worker_a.commit()
    with Session(db_engine) as api:
        jobs = JobRepository(api)
        job = jobs.ensure_running(queued.id)
        assert job.lease_owner == A
        jobs.hold(job)  # the API never does this; it shows the fence is the session's
        api.rollback()


def test_cli_jobs_are_unfenced_and_unchanged(db_session: Session):
    jobs = JobRepository(db_session)
    job = jobs.create(_topic(db_session).id)
    jobs.start(job)
    jobs.advance_stage(job, JobStage.RANK, progress=0.5)
    jobs.hold(job)
    jobs.complete(job)
    db_session.commit()
    assert (job.status, job.lease_owner, job.attempts) == (JobStatus.COMPLETE, None, 0)


# --------------------------------------------------------------- reclaim and recovery
def test_reclaim_takes_over_an_expired_worker_job_and_counts_the_attempt(
    db_engine, worker_a, worker_b
):
    stale = _taken_over(db_engine, worker_a, worker_b)
    stored = _stored(db_engine, stale.id)
    lease = _aware(stored.lease_expires_at)
    assert lease is not None and lease > utcnow() + timedelta(minutes=19)
    assert (stored.lease_owner, stored.attempts) == (B, 2)
    assert stored.started_at == stale.started_at  # a resume is not a new start


def test_reclaim_leaves_live_cli_and_exhausted_jobs_alone(db_engine, worker_a, worker_b):
    with Session(db_engine) as setup:
        live = _queue(setup, "live")
        exhausted = _queue(setup, "exhausted")
        cli_jobs = JobRepository(setup)
        cli = cli_jobs.create(_topic(setup, "cli").id)
        cli_jobs.start(cli)
        setup.commit()
        _detach(setup, cli)
    jobs_a = JobRepository(worker_a)
    first, second = jobs_a.claim_next(A), jobs_a.claim_next(A)
    assert {j.id for j in (first, second) if j} == {live.id, exhausted.id}
    worker_a.commit()
    with Session(db_engine) as setup:
        row = setup.get(Job, exhausted.id)
        assert row is not None
        row.attempts = 3
        setup.commit()
    _expire(db_engine, exhausted.id)
    _expire(db_engine, cli.id)

    assert JobRepository(worker_b).reclaim_expired(B, max_attempts=3) is None
    assert _stored(db_engine, live.id).lease_owner == A


def test_reclaim_spares_a_job_whose_worker_renewed_in_the_meantime(db_engine, worker_a, worker_b):
    with Session(db_engine) as api:
        _queue(api)
    job = JobRepository(worker_a).claim_next(A)
    assert job is not None
    worker_a.commit()
    _expire(db_engine, job.id)

    jobs_b = JobRepository(worker_b)
    real_take = jobs_b._take

    def a_renews_first(*args: Any, **kwargs: Any) -> Job | None:
        JobRepository(worker_a).update_progress(job, 0.5)  # A's heartbeat lands here
        worker_a.commit()
        return real_take(*args, **kwargs)

    jobs_b._take = a_renews_first  # type: ignore[method-assign]
    assert jobs_b.reclaim_expired(B, max_attempts=3) is None
    worker_b.commit()
    stored = _stored(db_engine, job.id)
    assert (stored.lease_owner, stored.attempts, stored.progress) == (A, 1, 0.5)


def test_reclaim_rejects_a_non_positive_attempt_limit(worker_a):
    with pytest.raises(ValueError):
        JobRepository(worker_a).reclaim_expired(A, max_attempts=0)
    with pytest.raises(ValueError):
        JobRepository(worker_a).fail_unresumable(max_attempts=0)


def test_fail_unresumable_fails_only_expired_cli_and_exhausted_jobs(db_engine, worker_a):
    with Session(db_engine) as setup:
        resumable, exhausted, live = (_queue(setup, s) for s in ("resumable", "exhausted", "live"))
        cli_jobs = JobRepository(setup)
        cli = cli_jobs.create(_topic(setup, "cli").id)
        cli_jobs.start(cli)
        setup.commit()
        _detach(setup, cli)
        waiting = _queue(setup, "waiting", created_at=utcnow() + timedelta(hours=1))
    jobs_a = JobRepository(worker_a)
    for _ in range(3):
        assert jobs_a.claim_next(A) is not None
    worker_a.commit()
    with Session(db_engine) as setup:
        row = setup.get(Job, exhausted.id)
        assert row is not None
        row.attempts = 3
        setup.commit()
    for job_id in (resumable.id, exhausted.id, cli.id):
        _expire(db_engine, job_id)

    with Session(db_engine) as sweeper:  # any session: the reap is not fenced
        bind_lease_owner(sweeper, B)
        reaped = {j.id for j in JobRepository(sweeper).fail_unresumable(max_attempts=3)}
        sweeper.commit()

    assert reaped == {exhausted.id, cli.id}
    for job_id, reason in ((exhausted.id, "claimed 3 times"), (cli.id, "outside the worker")):
        stored = _stored(db_engine, job_id)
        assert (stored.status, stored.error_type) == (JobStatus.FAILED, ABANDONED)
        assert stored.error_message is not None and reason in stored.error_message
    assert _stored(db_engine, resumable.id).status is JobStatus.RUNNING
    assert _stored(db_engine, live.id).status is JobStatus.RUNNING
    assert _stored(db_engine, waiting.id).status is JobStatus.QUEUED  # queued is never reaped


def test_fail_stale_leaves_worker_jobs_to_worker_recovery(db_engine, worker_a):
    """The CLI's per-topic sweep must not fail a worker job waiting to be resumed, whether
    its worker died or released it on shutdown; it still reaps the CLI's own dead jobs."""
    with Session(db_engine) as setup:
        _queue(setup, "died")
        _queue(setup, "released")
        cli_jobs = JobRepository(setup)
        cli = cli_jobs.create(_topic(setup, "cli").id)
        cli_jobs.start(cli)
        setup.commit()
        _detach(setup, cli)
    jobs_a = JobRepository(worker_a)
    died, released = jobs_a.claim_next(A), jobs_a.claim_next(A)
    assert died is not None and released is not None
    jobs_a.release(released)
    worker_a.commit()
    died_id, released_id = died.id, released.id
    _expire(db_engine, died_id)
    _expire(db_engine, cli.id)

    with Session(db_engine) as cli_session:
        reaped = {j.id for j in JobRepository(cli_session).fail_stale()}
        cli_session.commit()
    assert reaped == {cli.id}
    for job_id in (died_id, released_id):
        assert _stored(db_engine, job_id).status is JobStatus.RUNNING

    with Session(db_engine) as cli_session:  # the topic stays blocked, visibly
        topic_id = _stored(db_engine, died_id).topic_id
        with pytest.raises(ActiveJobExists):
            JobRepository(cli_session).create(topic_id)


def test_fail_stale_can_reap_worker_jobs_when_resume_is_off(db_engine, worker_a, worker_b):
    with Session(db_engine) as api:
        _queue(api)
    job = JobRepository(worker_a).claim_next(A)
    assert job is not None
    worker_a.commit()
    _expire(db_engine, job.id)

    reaped = [j.id for j in JobRepository(worker_b).fail_stale(include_worker_jobs=True)]
    worker_b.commit()  # a bound session can reap: the reap is not fenced
    assert reaped == [job.id]
    assert _stored(db_engine, job.id).error_type == ABANDONED


# ----------------------------------------------------------------------------- release
def test_release_hands_the_job_back_at_once_without_using_an_attempt(db_engine, worker_a, worker_b):
    with Session(db_engine) as api:
        _queue(api)
    jobs_a = JobRepository(worker_a)
    job = jobs_a.claim_next(A)
    assert job is not None
    jobs_a.advance_stage(job, JobStage.RANK, checkpoint={"rank": {"selected": []}})
    jobs_a.release(job)
    worker_a.commit()

    stored = _stored(db_engine, job.id)
    assert (stored.status, stored.attempts, stored.lease_owner) == (JobStatus.RUNNING, 0, A)
    resumed = JobRepository(worker_b).reclaim_expired(B, max_attempts=1)
    worker_b.commit()
    assert resumed is not None and resumed.id == job.id
    assert (resumed.attempts, resumed.stage, resumed.checkpoint) == (
        1,
        JobStage.RANK,
        {"rank": {"selected": []}},
    )


def test_only_the_lease_holder_can_release(db_engine, worker_a, worker_b):
    stale = _taken_over(db_engine, worker_a, worker_b)
    with pytest.raises(LeaseLost):  # its copy still names it, the row does not
        JobRepository(worker_a).release(stale)
    worker_a.rollback()
    with Session(db_engine) as api:
        job = api.get(Job, stale.id)
        assert job is not None
        with pytest.raises(InvalidJobTransition, match="only the worker holding the lease"):
            JobRepository(api).release(job)


def test_a_finished_job_cannot_be_released(db_engine, worker_a):
    with Session(db_engine) as api:
        _queue(api)
    jobs = JobRepository(worker_a)
    job = jobs.claim_next(A)
    assert job is not None
    jobs.complete(job)
    with pytest.raises(InvalidJobTransition, match="cannot release a complete job"):
        jobs.release(job)


# ------------------------------------------------------------------- migration 0005
def _cfg(url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def test_migration_0005_backfills_existing_jobs(tmp_path: Path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    cfg = _cfg(url)
    command.upgrade(cfg, "0004")
    engine = make_engine(url)
    started, never = uuid.uuid4(), uuid.uuid4()
    with engine.begin() as conn:
        for slug in ("a", "b"):
            conn.execute(
                text(
                    "INSERT INTO topics (slug, raw_query, expanded_queries, first_seen_at, "
                    f"build_count) VALUES ('{slug}', '{slug}', '[]', '2026-01-01', 0)"
                )
            )
        for topic_id, job_id, status, at in [
            (1, started, "complete", "'2026-01-01 10:00:00.000000'"),
            (2, never, "queued", "NULL"),
        ]:
            conn.execute(
                text(
                    "INSERT INTO jobs (id, topic_id, status, stage, progress, stage_detail, "
                    "checkpoint, cost_inr, started_at) VALUES "
                    f"('{job_id.hex}', {topic_id}, '{status}', 'search', 0, '{{}}', '{{}}', 0, "
                    f"{at})"
                )
            )
    before = utcnow()
    command.upgrade(cfg, "head")

    with Session(engine) as session:
        jobs = {j.id: j for j in session.query(Job)}
        assert _aware(jobs[started].created_at) == datetime(2026, 1, 1, 10, tzinfo=UTC)
        queued_at = _aware(jobs[never].created_at)
        assert queued_at is not None and queued_at >= before - timedelta(seconds=1)
        for job in jobs.values():
            assert (job.lease_owner, job.attempts) == (None, 0)
    engine.dispose()


def test_migration_0005_downgrade_keeps_job_rows(tmp_path: Path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    cfg = _cfg(url)
    command.upgrade(cfg, "head")
    engine = make_engine(url)
    with Session(engine) as session:
        bind_lease_owner(session, A)
        _queue(session)
        job = JobRepository(session).claim_next(A)
        assert job is not None
        session.commit()
        job_id = job.id

    command.downgrade(cfg, "0004")
    with engine.connect() as conn:
        row = conn.execute(text("SELECT status FROM jobs")).one()
        assert row.status == "running"  # the job survives; only its fencing state is gone
    command.upgrade(cfg, "head")
    with Session(engine) as session:
        restored = session.get(Job, job_id)
        assert restored is not None
        assert (restored.lease_owner, restored.attempts) == (None, 0)
    engine.dispose()


def test_migration_0005_downgrades_and_upgrades_cleanly(tmp_path: Path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    cfg = _cfg(url)
    command.upgrade(cfg, "head")
    engine = make_engine(url)
    new = {"created_at", "lease_owner", "attempts"}
    assert new <= {c["name"] for c in inspect(engine).get_columns("jobs")}

    command.downgrade(cfg, "0004")
    assert not new & {c["name"] for c in inspect(engine).get_columns("jobs")}
    indexes = {i["name"] for i in inspect(engine).get_indexes("jobs")}
    assert "ix_jobs_status_created_at" not in indexes

    command.upgrade(cfg, "head")
    assert new <= {c["name"] for c in inspect(engine).get_columns("jobs")}
    engine.dispose()


def test_attempts_cannot_be_negative(db_session: Session):
    job = db_session.get(Job, _queue(db_session).id)
    assert job is not None
    job.attempts = -1
    with pytest.raises(Exception, match="CHECK constraint failed"):
        db_session.commit()


# ------------------------------------------------------------------------ journal mode
def test_file_databases_keep_the_rollback_journal_so_byte_copies_are_complete(
    db_engine: Engine,
):
    """Not WAL: the evaluation harness copies database files byte for byte, and under WAL
    recent commits sit in a side file that such a copy would silently miss."""
    with db_engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA journal_mode").scalar() == "delete"
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
