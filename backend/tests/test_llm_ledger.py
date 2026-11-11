from __future__ import annotations

from typing import get_args

import pytest

from app.config import Settings
from app.llm.ledger import BudgetPolicy, InMemoryLedger, SpendSoFar
from app.llm.types import (
    AttemptInfo,
    AttemptOutcome,
    BudgetExhausted,
    CallStatus,
    LLMConfigError,
    SettledStatus,
    TokenUsage,
)
from app.storage.models import LLMCallStatus

INFO = AttemptInfo("extract", "claude-haiku-5-5", "extract_v1", "2401.00001", 1)
USAGE = TokenUsage(input_tokens=10, output_tokens=10)


def policy(max_requests: int = 60, max_cost_inr: float = 25.0) -> BudgetPolicy:
    return BudgetPolicy(max_requests=max_requests, max_cost_inr=max_cost_inr, usd_to_inr=80.0)


def test_statuses_match_the_storage_enum():
    assert set(get_args(CallStatus)) == {member.value for member in LLMCallStatus}
    assert set(get_args(SettledStatus)) == set(get_args(CallStatus)) - {"in_flight"}


def test_the_request_cap_counts_every_reservation():
    ledger = InMemoryLedger(policy(max_requests=3))
    for _ in range(3):
        ledger.reserve(INFO, 0.0)
    with pytest.raises(BudgetExhausted, match="3 of 3"):
        ledger.reserve(INFO, 0.0)
    assert len(ledger.entries) == 3


def test_the_cost_cap_counts_in_flight_and_unknown_costs_at_their_worst_case():
    ledger = InMemoryLedger(policy(max_cost_inr=10.0))  # 0.125 USD at 80 INR/USD
    flying = ledger.reserve(INFO, 0.05)
    failed = ledger.reserve(INFO, 0.05)
    ledger.settle(failed, AttemptOutcome("timeout", 1000))  # cost unknown -> worst case
    assert ledger.spent() == SpendSoFar(requests=2, committed_usd=pytest.approx(0.10))
    with pytest.raises(BudgetExhausted, match="cost budget"):
        ledger.reserve(INFO, 0.05)  # 0.15 USD = 12 INR > 10
    ledger.settle(flying, AttemptOutcome("ok", 900, usage=USAGE, cost_usd=0.001))
    ledger.reserve(INFO, 0.05)  # 0.001 + 0.05 + 0.05 = 0.101 USD fits


def test_a_reservation_settles_once_and_usage_comes_with_cost():
    ledger = InMemoryLedger(policy())
    reservation = ledger.reserve(INFO, 0.01)
    with pytest.raises(ValueError, match="together"):
        ledger.settle(reservation, AttemptOutcome("ok", 1, usage=USAGE))
    ledger.settle(reservation, AttemptOutcome("ok", 1, usage=USAGE, cost_usd=0.0))
    with pytest.raises(ValueError, match="already settled"):
        ledger.settle(reservation, AttemptOutcome("ok", 1, usage=USAGE, cost_usd=0.0))


def test_policy_from_settings_needs_an_exchange_rate():
    with pytest.raises(LLMConfigError, match="USD_TO_INR"):
        BudgetPolicy.from_settings(Settings(_env_file=None))
    built = BudgetPolicy.from_settings(Settings(_env_file=None, usd_to_inr=84.0))
    assert built == BudgetPolicy(max_requests=60, max_cost_inr=25.0, usd_to_inr=84.0)
