"""Providers the course harness injects through CC1's `client_factory` (contract section 1:
`Callable[[Settings], Provider]`).

- `refusing_factory`: the zero-spend stand-in of protocol 6.3, `OfflineProvider` (every
  request refused, ledger identity `offline/<model>`, a known 0). With it the checker never
  runs, so every Teaching sentence is "standard" and none is dropped by the support rule.
- `FaultProvider`: refuses like the stand-in, except that requests whose purpose is in
  `fatal` raise a non-retryable provider error (CS15, CP29) and those in `transport` a
  retryable server error every time (CP28). Format-free: it never needs a reply schema.
- `scripted_factory`: `FixtureProvider` over a directory of scripted replies, written with
  `write_script` (keyed by `fixture_key` = `subject_key`, CC7). Reply content follows C17 (e)
  (`eval.course_encoder` writes it).
- `ScriptedOrRefusing`: replays a script where one exists for the request, refuses otherwise
  (planted builds script only what their case needs).
- `CourseRequestLog` / `LoggingProvider`: every request's purpose, prompt version, subject key,
  input size and `max_tokens`, around any provider. No price is looked up here (the course
  models are not all priced yet; the courses ledger prices admissions, `eval.course_ledger`).

Only generic `app.llm` machinery is used (protocol 6.1).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from app.config import Settings
from app.llm.providers import Provider
from app.llm.providers.fixtures import FixtureProvider
from app.llm.providers.offline import OfflineProvider
from app.llm.types import LLMRequest, ProviderError, ProviderReply, TokenUsage
from eval.landscape_providers import write_script

ClientFactory = Callable[[Settings], Provider]

__all__ = [
    "ClientFactory",
    "CourseRequestLog",
    "FaultProvider",
    "LoggingProvider",
    "fault_factory",
    "ScriptedOrRefusing",
    "refusing_factory",
    "scripted_factory",
    "scripted_or_refusing_factory",
    "write_script",
]


def refusing_factory() -> ClientFactory:
    def make(settings: Settings) -> Provider:
        return OfflineProvider()

    return make


class FaultProvider:
    """Refuses every request, except planted failures by purpose."""

    name = "fault-stand-in"

    def __init__(self, *, fatal: Iterable[str] = (), transport: Iterable[str] = ()) -> None:
        self.fatal = frozenset(fatal)
        self.transport = frozenset(transport)
        self.seen: list[str] = []

    def ledger_model(self, model: str) -> str:
        return OfflineProvider().ledger_model(model)

    async def send(self, request: LLMRequest) -> ProviderReply:
        self.seen.append(request.purpose)
        if request.purpose in self.fatal:
            raise ProviderError(
                "client_error", "planted fatal provider error", retryable=False, http_status=400
            )
        if request.purpose in self.transport:
            raise ProviderError(
                "server_error", "planted transport failure", retryable=True, http_status=500
            )
        return ProviderReply("", "refusal", TokenUsage(0, 0))


def fault_factory(provider: FaultProvider) -> ClientFactory:
    def make(settings: Settings) -> Provider:
        return provider

    return make


def scripted_factory(directory: Path) -> ClientFactory:
    def make(settings: Settings) -> Provider:
        return FixtureProvider(directory)

    return make


class ScriptedOrRefusing:
    """Replays a scripted reply (`FixtureProvider`, CC7 fixture keys) where a script exists
    for the request, and refuses like the zero-spend stand-in otherwise. So a planted build
    scripts only the requests its case needs (a plan, one lesson, one check) and every other
    request is refused, as in a zero-spend build. Recorded at a known 0 (`fixture/<model>`)."""

    name = "scripted-or-refusing"

    def __init__(self, directory: Path) -> None:
        self._fixtures = FixtureProvider(directory)
        self.scripted: list[str] = []
        self.refused: list[str] = []

    def ledger_model(self, model: str) -> str:
        return self._fixtures.ledger_model(model)

    async def send(self, request: LLMRequest) -> ProviderReply:
        key = request.paper_id if request.paper_id is not None else request.fixture_key
        if key is not None and self._fixtures.path_for(request).is_file():
            self.scripted.append(f"{request.purpose}:{key}")
            return await self._fixtures.send(request)
        self.refused.append(f"{request.purpose}:{key}")
        return ProviderReply("", "refusal", TokenUsage(0, 0))


def scripted_or_refusing_factory(provider: ScriptedOrRefusing) -> ClientFactory:
    def make(settings: Settings) -> Provider:
        return provider

    return make


@dataclass(frozen=True)
class LoggedRequest:
    purpose: str
    prompt_version: str
    subject_key: str | None
    paper_id: str | None
    model: str
    input_bytes: int
    max_tokens: int


@dataclass
class CourseRequestLog:
    entries: list[LoggedRequest] = field(default_factory=list)

    def record(self, request: LLMRequest) -> None:
        self.entries.append(
            LoggedRequest(
                request.purpose,
                request.prompt_version,
                request.fixture_key,
                request.paper_id,
                request.model,
                request.size_bytes(),
                request.max_tokens,
            )
        )

    def mark(self) -> int:
        return len(self.entries)

    def since(self, mark: int) -> list[LoggedRequest]:
        return self.entries[mark:]

    def as_dicts(self) -> list[dict[str, Any]]:
        return [asdict(e) for e in self.entries]


class LoggingProvider:
    def __init__(self, inner: Provider, log: CourseRequestLog) -> None:
        self._inner = inner
        self.log = log
        self.name = f"logging/{inner.name}"

    def ledger_model(self, model: str) -> str:
        return self._inner.ledger_model(model)

    async def send(self, request: LLMRequest) -> ProviderReply:
        self.log.record(request)
        return await self._inner.send(request)


def logging_factory(inner: ClientFactory, log: CourseRequestLog) -> ClientFactory:
    def make(settings: Settings) -> Provider:
        return LoggingProvider(inner(settings), log)

    return make
