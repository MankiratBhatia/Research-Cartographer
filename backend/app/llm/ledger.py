"""The request ledger interface and the per-job budget (decisions D3, C6 and C7).

Every provider request reserves a slot before it is sent and is settled once afterwards.
`reserve` is synchronous and must not await between checking the budget and recording
the reservation: concurrent requests in one event loop then cannot both take the last
slot. The database-backed ledger lives in `app.pipeline` (Stage D), because this layer
may not import storage; `InMemoryLedger` serves tests and offline use.

Dependency rule: may import only `app.llm.*` and `app.config`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.config import Settings
from app.llm.types import AttemptInfo, AttemptOutcome, BudgetExhausted, LLMConfigError


@dataclass(frozen=True)
class Reservation:
    id: int
    info: AttemptInfo
    worst_case_usd: float


@dataclass(frozen=True)
class SpendSoFar:
    """A job's requests so far. `committed_usd` is the conservative total: known costs,
    plus the worst case of every request still in flight or settled with unknown cost."""

    requests: int
    committed_usd: float


@dataclass(frozen=True)
class BudgetPolicy:
    max_requests: int
    max_cost_inr: float
    usd_to_inr: float

    def __post_init__(self) -> None:
        if self.max_requests < 1:
            raise ValueError("max_requests must be at least 1")
        if self.max_cost_inr < 0:
            raise ValueError("max_cost_inr cannot be negative")
        if self.usd_to_inr <= 0:
            raise ValueError("usd_to_inr must be positive")

    @classmethod
    def from_settings(cls, settings: Settings) -> BudgetPolicy:
        if settings.usd_to_inr is None:
            raise LLMConfigError(
                "USD_TO_INR is not set; the per-job cost cap is in INR and needs a rate"
            )
        return cls(
            max_requests=settings.max_llm_requests_per_job,
            max_cost_inr=settings.max_cost_inr_per_job,
            usd_to_inr=settings.usd_to_inr,
        )

    def to_inr(self, usd: float) -> float:
        return usd * self.usd_to_inr

    def admit(self, spent: SpendSoFar, worst_case_usd: float) -> None:
        """Raise `BudgetExhausted` unless one more request fits, even at its worst case."""
        if spent.requests >= self.max_requests:
            raise BudgetExhausted(
                f"request budget used: {spent.requests} of {self.max_requests} requests"
            )
        projected_inr = self.to_inr(spent.committed_usd + worst_case_usd)
        if projected_inr > self.max_cost_inr:
            raise BudgetExhausted(
                f"cost budget: committing another request could reach INR "
                f"{projected_inr:.2f}, over the cap of INR {self.max_cost_inr:.2f}"
            )


class RequestLedger(Protocol):
    def reserve(self, info: AttemptInfo, worst_case_usd: float) -> Reservation:
        """Record a request as in flight, or raise `BudgetExhausted`. Must not await."""
        ...

    def settle(self, reservation: Reservation, outcome: AttemptOutcome) -> None:
        """Record how the request ended. Each reservation is settled exactly once."""
        ...


@dataclass
class LedgerEntry:
    reservation: Reservation
    outcome: AttemptOutcome | None = None  # None while in flight


class InMemoryLedger:
    """A `RequestLedger` for one job, kept in memory."""

    def __init__(self, policy: BudgetPolicy) -> None:
        self.policy = policy
        self.entries: list[LedgerEntry] = []

    def spent(self) -> SpendSoFar:
        committed = 0.0
        for entry in self.entries:
            known = entry.outcome.cost_usd if entry.outcome is not None else None
            committed += known if known is not None else entry.reservation.worst_case_usd
        return SpendSoFar(requests=len(self.entries), committed_usd=committed)

    def reserve(self, info: AttemptInfo, worst_case_usd: float) -> Reservation:
        self.policy.admit(self.spent(), worst_case_usd)
        reservation = Reservation(len(self.entries), info, worst_case_usd)
        self.entries.append(LedgerEntry(reservation))
        return reservation

    def settle(self, reservation: Reservation, outcome: AttemptOutcome) -> None:
        entry = self.entries[reservation.id]
        if entry.outcome is not None:
            raise ValueError(f"request {reservation.id} is already settled")
        if (outcome.usage is None) != (outcome.cost_usd is None):
            raise ValueError("usage and cost are known together or not at all")
        entry.outcome = outcome

    @property
    def in_flight(self) -> int:
        return sum(entry.outcome is None for entry in self.entries)
