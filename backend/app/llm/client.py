"""One logical LLM call with transport retries, under the job's request ledger (D3, C6).

A logical call is sent at most `MAX_ATTEMPTS` times. Every attempt reserves a ledger slot
before it is sent (so the budget counts retries) and is settled exactly once, whatever
happens. Retried: 429 with `retry-after`, 5xx, 529, timeouts and connection errors, after
1, 2 and 4 seconds plus jitter, never sooner than `retry-after`. A `retry-after` longer
than `RETRY_AFTER_CAP_SECONDS` ends the call instead: the client neither waits that long
nor retries early. Anything else the provider rejects stops the stage.

An answered request is validated here, by the caller's `parse`, so the ledger records
whether the output was usable (`ok`) or not (`invalid_output`, `truncated`, `refused`).
The concurrency limit covers only the send; a request waiting to retry holds no slot.

Dependency rule: may import only `app.llm.*` and `app.config`.
"""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Generic, TypeVar

import structlog

from app.llm.ledger import RequestLedger, Reservation
from app.llm.pricing import cost_usd, worst_case_usd
from app.llm.providers import Provider
from app.llm.types import (
    AnsweredStatus,
    AttemptInfo,
    AttemptOutcome,
    FatalProviderError,
    LLMRequest,
    ProviderError,
    ProviderReply,
    TokenUsage,
    TransportExhausted,
    UnusableReply,
)

T = TypeVar("T")

MAX_ATTEMPTS = 4
BACKOFF_SECONDS = (1.0, 2.0, 4.0, 8.0)
JITTER_SECONDS = 1.0
RETRY_AFTER_CAP_SECONDS = 60.0

log = structlog.get_logger(__name__)


@dataclass(frozen=True)
class Completion(Generic[T]):
    value: T
    attempts: int
    usage: TokenUsage
    cost_usd: float
    model: str  # the ledger identity it was recorded under


class LLMClient:
    def __init__(
        self,
        provider: Provider,
        ledger: RequestLedger,
        *,
        concurrency: int,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        rng: random.Random | None = None,
    ) -> None:
        if concurrency < 1:
            raise ValueError("concurrency must be at least 1")
        self.provider = provider
        self.ledger = ledger
        self._sending = asyncio.Semaphore(concurrency)
        self._clock = clock
        self._sleep = sleep
        self._rng = rng or random.Random()

    def ledger_model(self, model: str) -> str:
        return self.provider.ledger_model(model)

    async def complete_json(self, request: LLMRequest, parse: Callable[[str], T]) -> Completion[T]:
        """Send `request` and return `parse(text)`.

        Raises `BudgetExhausted` (nothing more was sent), `FatalProviderError`,
        `TransportExhausted` or `UnusableReply`. `parse` signals a bad reply by raising
        `ValueError` (Pydantic's `ValidationError` is one).
        """
        model = self.ledger_model(request.model)
        # Before anything is reserved: an unpriced model raises here and sends nothing.
        worst = worst_case_usd(model, request.size_bytes(), request.max_tokens)
        for attempt in range(1, MAX_ATTEMPTS + 1):
            info = AttemptInfo(
                purpose=request.purpose,
                model=model,
                prompt_version=request.prompt_version,
                paper_id=request.paper_id,
                attempt=attempt,
                subject_key=request.fixture_key,
            )
            reservation = self.ledger.reserve(info, worst)
            try:
                reply, latency_ms = await self._send(request, reservation)
            except ProviderError as error:
                if not error.retryable:
                    raise FatalProviderError(error) from error
                delay = self._delay(attempt, error)
                if attempt == MAX_ATTEMPTS or delay is None:
                    raise TransportExhausted(attempt, error) from error
                await self._sleep(delay)
                continue
            return self._finish(reply, latency_ms, reservation, parse, model, attempt)
        raise AssertionError("unreachable: the last attempt always returns or raises")

    async def _send(
        self, request: LLMRequest, reservation: Reservation
    ) -> tuple[ProviderReply, int]:
        """Send once; return the reply and its latency. Settles every outcome except an
        answer, which `_finish` settles once it knows whether the answer is usable."""
        async with self._sending:
            started = self._clock()
            try:
                reply = await self.provider.send(request)
            except ProviderError as error:
                self._settle(
                    reservation,
                    AttemptOutcome(error.status, self._elapsed_ms(started), error=_describe(error)),
                )
                raise
            except BaseException as error:
                # Fixture errors, cancellation, bugs: the request may or may not have
                # reached the provider, so its cost stays unknown. Never left in flight.
                self._settle(
                    reservation,
                    AttemptOutcome(
                        "client_error",
                        self._elapsed_ms(started),
                        error=f"{type(error).__name__}: {error}",
                    ),
                )
                raise
            return reply, self._elapsed_ms(started)

    def _finish(
        self,
        reply: ProviderReply,
        latency_ms: int,
        reservation: Reservation,
        parse: Callable[[str], T],
        model: str,
        attempt: int,
    ) -> Completion[T]:
        cost = cost_usd(model, reply.usage)

        def settle(status: AnsweredStatus, error: str | None = None) -> None:
            self._settle(
                reservation,
                AttemptOutcome(
                    status,
                    latency_ms,
                    usage=reply.usage,
                    cost_usd=cost,
                    error=error,
                ),
            )

        if reply.stop_reason == "refusal":
            settle("refused", "stop_reason=refusal")
            raise UnusableReply(
                "refused", reply.text, "the model refused", usage=reply.usage, cost_usd=cost
            )
        if reply.stop_reason == "max_tokens":
            settle("truncated", "stop_reason=max_tokens")
            raise UnusableReply(
                "truncated",
                reply.text,
                "the reply hit max_tokens",
                usage=reply.usage,
                cost_usd=cost,
            )
        try:
            value = parse(reply.text)
        except ValueError as exc:
            detail = str(exc)
            settle("invalid_output", detail[:500])
            raise UnusableReply(
                "invalid_output", reply.text, detail, usage=reply.usage, cost_usd=cost
            ) from exc
        settle("ok")
        return Completion(value, attempt, reply.usage, cost, model)

    def _settle(self, reservation: Reservation, outcome: AttemptOutcome) -> None:
        self.ledger.settle(reservation, outcome)
        info = reservation.info
        log.info(
            "llm_request",
            purpose=info.purpose,
            model=info.model,
            paper_id=info.paper_id,
            attempt=info.attempt,
            status=outcome.status,
            latency_ms=outcome.latency_ms,
            input_tokens=outcome.usage.input_tokens if outcome.usage else None,
            output_tokens=outcome.usage.output_tokens if outcome.usage else None,
            cost_usd=outcome.cost_usd,
        )

    def _delay(self, attempt: int, error: ProviderError) -> float | None:
        """Seconds before the next attempt, or None when the provider asks for longer
        than the cap."""
        delay = BACKOFF_SECONDS[attempt - 1] + self._rng.uniform(0.0, JITTER_SECONDS)
        if error.retry_after is not None:
            if error.retry_after > RETRY_AFTER_CAP_SECONDS:
                return None
            delay = max(delay, error.retry_after)
        return delay

    def _elapsed_ms(self, started: float) -> int:
        return max(0, round((self._clock() - started) * 1000))


def _describe(error: ProviderError) -> str:
    code = f" (HTTP {error.http_status})" if error.http_status is not None else ""
    return f"{error.status}{code}: {error}"[:500]
