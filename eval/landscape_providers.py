"""Providers the Phase 6 harness injects through the client factory (contract C1).

- `RefusingProvider`: the stand-in of build B0 (protocol section 6.3). Every request is answered
  with a refusal, which the client does not retry, so each section takes its fallback path with
  no spend and no backoff wait. Recorded under `fixture/<model>`, which costs a known 0.
- `RequestLog` / `LoggingProvider`: record every request's purpose, prompt version, input size
  and `max_tokens`, with its worst case priced at the **real** model (for the M9 upper bound of
  section 8), around any provider.
- Scripted replies (planted errors, section 7) are fixture files served by `FixtureProvider`;
  `write_script` writes them, so every planted reply is kept on disk beside the results.
- `RecordingProvider` (`eval.topic_runner`) records real replies in the fixture format.
- `ExtractionReplayProvider`: used only to re-run a recorded extraction offline. It reports the
  model unchanged, so every recorded insight is a cache hit and no request is made; any request
  at all (a paper the recorded run never extracted) is refused as a fatal error, so the replay
  can never spend and never invent an insight.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from app.llm.client import LLMClient
from app.llm.ledger import RequestLedger
from app.llm.pricing import FIXTURE_PREFIX, worst_case_usd
from app.llm.providers import Provider
from app.llm.providers.fixtures import FixtureProvider
from app.llm.types import LLMRequest, ProviderError, ProviderReply, TokenUsage

ClientFactory = Callable[[RequestLedger], LLMClient]


@dataclass(frozen=True)
class LoggedRequest:
    purpose: str
    prompt_version: str
    fixture_key: str | None
    paper_id: str | None
    input_bytes: int
    max_tokens: int
    worst_case_usd: float  # at the real model, whatever the ledger identity


@dataclass
class RequestLog:
    real_model: str
    entries: list[LoggedRequest] = field(default_factory=list)

    def record(self, request: LLMRequest) -> None:
        size = request.size_bytes()
        self.entries.append(
            LoggedRequest(
                purpose=request.purpose,
                prompt_version=request.prompt_version,
                fixture_key=request.fixture_key,
                paper_id=request.paper_id,
                input_bytes=size,
                max_tokens=request.max_tokens,
                worst_case_usd=worst_case_usd(self.real_model, size, request.max_tokens),
            )
        )

    def mark(self) -> int:
        return len(self.entries)

    def since(self, mark: int) -> list[LoggedRequest]:
        return self.entries[mark:]

    def as_dicts(self, mark: int = 0) -> list[dict[str, Any]]:
        return [asdict(e) for e in self.entries[mark:]]


class LoggingProvider:
    """Records every request in `log`, then passes it on."""

    def __init__(self, inner: Provider, log: RequestLog) -> None:
        self._inner = inner
        self.log = log
        self.name = f"logging/{inner.name}"

    def ledger_model(self, model: str) -> str:
        return self._inner.ledger_model(model)

    async def send(self, request: LLMRequest) -> ProviderReply:
        self.log.record(request)
        return await self._inner.send(request)


class RefusingProvider:
    """B0's stand-in: refuses everything, costs a known 0, never contacts anything."""

    name = "refusing-stand-in"

    def ledger_model(self, model: str) -> str:
        return f"{FIXTURE_PREFIX}{model}"

    async def send(self, request: LLMRequest) -> ProviderReply:
        return ProviderReply("", "refusal", TokenUsage(0, 0))


class ReplayMiss(RuntimeError):
    """The recorded extraction would need a request it never made."""


class ExtractionReplayProvider:
    """Re-runs a recorded extraction from its cached insights only (see the module docstring)."""

    name = "extraction-replay"

    def __init__(self) -> None:
        self.refused: list[str] = []

    def ledger_model(self, model: str) -> str:
        return model  # the recorded insights' cache key

    async def send(self, request: LLMRequest) -> ProviderReply:
        self.refused.append(request.paper_id or request.fixture_key or "?")
        raise ProviderError(
            "client_error",
            f"replay miss: {request.paper_id} has no recorded insight in this run",
            retryable=False,
        )


async def _no_sleep(seconds: float) -> None:
    return None


def client_factory(
    provider: Provider,
    *,
    concurrency: int = 1,
    sleep: Callable[[float], Awaitable[None]] | None = _no_sleep,
    wrap_ledger: Callable[[RequestLedger], RequestLedger] | None = None,
) -> ClientFactory:
    """A `ClientFactory` over `provider`. Zero-spend builds skip backoff waits (`sleep` is a
    no-op); a paid build passes `sleep=None` to keep the client's real waits."""

    def make(ledger: RequestLedger) -> LLMClient:
        inner = wrap_ledger(ledger) if wrap_ledger else ledger
        if sleep is None:
            return LLMClient(provider, inner, concurrency=concurrency)
        return LLMClient(provider, inner, concurrency=concurrency, sleep=sleep)

    return make


# ------------------------------------------------------------------- scripted replies

REFUSAL: dict[str, Any] = {"text": "", "stop_reason": "refusal"}
NOT_JSON: dict[str, Any] = {"text": "Here are the labels you asked for: none."}
TRANSPORT: dict[str, Any] = {
    "error": {
        "status": "server_error",
        "retryable": True,
        "http_status": 500,
        "message": "planted transport failure",
    }
}
FATAL: dict[str, Any] = {
    "error": {
        "status": "client_error",
        "retryable": False,
        "http_status": 400,
        "message": "planted fatal provider error",
    }
}


def output(value: dict[str, Any]) -> dict[str, Any]:
    return {"output": value}


def write_script(directory: Path, prompt_version: str, key: str, responses: Sequence[Any]) -> Path:
    """Write `responses` where `FixtureProvider(directory)` replays them for `key`."""
    probe = LLMRequest(
        purpose="script",
        prompt_version=prompt_version,
        model="-",
        system="",
        user="",
        schema={},
        max_tokens=1,
        effort="low",
        fixture_key=key,
    )
    path = FixtureProvider(directory).path_for(probe)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"responses": list(responses)}, indent=2) + "\n", encoding="utf-8")
    return path
