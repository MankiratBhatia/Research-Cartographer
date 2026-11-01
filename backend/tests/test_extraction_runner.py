"""The extraction runner: bounded concurrency, stopping and accounting. Nothing is sent."""

from __future__ import annotations

import asyncio
import random

import pytest

from app.extraction.extractor import (
    ExtractionFailed,
    ExtractionResult,
    ExtractionUsage,
    Extractor,
    PaperText,
)
from app.extraction.runner import ExtractionRunner
from app.llm.client import LLMClient
from app.llm.ledger import BudgetPolicy, InMemoryLedger
from app.llm.prompts.registry import extraction_prompt
from app.llm.types import (
    BudgetExhausted,
    FatalProviderError,
    LLMRequest,
    ProviderError,
    ProviderReply,
    TransportExhausted,
)
from tests.test_extractor import GOOD, PAPER
from tests.test_llm_client import Clock, FakeProvider, overloaded, reply, statuses

MODEL = "claude-haiku-5-5"


def papers(count: int) -> list[PaperText]:
    return [PaperText(f"2401.{n:05d}", PAPER.title, PAPER.abstract) for n in range(count)]


def failed(paper_id: str) -> ExtractionFailed:
    return ExtractionFailed(paper_id, "refused", "no", ExtractionUsage(1, 0, 0, 0.0), MODEL)


class Collect:
    def __init__(self) -> None:
        self.results: list[ExtractionResult] = []

    def __call__(self, result: ExtractionResult) -> None:
        self.results.append(result)

    @property
    def ids(self) -> set[str]:
        return {r.paper_id for r in self.results}


class Stub:
    """An extractor that raises or returns what it is told to, per paper id."""

    def __init__(self, outcomes: dict[str, Exception] | None = None) -> None:
        self.outcomes = outcomes or {}
        self.seen: list[str] = []

    async def extract(self, paper: PaperText) -> ExtractionResult:
        self.seen.append(paper.paper_id)
        await asyncio.sleep(0)
        if paper.paper_id in self.outcomes:
            raise self.outcomes[paper.paper_id]
        return failed(paper.paper_id)


class Spy(FakeProvider):
    """Counts requests in flight at the provider and records the peak, and how many
    ledger slots were reserved at the same moment."""

    def __init__(
        self,
        script: list[ProviderReply | ProviderError | BaseException],
        ledger: InMemoryLedger,
        gate: asyncio.Event | None = None,
    ) -> None:
        super().__init__(script, gate=gate)
        self.ledger = ledger
        self.peak_reserved = 0

    async def send(self, request: LLMRequest) -> ProviderReply:
        self.sent += 1
        self.active += 1
        self.peak = max(self.peak, self.active)
        self.peak_reserved = max(self.peak_reserved, self.ledger.in_flight)
        try:
            await asyncio.sleep(0)  # while counted as active, let the other workers run
            if self.gate is not None:
                await self.gate.wait()
            step = self.script.pop(0) if len(self.script) > 1 else self.script[0]
            if isinstance(step, BaseException):
                raise step
            return step
        finally:
            self.active -= 1


def stack(
    script: list[ProviderReply | ProviderError | BaseException],
    *,
    runner_concurrency: int,
    client_concurrency: int = 20,
    max_requests: int = 60,
    gate: asyncio.Event | None = None,
) -> tuple[ExtractionRunner, Spy, InMemoryLedger]:
    ledger = InMemoryLedger(
        BudgetPolicy(max_requests=max_requests, max_cost_inr=1000.0, usd_to_inr=80.0)
    )
    provider = Spy(script, ledger, gate)
    clock = Clock()
    client = LLMClient(
        provider,
        ledger,
        concurrency=client_concurrency,
        clock=clock.time,
        sleep=clock.sleep,
        rng=random.Random(0),
    )
    extractor = Extractor(client, extraction_prompt(), model=MODEL, effort="low", max_tokens=8192)
    return ExtractionRunner(extractor, concurrency=runner_concurrency), provider, ledger


# ------------------------------------------------------------------------ concurrency
async def test_forty_papers_with_five_workers_never_have_more_than_five_in_flight():
    # The client would allow 20 at once: it is the runner that holds the line at 5, which
    # also keeps the ledger from reserving a slot for every paper before any can send.
    runner, provider, ledger = stack([reply(GOOD)], runner_concurrency=5)
    collected = Collect()
    summary = await runner.run(papers(40), collected)

    assert summary.delivered == 40 and not summary.stopped_early and summary.error is None
    assert provider.peak == 5 and provider.peak_reserved <= 5
    assert len(ledger.entries) == 40
    assert collected.ids == {p.paper_id for p in papers(40)}


async def test_fewer_papers_than_workers_start_only_as_many_workers():
    runner, provider, _ = stack([reply(GOOD)], runner_concurrency=5)
    summary = await runner.run(papers(2), Collect())
    assert summary.delivered == 2 and provider.peak == 2


async def test_no_papers_is_an_empty_summary():
    runner, provider, _ = stack([reply(GOOD)], runner_concurrency=5)
    summary = await runner.run([], Collect())
    assert (summary.delivered, summary.error, summary.stopped_early) == (0, None, False)
    assert provider.sent == 0


def test_concurrency_must_be_positive():
    with pytest.raises(ValueError):
        ExtractionRunner(Stub(), concurrency=0)


# ------------------------------------------------------------------------- the budget
async def test_a_budget_that_runs_out_stops_cleanly_with_partial_results():
    runner, provider, ledger = stack([reply(GOOD)], runner_concurrency=3, max_requests=7)
    collected = Collect()
    summary = await runner.run(papers(20), collected)

    assert summary.delivered == 7 and len(collected.results) == 7
    assert provider.sent == 7 and len(ledger.entries) == 7  # nothing sent past the cap
    assert summary.error is None and not summary.unfinished
    assert len(summary.skipped_budget) == 13 and summary.stopped_early
    assert set(summary.skipped_budget).isdisjoint(collected.ids)
    assert set(summary.skipped_budget) | collected.ids == {p.paper_id for p in papers(20)}
    assert ledger.in_flight == 0


async def test_a_paper_whose_repair_cannot_be_paid_for_is_skipped_not_failed():
    runner, provider, _ = stack([reply("{not json")], runner_concurrency=1, max_requests=1)
    collected = Collect()
    summary = await runner.run(papers(3), collected)

    assert collected.results == [] and summary.delivered == 0
    assert summary.skipped_budget == [p.paper_id for p in papers(3)]
    assert provider.sent == 1


# -------------------------------------------------------------- failures and stopping
async def test_a_transport_failure_is_recorded_and_the_run_continues():
    script = [reply(GOOD), overloaded(), overloaded(), overloaded(), overloaded(), reply(GOOD)]
    runner, provider, ledger = stack(script, runner_concurrency=1)
    collected = Collect()
    summary = await runner.run(papers(3), collected)

    assert summary.delivered == 2 and summary.transport_failed == ["2401.00001"]
    assert summary.error is None and not summary.stopped_early
    assert collected.ids == {"2401.00000", "2401.00002"}  # the failed paper has no result
    assert statuses(ledger) == ["ok"] + ["overloaded"] * 4 + ["ok"]


async def test_a_failed_extraction_is_a_delivered_result():
    runner, _, _ = stack([reply("{not json")], runner_concurrency=1)
    collected = Collect()
    summary = await runner.run(papers(1), collected)
    assert summary.delivered == 1 and isinstance(collected.results[0], ExtractionFailed)


async def test_a_fatal_error_stops_the_run_and_lists_what_was_not_done():
    fatal = ProviderError("client_error", "401", retryable=False, http_status=401)
    runner, provider, _ = stack([fatal, reply(GOOD)], runner_concurrency=1)
    collected = Collect()
    summary = await runner.run(papers(4), collected)

    assert isinstance(summary.error, FatalProviderError)
    assert summary.delivered == 0 and provider.sent == 1
    assert summary.unfinished == [p.paper_id for p in papers(4)]
    assert summary.skipped_budget == [] and summary.stopped_early


@pytest.mark.parametrize(
    ("error", "bucket"),
    [
        (
            TransportExhausted(4, ProviderError("overloaded", "529", retryable=True)),
            "transport_failed",
        ),
        (BudgetExhausted("no budget"), "skipped_budget"),
        (RuntimeError("boom"), "unfinished"),
    ],
)
async def test_each_kind_of_error_is_routed_to_its_own_bucket(error: Exception, bucket: str):
    stub = Stub({"2401.00001": error})
    summary = await ExtractionRunner(stub, concurrency=1).run(papers(3), Collect())

    assert getattr(summary, bucket)[0] == "2401.00001"
    stops = bucket != "transport_failed"
    assert summary.delivered == (1 if stops else 2)
    assert stub.seen == (["2401.00000", "2401.00001"] if stops else [p.paper_id for p in papers(3)])
    assert (summary.error is error) is (bucket == "unfinished")


async def test_an_error_in_the_result_callback_stops_the_run():
    seen: list[str] = []

    def on_result(result: ExtractionResult) -> None:
        seen.append(result.paper_id)
        if len(seen) == 2:
            raise LookupError("job abandoned")

    summary = await ExtractionRunner(Stub(), concurrency=1).run(papers(5), on_result)

    assert isinstance(summary.error, LookupError)
    assert seen == ["2401.00000", "2401.00001"] and summary.delivered == 1
    assert summary.unfinished == ["2401.00001", "2401.00002", "2401.00003", "2401.00004"]


async def test_the_first_error_wins_when_several_workers_fail():
    stub = Stub({"2401.00000": ValueError("first"), "2401.00001": KeyError("second")})
    summary = await ExtractionRunner(stub, concurrency=2).run(papers(4), Collect())
    assert isinstance(summary.error, ValueError)
    assert set(summary.unfinished) >= {"2401.00000", "2401.00001"}


class Abort(BaseException):
    """Stands in for an error that is not an `Exception` (so the runner does not absorb it)."""


class Hanging:
    """Paper "a" raises `Abort`; every other paper waits forever, noting if it is cancelled."""

    def __init__(self) -> None:
        self.cancelled = 0

    async def extract(self, paper: PaperText) -> ExtractionResult:
        if paper.paper_id == "a":
            raise Abort
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        raise AssertionError("unreachable")


async def test_a_non_exception_error_in_one_worker_cancels_the_others_before_propagating():
    stub = Hanging()
    runner = ExtractionRunner(stub, concurrency=3)
    run = runner.run([PaperText(i, "t", "a") for i in ("a", "b", "c")], Collect())

    with pytest.raises(Abort):
        await asyncio.wait_for(run, timeout=5)  # a regression hangs; fail it instead
    assert stub.cancelled == 2  # both other workers were cancelled and had finished


async def test_cancelling_the_run_settles_every_request_and_propagates():
    gate = asyncio.Event()  # never set: every send is stuck waiting
    runner, provider, ledger = stack([reply(GOOD)], runner_concurrency=3, gate=gate)
    task = asyncio.create_task(runner.run(papers(10), Collect()))
    for _ in range(5):
        await asyncio.sleep(0)
    assert ledger.in_flight == 3

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert ledger.in_flight == 0 and statuses(ledger) == ["client_error"] * 3
