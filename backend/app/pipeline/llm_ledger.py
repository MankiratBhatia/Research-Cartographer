"""The request ledger on the database: one `llm_calls` row per provider request (D3, D6).

`reserve` runs as one transaction with no await inside it:

1. `JobRepository.hold` locks the job's row, and only while the job is `running` with an
   unexpired lease (otherwise `JobAbandoned` / `LeaseExpired`, and nothing is reserved);
2. the job's requests and known cost are read while the lock is held;
3. `BudgetPolicy.admit` checks one more request fits, even at its worst case;
4. the `in_flight` row is inserted and the transaction committed, before anything is sent.

Every reservation for a job is serialised by the row lock (the database write lock on
SQLite), so the request cap holds for a job even if another process writes requests for
it. Requests that another process reserved and whose cost is still unknown count at the
current request's worst case, since their own worst case is not stored.

`settle` records how the request ended and commits. It does not check the job: a request
that was sent is a fact worth recording even if the job was reaped meanwhile.

Every write is committed at once, so the session never carries a pending write across an
await; this shares the pipeline's session safely (D-7).

Scope (Phase 7). One worker job runs both LLM stages, and each keeps its own budget: given
`purposes`, the ledger counts and admits only the job's requests with those purposes, so the
extraction stage cannot use up the landscape stage's requests (and vice versa). A CLI job
holds one stage's requests only, so its scoped count equals the job's count.
"""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy.orm import Session

from app.llm.ledger import BudgetPolicy, Reservation, SpendSoFar
from app.llm.types import AttemptInfo, AttemptOutcome
from app.storage.models import Job, LLMCall, LLMCallStatus
from app.storage.repositories import JobRepository, LLMCallRepository, ReportedUsage


class DatabaseLedger:
    def __init__(
        self,
        session: Session,
        job: Job,
        policy: BudgetPolicy,
        *,
        purposes: Collection[str] | None = None,
    ) -> None:
        self._s = session
        self._purposes = frozenset(purposes) if purposes is not None else None
        if self._purposes is not None and not self._purposes:
            raise ValueError("purposes, when given, must name at least one purpose")
        self._job = job
        self._job_id = job.id
        self._policy = policy
        self._jobs = JobRepository(session)
        self._calls = LLMCallRepository(session)
        self._open: dict[int, LLMCall] = {}
        # Requests reserved here whose cost is not known (yet): their own worst case.
        self._unknown: dict[int, float] = {}

    def reserve(self, info: AttemptInfo, worst_case_usd: float) -> Reservation:
        if self._purposes is not None and info.purpose not in self._purposes:
            # It would be sent but never counted against this (or any) stage's budget.
            raise ValueError(
                f"purpose {info.purpose!r} is outside this ledger's scope {sorted(self._purposes)}"
            )
        try:
            self._jobs.hold(self._job)
            usage = self._calls.usage_for_job(self._job_id, purposes=self._purposes)
            foreign_unknown = max(0, usage.unknown_cost - len(self._unknown))
            committed = (
                usage.cost_usd + sum(self._unknown.values()) + foreign_unknown * worst_case_usd
            )
            self._policy.admit(SpendSoFar(usage.requests, committed), worst_case_usd)
            call = self._calls.open_request(
                purpose=info.purpose,
                model=info.model,
                prompt_version=info.prompt_version,
                job_id=self._job_id,
                paper_id=info.paper_id,
                subject_key=info.subject_key,
                attempt=info.attempt,
            )
            call_id = call.id
            self._s.commit()
        except BaseException:
            self._s.rollback()
            raise
        self._open[call_id] = call
        self._unknown[call_id] = worst_case_usd
        return Reservation(call_id, info, worst_case_usd)

    def settle(self, reservation: Reservation, outcome: AttemptOutcome) -> None:
        call = self._open.pop(reservation.id)
        if outcome.latency_ms is None:
            raise ValueError("the client measures latency for every request it sends")
        usage: ReportedUsage | None = None
        if outcome.usage is not None:
            if outcome.cost_usd is None:
                raise ValueError("an answered request must carry its cost")
            usage = ReportedUsage(
                input_tokens=outcome.usage.prompt_tokens,
                output_tokens=outcome.usage.output_tokens,
                cost_usd=outcome.cost_usd,
                cost_inr=self._policy.to_inr(outcome.cost_usd),
            )
        try:
            self._calls.settle(
                call,
                LLMCallStatus(outcome.status),
                latency_ms=outcome.latency_ms,
                usage=usage,
                error=outcome.error,
            )
            self._s.commit()
        except BaseException:
            self._s.rollback()
            raise
        if usage is not None:
            del self._unknown[reservation.id]
