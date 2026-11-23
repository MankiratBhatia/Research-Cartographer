"""Providers that never contact anything, for zero-spend builds (Development Mode).

- `OfflineProvider` answers every request with a refusal. The landscape stage treats that as
  an unusable reply and takes its deterministic fallbacks (plain-concept labels, the template
  overview), and records them in the landscape's `coverage`, as the Phase 6 zero-spend scoring
  did. Its ledger identity is `offline/<model>`, priced at a known 0, so its requests are never
  mistaken for real model output or for fixture replays, and a later build with the real
  provider has a different re-run key (it builds a new version instead of reusing this one).
- `CachedOnlyProvider` lets an extraction re-run reuse cached insights and nothing else: its
  ledger identity is the real model's (the insight cache key), and any request it is asked to
  send fails as a fatal provider error, so a cache miss fails the job instead of spending.
  Nothing is sent, but the ledger slot reserved for that request stays as its record.

Dependency rule: may import only `app.llm.*` and `app.config`.
"""

from __future__ import annotations

from app.llm.pricing import OFFLINE_PREFIX
from app.llm.types import LLMRequest, ProviderError, ProviderReply, TokenUsage


class OfflineProvider:
    name = "offline"

    def ledger_model(self, model: str) -> str:
        return f"{OFFLINE_PREFIX}{model}"

    async def send(self, request: LLMRequest) -> ProviderReply:
        return ProviderReply("", "refusal", TokenUsage(0, 0))


class CachedOnlyProvider:
    name = "cached-only"

    def __init__(self) -> None:
        self.refused: list[str] = []

    def ledger_model(self, model: str) -> str:
        return model

    async def send(self, request: LLMRequest) -> ProviderReply:
        self.refused.append(request.paper_id or request.fixture_key or "?")
        raise ProviderError(
            "client_error",
            "cached-only replay: this request has no cached result and was not sent",
            retryable=False,
        )
