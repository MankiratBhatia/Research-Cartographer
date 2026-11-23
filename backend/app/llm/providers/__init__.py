"""LLM providers and the choice between them.

Dependency rule: may import only `app.llm.*` and `app.config`.
"""

from __future__ import annotations

from typing import Protocol

from app.config import Settings
from app.llm.types import LLMConfigError, LLMRequest, ProviderReply


class Provider(Protocol):
    name: str

    def ledger_model(self, model: str) -> str:
        """The model identity recorded in the ledger and used in insight cache keys."""
        ...

    async def send(self, request: LLMRequest) -> ProviderReply:
        """Send one request. Raises `ProviderError` when the provider did not answer."""
        ...


def make_provider(settings: Settings) -> Provider:
    """The provider the settings select. Fixture mode wins and needs no API key."""
    from app.llm.providers.anthropic import AnthropicProvider
    from app.llm.providers.fixtures import FixtureProvider

    if settings.use_llm_fixtures:
        return FixtureProvider(settings.llm_fixtures_dir)
    if settings.llm_provider == "gemini":
        raise LLMConfigError("the Gemini provider is deferred (decision D6); use anthropic")
    return AnthropicProvider(
        api_key=settings.anthropic_api_key.get_secret_value(),
        timeout_seconds=settings.llm_request_timeout_seconds,
    )
