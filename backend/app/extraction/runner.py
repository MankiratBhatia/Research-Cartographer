"""Run extraction over many papers: bounded concurrency, graceful stopping, accounting.

A fixed pool of workers pulls papers one at a time, so at most `concurrency` papers (and so
at most that many requests) are in progress at once. Launching every paper up front would
reserve a ledger slot for each before any could send, and the budget counts reserved slots
at their worst-case cost.

What happens when a paper cannot be finished:

- `TransportExhausted`: the paper is reported in `transport_failed` and the run goes on.
  The failure says nothing about the paper, so the caller must not cache it.
- `BudgetExhausted`: no new paper is started. The paper that hit it, and every paper not
  yet started, is reported in `skipped_budget`; papers already in progress finish.
- Anything else (a fatal provider error, a missing fixture, a job that was reaped, an error
  in the result callback): no new paper is started, in-progress papers finish, and the
  first such error is returned as `RunSummary.error`. Papers not finished are listed in
  `unfinished`.

Each finished paper is handed to `on_result` immediately, so completed work is saved even
if the run stops later. `asyncio.CancelledError` is never swallowed: the workers are
cancelled (their requests settle in the client) and it propagates.

Dependency rule: may import `app.extraction.*` and `app.llm.*`, never storage.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from app.extraction.extractor import ExtractionResult, PaperText
from app.llm.types import BudgetExhausted, TransportExhausted


class PaperExtractor(Protocol):
    async def extract(self, paper: PaperText) -> ExtractionResult: ...


@dataclass
class RunSummary:
    delivered: int = 0  # results handed to `on_result`
    transport_failed: list[str] = field(default_factory=list)
    skipped_budget: list[str] = field(default_factory=list)
    unfinished: list[str] = field(default_factory=list)  # not done because of `error`
    error: Exception | None = None

    @property
    def stopped_early(self) -> bool:
        return bool(self.skipped_budget or self.unfinished or self.error)


class ExtractionRunner:
    def __init__(self, extractor: PaperExtractor, *, concurrency: int) -> None:
        if concurrency < 1:
            raise ValueError("concurrency must be at least 1")
        self._extractor = extractor
        self._concurrency = concurrency

    async def run(
        self, papers: Sequence[PaperText], on_result: Callable[[ExtractionResult], None]
    ) -> RunSummary:
        summary = RunSummary()
        pending = iter(papers)
        stop = asyncio.Event()  # set when no new paper may be started

        async def worker() -> None:
            while not stop.is_set():
                paper = next(pending, None)
                if paper is None:
                    return
                try:
                    result = await self._extractor.extract(paper)
                    on_result(result)
                except TransportExhausted:
                    summary.transport_failed.append(paper.paper_id)
                except BudgetExhausted:
                    summary.skipped_budget.append(paper.paper_id)
                    stop.set()
                except Exception as error:
                    summary.unfinished.append(paper.paper_id)
                    summary.error = summary.error or error
                    stop.set()
                else:
                    summary.delivered += 1

        workers = [
            asyncio.create_task(worker()) for _ in range(min(self._concurrency, len(papers)))
        ]
        try:
            await asyncio.gather(*workers)
        except BaseException:
            for task in workers:
                task.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
            raise

        rest = [paper.paper_id for paper in pending]  # never started
        (summary.unfinished if summary.error else summary.skipped_budget).extend(rest)
        return summary
