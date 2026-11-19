"""The Anthropic Messages API as a provider (decisions C1, C6, C8).

The SDK's own retries are off (`max_retries=0`): the client owns retrying, so every
request it sends is one the ledger has reserved. The API key and base URL are passed
explicitly, so the SDK never picks up credentials or endpoints from the environment
behind `get_settings()`'s back.

Requests use structured outputs (`output_config.format`) at the configured effort. No
`thinking` parameter is sent, so the model's default adaptive thinking applies, and no
sampling parameter is sent (API version 2026-10-21 rejects them).

Dependency rule: may import only `app.llm.*` and `app.config`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import anthropic
import httpx2
from anthropic.types import Message

from app.llm.types import LLMConfigError, LLMRequest, ProviderError, ProviderReply, TokenUsage

API_BASE_URL = "https://api.anthropic.com"

# Retrying cannot fix these: malformed request, credentials, billing, permissions,
# unknown model, request too large. Any other 4xx is treated the same way, because
# retrying an error we do not understand only spends budget.
FATAL_STATUSES = frozenset({400, 401, 402, 403, 404, 413})


class AnthropicProvider:
    name = "anthropic"

    def __init__(
        self,
        *,
        api_key: str,
        timeout_seconds: float,
        http_client: httpx2.AsyncClient | None = None,
    ) -> None:
        if not api_key:
            raise LLMConfigError("ANTHROPIC_API_KEY is not set")
        self._client = anthropic.AsyncAnthropic(
            api_key=api_key,
            base_url=API_BASE_URL,
            timeout=timeout_seconds,
            max_retries=0,
            http_client=http_client,
        )

    def ledger_model(self, model: str) -> str:
        return model

    async def aclose(self) -> None:
        """Close the HTTP connection pool (a long-lived worker does this when it stops)."""
        await self._client.close()

    async def send(self, request: LLMRequest) -> ProviderReply:
        try:
            message = await self._client.messages.create(
                model=request.model,
                max_tokens=request.max_tokens,
                system=request.system,
                messages=[{"role": "user", "content": request.user}],
                output_config={
                    "format": {"type": "json_schema", "schema": request.schema},
                    "effort": request.effort,
                },
            )
        except anthropic.APITimeoutError as exc:  # before APIConnectionError: a subclass
            raise ProviderError("timeout", str(exc) or "timed out", retryable=True) from exc
        except anthropic.APIConnectionError as exc:
            raise ProviderError("connection_error", str(exc), retryable=True) from exc
        except anthropic.APIStatusError as exc:
            raise classify_status(exc.status_code, exc.response.headers, str(exc)) from exc
        return ProviderReply(
            text="".join(block.text for block in message.content if block.type == "text"),
            stop_reason=message.stop_reason,
            usage=_usage(message),
        )


def classify_status(status: int, headers: httpx2.Headers, message: str) -> ProviderError:
    if status == 429:
        retry_after = parse_retry_after(headers.get("retry-after"))
        # Without retry-after, a 429 is a spend or usage cap that keeps failing until
        # access resumes: retrying would only burn budget.
        return ProviderError(
            "rate_limited",
            message,
            retryable=retry_after is not None,
            http_status=status,
            retry_after=retry_after,
        )
    if status == 529:
        return ProviderError("overloaded", message, retryable=True, http_status=status)
    if status >= 500:
        return ProviderError("server_error", message, retryable=True, http_status=status)
    return ProviderError("client_error", message, retryable=False, http_status=status)


def parse_retry_after(value: str | None) -> float | None:
    """Seconds to wait, from either form of the header; None if absent or unreadable."""
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            when = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        seconds = when.timestamp() - datetime.now(UTC).timestamp()
    return max(seconds, 0.0) if seconds == seconds else None  # NaN is unreadable


def _usage(message: Message) -> TokenUsage:
    usage = message.usage
    write_5m = write_1h = 0
    if usage.cache_creation is not None:
        write_5m = usage.cache_creation.ephemeral_5m_input_tokens
        write_1h = usage.cache_creation.ephemeral_1h_input_tokens
    elif usage.cache_creation_input_tokens:
        # No breakdown: price the writes at the dearer 1-hour rate rather than guess low.
        write_1h = usage.cache_creation_input_tokens
    details = usage.output_tokens_details
    return TokenUsage(
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_write_5m_tokens=write_5m,
        cache_write_1h_tokens=write_1h,
        cache_read_tokens=usage.cache_read_input_tokens or 0,
        thinking_tokens=details.thinking_tokens if details is not None else None,
    )
