"""The LLM client against a scripted fake provider. Nothing here reaches a network."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import random
from collections.abc import Callable
from pathlib import Path

import pytest

from app.extraction.schemas import ExtractionOutput
from app.llm.client import MAX_ATTEMPTS, RETRY_AFTER_CAP_SECONDS, LLMClient
from app.llm.ledger import BudgetPolicy, InMemoryLedger
from app.llm.pricing import UnknownModelPrice
from app.llm.types import (
    BudgetExhausted,
    FatalProviderError,
    LLMRequest,
    ProviderError,
    ProviderReply,
    TokenUsage,
    TransportExhausted,
    UnusableReply,
)

GOOD = (Path(__file__).parent / "fixtures" / "llm" / "good.json").read_text()
USAGE = TokenUsage(input_tokens=1200, output_tokens=800)
REQUEST = LLMRequest(
    purpose="extract",
    prompt_version="extract_v1",
    model="claude-haiku-5-5",
    system="Extract.",
    user="Title and abstract",
    schema={"type": "object"},
    max_tokens=8192,
    effort="low",
    paper_id="2401.00001",
)
Script = ProviderReply | ProviderError | BaseException


def reply(text: str = GOOD, stop_reason: str = "end_turn") -> ProviderReply:
    return ProviderReply(text=text, stop_reason=stop_reason, usage=USAGE)


def rate_limited(retry_after: float | None = 2.0) -> ProviderError:
    return ProviderError(
        "rate_limited",
        "429",
        retryable=retry_after is not None,
        http_status=429,
        retry_after=retry_after,
    )


def overloaded() -> ProviderError:
    return ProviderError("overloaded", "529", retryable=True, http_status=529)


class FakeProvider:
    name = "fake"

    def __init__(self, script: list[Script], *, gate: asyncio.Event | None = None) -> None:
        self.script = list(script)
        self.sent = 0
        self.active = 0
        self.peak = 0
        self.gate = gate

    def ledger_model(self, model: str) -> str:
        return model

    async def send(self, request: LLMRequest) -> ProviderReply:
        self.sent += 1
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            if self.gate is not None:
                await self.gate.wait()
            step = self.script.pop(0) if len(self.script) > 1 else self.script[0]
            if isinstance(step, BaseException):
                raise step
            return step
        finally:
            self.active -= 1


class Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def build(
    script: list[Script],
    *,
    max_requests: int = 60,
    concurrency: int = 5,
    gate: asyncio.Event | None = None,
) -> tuple[LLMClient, FakeProvider, InMemoryLedger, Clock]:
    provider = FakeProvider(script, gate=gate)
    ledger = InMemoryLedger(
        BudgetPolicy(max_requests=max_requests, max_cost_inr=25.0, usd_to_inr=80.0)
    )
    clock = Clock()
    client = LLMClient(
        provider,
        ledger,
        concurrency=concurrency,
        clock=clock.time,
        sleep=clock.sleep,
        rng=random.Random(0),
    )
    return client, provider, ledger, clock


def statuses(ledger: InMemoryLedger) -> list[str]:
    return [e.outcome.status if e.outcome else "in_flight" for e in ledger.entries]


parse: Callable[[str], ExtractionOutput] = ExtractionOutput.model_validate_json


async def test_a_good_reply_is_parsed_and_recorded_once_with_its_cost():
    client, provider, ledger, _ = build([reply()])
    completion = await client.complete_json(REQUEST, parse)

    assert completion.value.method_name == "SparseRAG"
    assert (completion.attempts, completion.model) == (1, "claude-haiku-5-5")
    assert completion.cost_usd == pytest.approx((1200 * 0.10 + 800 * 0.50) / 1e6)
    assert statuses(ledger) == ["ok"]
    outcome = ledger.entries[0].outcome
    assert outcome is not None and outcome.usage == USAGE
    assert outcome.cost_usd == completion.cost_usd
    assert ledger.entries[0].reservation.info.attempt == 1


async def test_every_attempt_records_the_calls_subject_key():
    """CC7: a call that is not about one paper is recorded with its subject (the request's
    `fixture_key`); a paper call has none."""
    subject = dataclasses.replace(REQUEST, paper_id=None, fixture_key="lesson:rag/1.1")
    client, _, ledger, _ = build([overloaded(), reply()])
    await client.complete_json(subject, parse)
    assert [e.reservation.info.subject_key for e in ledger.entries] == ["lesson:rag/1.1"] * 2

    client, _, ledger, _ = build([reply()])
    await client.complete_json(REQUEST, parse)
    assert ledger.entries[0].reservation.info.subject_key is None


async def test_a_429_with_retry_after_is_retried_no_sooner_than_asked():
    client, provider, ledger, clock = build([rate_limited(retry_after=7.5), reply()])
    completion = await client.complete_json(REQUEST, parse)

    assert completion.attempts == 2 and provider.sent == 2
    assert statuses(ledger) == ["rate_limited", "ok"]
    assert [e.reservation.info.attempt for e in ledger.entries] == [1, 2]
    assert clock.sleeps == [7.5]  # backoff (1 s + jitter) is shorter, so retry-after wins


async def test_backoff_doubles_with_jitter_between_attempts():
    client, _, ledger, clock = build([overloaded(), overloaded(), overloaded(), reply()])
    await client.complete_json(REQUEST, parse)

    assert statuses(ledger) == ["overloaded"] * 3 + ["ok"]
    for slept, base in zip(clock.sleeps, (1.0, 2.0, 4.0), strict=True):
        assert base <= slept < base + 1.0


async def test_four_transport_failures_exhaust_the_call_and_record_four_requests():
    client, provider, ledger, clock = build([overloaded()])
    with pytest.raises(TransportExhausted) as caught:
        await client.complete_json(REQUEST, parse)

    assert caught.value.attempts == MAX_ATTEMPTS == provider.sent
    assert statuses(ledger) == ["overloaded"] * MAX_ATTEMPTS
    assert len(clock.sleeps) == MAX_ATTEMPTS - 1  # no pointless sleep after the last


@pytest.mark.parametrize(
    "error",
    [
        ProviderError("client_error", "401", retryable=False, http_status=401),
        ProviderError("client_error", "402", retryable=False, http_status=402),
        rate_limited(retry_after=None),  # a spend cap: retrying keeps failing
    ],
)
async def test_a_fatal_error_stops_after_one_request(error: ProviderError):
    client, provider, ledger, clock = build([error, reply()])
    with pytest.raises(FatalProviderError) as caught:
        await client.complete_json(REQUEST, parse)

    assert caught.value.cause is error
    assert provider.sent == 1 and clock.sleeps == []
    assert statuses(ledger) == [error.status]


async def test_a_retry_after_beyond_the_cap_ends_the_call_without_retrying_early():
    client, provider, ledger, clock = build(
        [rate_limited(retry_after=RETRY_AFTER_CAP_SECONDS + 1), reply()]
    )
    with pytest.raises(TransportExhausted):
        await client.complete_json(REQUEST, parse)
    assert provider.sent == 1 and clock.sleeps == []


async def test_the_budget_runs_out_mid_retries_and_nothing_more_is_sent():
    client, provider, ledger, _ = build([overloaded()], max_requests=2)
    with pytest.raises(BudgetExhausted):
        await client.complete_json(REQUEST, parse)
    assert provider.sent == 2
    assert statuses(ledger) == ["overloaded", "overloaded"]


async def test_an_exhausted_budget_sends_nothing():
    client, provider, ledger, _ = build([reply()], max_requests=1)
    await client.complete_json(REQUEST, parse)
    with pytest.raises(BudgetExhausted):
        await client.complete_json(REQUEST, parse)
    assert provider.sent == 1


async def test_an_unpriced_model_raises_before_anything_is_reserved():
    client, provider, ledger, _ = build([reply()])
    request = LLMRequest(**{**REQUEST.__dict__, "model": "claude-unknown"})
    with pytest.raises(UnknownModelPrice):
        await client.complete_json(request, parse)
    assert provider.sent == 0 and ledger.entries == []


@pytest.mark.parametrize(
    ("script", "status"),
    [
        (reply(text="{not json"), "invalid_output"),
        (reply(text=json.dumps({**json.loads(GOOD), "extra": 1})), "invalid_output"),
        (reply(stop_reason="max_tokens"), "truncated"),
        (reply(stop_reason="refusal"), "refused"),
    ],
)
async def test_an_unusable_answer_is_recorded_as_such_and_not_retried(
    script: ProviderReply, status: str
):
    client, provider, ledger, _ = build([script, reply()])
    with pytest.raises(UnusableReply) as caught:
        await client.complete_json(REQUEST, parse)

    assert caught.value.status == status and caught.value.text == script.text
    assert provider.sent == 1
    assert statuses(ledger) == [status]
    outcome = ledger.entries[0].outcome
    assert outcome is not None and outcome.usage == USAGE  # tokens were still spent
    assert outcome.cost_usd is not None and outcome.cost_usd > 0
    # The caller gets the same usage and cost, to account for what the bad answer cost.
    assert caught.value.usage == USAGE and caught.value.cost_usd == outcome.cost_usd


async def test_an_unexpected_exception_is_settled_and_propagates():
    client, _, ledger, _ = build([RuntimeError("boom")])
    with pytest.raises(RuntimeError, match="boom"):
        await client.complete_json(REQUEST, parse)
    assert statuses(ledger) == ["client_error"]
    assert ledger.in_flight == 0


async def test_cancellation_mid_send_never_leaves_a_request_in_flight():
    gate = asyncio.Event()
    client, _, ledger, _ = build([reply()], gate=gate)
    task = asyncio.create_task(client.complete_json(REQUEST, parse))
    await asyncio.sleep(0)
    assert ledger.in_flight == 1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert ledger.in_flight == 0 and statuses(ledger) == ["client_error"]


async def test_concurrent_sends_never_exceed_the_limit():
    gate = asyncio.Event()
    client, provider, ledger, _ = build([reply()], concurrency=5, gate=gate)
    tasks = [asyncio.create_task(client.complete_json(REQUEST, parse)) for _ in range(12)]
    for _ in range(5):
        await asyncio.sleep(0)
    assert provider.active == 5
    gate.set()
    await asyncio.gather(*tasks)
    assert provider.peak == 5 and provider.sent == 12


async def test_concurrent_calls_cannot_overshoot_the_request_cap():
    gate = asyncio.Event()
    client, provider, ledger, _ = build([reply()], max_requests=3, concurrency=5, gate=gate)
    tasks = [asyncio.create_task(client.complete_json(REQUEST, parse)) for _ in range(5)]
    for _ in range(5):
        await asyncio.sleep(0)
    gate.set()
    results = await asyncio.gather(*tasks, return_exceptions=True)

    assert sum(isinstance(r, BudgetExhausted) for r in results) == 2
    assert len(ledger.entries) == 3 == provider.sent


async def test_a_call_waiting_to_retry_holds_no_concurrency_slot():
    """With one slot, a call sleeping out its backoff must not block another call."""
    order: list[str] = []
    release = asyncio.Event()

    async def slow_sleep(seconds: float) -> None:
        order.append("sleeping")
        await release.wait()

    provider = FakeProvider([overloaded(), reply(), reply()])
    ledger = InMemoryLedger(BudgetPolicy(max_requests=60, max_cost_inr=25.0, usd_to_inr=80.0))
    client = LLMClient(provider, ledger, concurrency=1, sleep=slow_sleep, rng=random.Random(0))

    first = asyncio.create_task(client.complete_json(REQUEST, parse))
    while "sleeping" not in order:
        await asyncio.sleep(0)
    second = await client.complete_json(REQUEST, parse)  # would hang if the slot were held
    order.append("second done")
    release.set()
    await first
    assert second.attempts == 1 and order == ["sleeping", "second done"]


def test_concurrency_must_be_positive():
    with pytest.raises(ValueError):
        LLMClient(FakeProvider([reply()]), InMemoryLedger(BudgetPolicy(1, 1.0, 1.0)), concurrency=0)
