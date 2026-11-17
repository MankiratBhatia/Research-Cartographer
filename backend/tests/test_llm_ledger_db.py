"""The database request ledger: atomic reservation, settling and budget across sessions."""

from __future__ import annotations

import asyncio
import dataclasses
import random
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.llm.client import LLMClient
from app.llm.ledger import BudgetPolicy
from app.llm.types import AttemptInfo, AttemptOutcome, BudgetExhausted, TokenUsage
from app.pipeline.llm_ledger import DatabaseLedger
from app.storage.models import Job, JobStatus, LLMCall, LLMCallStatus
from app.storage.repositories import (
    JobAbandoned,
    JobRepository,
    LeaseExpired,
    LLMCallRepository,
    TopicRepository,
    utcnow,
)
from tests.test_extractor import GOOD
from tests.test_llm_client import REQUEST, FakeProvider, reply

INFO = AttemptInfo("extract", "claude-haiku-5-5", "extract_v1", None, 1)
USAGE = TokenUsage(input_tokens=1000, output_tokens=500, cache_read_tokens=200)


def policy(max_requests: int = 60, max_cost_inr: float = 25.0) -> BudgetPolicy:
    return BudgetPolicy(max_requests=max_requests, max_cost_inr=max_cost_inr, usd_to_inr=80.0)


def running_job(session: Session) -> Job:
    topic, _ = TopicRepository(session).get_or_create("rag", "RAG")
    jobs = JobRepository(session)
    job = jobs.create(topic.id)
    jobs.start(job)
    session.commit()
    return job


def rows(engine: Engine) -> list[LLMCall]:
    with Session(engine, expire_on_commit=False) as other:
        return list(other.scalars(select(LLMCall).order_by(LLMCall.id)))


def aware(value: datetime | None) -> datetime | None:
    return None if value is None else value.replace(tzinfo=value.tzinfo or UTC)


def test_a_reservation_is_committed_in_flight_before_it_returns(db_engine: Engine):
    with Session(db_engine) as session:
        job = running_job(session)
        job.lease_expires_at = utcnow() + timedelta(seconds=5)
        session.commit()
        reservation = DatabaseLedger(session, job, policy()).reserve(INFO, 0.01)
        job_id = job.id

        stored = rows(db_engine)  # another session: only committed rows are visible
        assert [(r.id, r.status, r.job_id) for r in stored] == [
            (reservation.id, LLMCallStatus.IN_FLIGHT, job_id)
        ]
        assert (stored[0].purpose, stored[0].attempt, stored[0].cost_usd) == ("extract", 1, None)
        with Session(db_engine) as other:
            lease = aware(other.get(Job, job_id).lease_expires_at)  # type: ignore[union-attr]
        assert lease is not None and lease > utcnow() + timedelta(minutes=19)  # renewed


def test_settling_an_answer_records_tokens_and_both_costs(db_engine: Engine):
    with Session(db_engine) as session:
        ledger = DatabaseLedger(session, running_job(session), policy())
        reservation = ledger.reserve(INFO, 0.01)
        ledger.settle(
            reservation, AttemptOutcome("ok", 840, usage=USAGE, cost_usd=0.0004, error=None)
        )

    (row,) = rows(db_engine)
    assert row.status is LLMCallStatus.OK and row.latency_ms == 840
    assert (row.input_tokens, row.output_tokens) == (1200, 500)  # all prompt tokens
    assert row.cost_usd == pytest.approx(0.0004) and row.cost_inr == pytest.approx(0.032)


def test_settling_an_error_leaves_usage_unknown(db_engine: Engine):
    with Session(db_engine) as session:
        ledger = DatabaseLedger(session, running_job(session), policy())
        reservation = ledger.reserve(INFO, 0.01)
        ledger.settle(reservation, AttemptOutcome("timeout", 60_000, error="timed out"))

    (row,) = rows(db_engine)
    assert row.status is LLMCallStatus.TIMEOUT and row.error == "timed out"
    assert (row.input_tokens, row.output_tokens, row.cost_usd, row.cost_inr) == (None,) * 4


def test_a_reaped_job_cannot_reserve_and_nothing_is_written(db_engine: Engine):
    with Session(db_engine) as session:
        job = running_job(session)
        ledger = DatabaseLedger(session, job, policy())
        with Session(db_engine) as reaper:
            stale = reaper.get(Job, job.id)
            assert stale is not None
            stale.lease_expires_at = utcnow() - timedelta(minutes=5)
            assert JobRepository(reaper).fail_stale() == [stale]
            reaper.commit()

        with pytest.raises(JobAbandoned, match="is failed"):
            ledger.reserve(INFO, 0.01)
    assert rows(db_engine) == []


def test_a_lapsed_lease_cannot_reserve_even_before_it_is_reaped(db_engine: Engine):
    with Session(db_engine) as session:
        job = running_job(session)
        job.lease_expires_at = utcnow() - timedelta(seconds=1)
        session.commit()
        with pytest.raises(LeaseExpired):
            DatabaseLedger(session, job, policy()).reserve(INFO, 0.01)
        session.refresh(job)
        assert job.status is JobStatus.RUNNING
    assert rows(db_engine) == []


def test_the_request_cap_counts_requests_written_by_another_session(db_engine: Engine):
    with Session(db_engine) as session:
        job = running_job(session)
        ledger = DatabaseLedger(session, job, policy(max_requests=3))
        with Session(db_engine) as overlapping:  # e.g. a second worker on the same job
            calls = LLMCallRepository(overlapping)
            for _ in range(2):
                calls.open_request(purpose="extract", model="m", prompt_version="v", job_id=job.id)
            overlapping.commit()

        ledger.reserve(INFO, 0.0)  # the third request fits
        with pytest.raises(BudgetExhausted, match="3 of 3"):
            ledger.reserve(INFO, 0.0)
    assert len(rows(db_engine)) == 3


def test_unknown_cost_rows_from_elsewhere_count_at_the_current_worst_case(db_engine: Engine):
    # Cap: INR 1.0 at 80 INR/USD = USD 0.0125. One request of USD 0.005 fits alone.
    with Session(db_engine) as session:
        job = running_job(session)
        ledger = DatabaseLedger(session, job, policy(max_cost_inr=1.0))
        with Session(db_engine) as overlapping:
            LLMCallRepository(overlapping).open_request(
                purpose="extract", model="m", prompt_version="v", job_id=job.id
            )
            LLMCallRepository(overlapping).open_request(
                purpose="extract", model="m", prompt_version="v", job_id=job.id
            )
            overlapping.commit()
        with pytest.raises(BudgetExhausted, match="cost budget"):
            ledger.reserve(INFO, 0.005)  # 2 x 0.005 foreign + 0.005 = 0.015 > 0.0125
    assert len(rows(db_engine)) == 2


def test_own_requests_count_at_their_worst_case_until_their_cost_is_known(db_engine: Engine):
    with Session(db_engine) as session:
        ledger = DatabaseLedger(session, running_job(session), policy(max_cost_inr=1.0))
        first = ledger.reserve(INFO, 0.005)
        ledger.reserve(INFO, 0.005)
        with pytest.raises(BudgetExhausted):
            ledger.reserve(INFO, 0.005)  # 0.015 > 0.0125

        ledger.settle(first, AttemptOutcome("ok", 10, usage=USAGE, cost_usd=0.0001))
        ledger.reserve(INFO, 0.005)  # 0.0001 + 0.005 + 0.005 fits
    assert len(rows(db_engine)) == 3


def test_a_rejected_reservation_is_rolled_back_including_the_lease(db_engine: Engine):
    with Session(db_engine) as session:
        job = running_job(session)
        lease = utcnow() + timedelta(minutes=3)
        job.lease_expires_at = lease
        session.commit()
        ledger = DatabaseLedger(session, job, policy(max_requests=1))
        ledger.reserve(INFO, 0.0)
        with Session(db_engine) as other:
            renewed = aware(other.get(Job, job.id).lease_expires_at)  # type: ignore[union-attr]
        with pytest.raises(BudgetExhausted):
            ledger.reserve(INFO, 0.0)
        with Session(db_engine) as other:
            after = aware(other.get(Job, job.id).lease_expires_at)  # type: ignore[union-attr]
        assert after == renewed  # the failed attempt's renewal did not stick
    assert len(rows(db_engine)) == 1


async def test_through_the_client_a_cancelled_request_is_settled_in_the_database(
    db_engine: Engine,
):
    gate = asyncio.Event()
    with Session(db_engine) as session:
        ledger = DatabaseLedger(session, running_job(session), policy())
        client = LLMClient(
            FakeProvider([reply(GOOD)], gate=gate), ledger, concurrency=1, rng=random.Random(0)
        )
        request = dataclasses.replace(REQUEST, paper_id=None)  # no paper rows in this DB
        task = asyncio.create_task(client.complete_json(request, str))
        for _ in range(3):
            await asyncio.sleep(0)
        assert [r.status for r in rows(db_engine)] == [LLMCallStatus.IN_FLIGHT]
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    (row,) = rows(db_engine)
    assert row.status is LLMCallStatus.CLIENT_ERROR and "CancelledError" in (row.error or "")


# ------------------------------------------------------- Phase 7: one budget per stage
LABEL = AttemptInfo("label", "claude-haiku-5-5", "label_v1", None, 1)


def test_a_scoped_ledger_counts_only_its_own_purposes(db_engine: Engine):
    """One worker job runs both LLM stages: the landscape's budget is not used up by the
    extraction requests the same job made before it."""
    with Session(db_engine) as session:
        job = running_job(session)
        extraction = DatabaseLedger(session, job, policy(max_requests=2), purposes={"extract"})
        extraction.reserve(INFO, 0.0)
        extraction.reserve(INFO, 0.0)
        with pytest.raises(BudgetExhausted, match="2 of 2"):
            extraction.reserve(INFO, 0.0)

        landscape = DatabaseLedger(
            session, job, policy(max_requests=2), purposes={"label", "overview"}
        )
        landscape.reserve(LABEL, 0.0)
        landscape.reserve(LABEL, 0.0)
        with pytest.raises(BudgetExhausted, match="2 of 2"):
            landscape.reserve(LABEL, 0.0)

        calls = LLMCallRepository(session)
        assert calls.usage_for_job(job.id).requests == 4
        assert calls.usage_for_job(job.id, purposes={"extract"}).requests == 2
        assert calls.usage_for_job(job.id, purposes={"label", "overview"}).requests == 2


def test_an_unscoped_ledger_still_counts_every_request_of_the_job(db_engine: Engine):
    with Session(db_engine) as session:
        job = running_job(session)
        DatabaseLedger(session, job, policy(), purposes={"label"}).reserve(LABEL, 0.0)
        ledger = DatabaseLedger(session, job, policy(max_requests=2))
        ledger.reserve(INFO, 0.0)
        with pytest.raises(BudgetExhausted, match="2 of 2"):
            ledger.reserve(INFO, 0.0)


def test_a_scoped_ledger_refuses_a_purpose_it_would_not_count(db_engine: Engine):
    with Session(db_engine) as session:
        job = running_job(session)
        ledger = DatabaseLedger(session, job, policy(), purposes={"extract"})
        with pytest.raises(ValueError, match="outside this ledger's scope"):
            ledger.reserve(LABEL, 0.0)
        with pytest.raises(ValueError, match="at least one purpose"):
            DatabaseLedger(session, job, policy(), purposes=set())
        with pytest.raises(ValueError, match="at least one purpose"):
            LLMCallRepository(session).usage_for_job(job.id, purposes=())
    assert rows(db_engine) == []
