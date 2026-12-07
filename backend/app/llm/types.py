"""Requests, replies, outcomes and errors shared by the LLM client and its providers.

Dependency rule: may import only `app.llm.*` and `app.config`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal

Effort = Literal["low", "medium", "high"]

# Must equal the values of `app.storage.models.LLMCallStatus` (a test pins them; the LLM
# layer may not import storage). Every request ends in exactly one settled status.
CallStatus = Literal[
    "in_flight",
    "ok",
    "invalid_output",
    "truncated",
    "refused",
    "rate_limited",
    "overloaded",
    "server_error",
    "timeout",
    "connection_error",
    "client_error",
]
SettledStatus = Literal[
    "ok",
    "invalid_output",
    "truncated",
    "refused",
    "rate_limited",
    "overloaded",
    "server_error",
    "timeout",
    "connection_error",
    "client_error",
]
# The provider answered: tokens were spent and usage is known.
AnsweredStatus = Literal["ok", "invalid_output", "truncated", "refused"]
# Answered, but not usable as it stands (what `UnusableReply` carries).
UnusableStatus = Literal["invalid_output", "truncated", "refused"]
# The provider did not answer: usage, and so cost, is unknown.
ErrorStatus = Literal[
    "rate_limited", "overloaded", "server_error", "timeout", "connection_error", "client_error"
]


@dataclass(frozen=True)
class LLMRequest:
    """One logical call: the client may send it up to `max_attempts` times."""

    purpose: str  # e.g. "extract" or "extract_repair"
    prompt_version: str
    model: str
    system: str
    user: str
    schema: dict[str, Any]  # already in the provider's dialect (`app.llm.schema`)
    max_tokens: int
    effort: Effort
    paper_id: str | None = None
    # Names the subject of a call that is not about one paper (a topic's theme labels or
    # overview; `plan:<slug>`, `lesson:<key>`, `check:<key>` for a course). It is never
    # sent: fixture mode replays by it, and the ledger stores it as `llm_calls.subject_key`
    # (contract CC7). `paper_id` stays None for such calls (it references `papers`).
    fixture_key: str | None = None

    def size_bytes(self) -> int:
        """UTF-8 size of everything sent as input. A token is at least one byte, so this
        bounds the input tokens from above without spending a token-counting request."""
        schema = json.dumps(self.schema, separators=(",", ":"), sort_keys=True)
        return sum(len(part.encode("utf-8")) for part in (self.system, self.user, schema))


@dataclass(frozen=True)
class TokenUsage:
    """What the provider reported for one answered request."""

    input_tokens: int  # uncached input
    output_tokens: int  # includes thinking tokens
    cache_write_5m_tokens: int = 0
    cache_write_1h_tokens: int = 0
    cache_read_tokens: int = 0
    thinking_tokens: int | None = None  # breakdown only; already inside output_tokens

    def __post_init__(self) -> None:
        counts = (
            self.input_tokens,
            self.output_tokens,
            self.cache_write_5m_tokens,
            self.cache_write_1h_tokens,
            self.cache_read_tokens,
        )
        if any(count < 0 for count in counts) or (self.thinking_tokens or 0) < 0:
            raise ValueError("token counts cannot be negative")

    @property
    def prompt_tokens(self) -> int:
        """Total prompt length, which selects the price tier."""
        return (
            self.input_tokens
            + self.cache_write_5m_tokens
            + self.cache_write_1h_tokens
            + self.cache_read_tokens
        )


@dataclass(frozen=True)
class ProviderReply:
    text: str  # the concatenated text blocks; JSON when the output format was honoured
    stop_reason: str | None
    usage: TokenUsage


@dataclass(frozen=True)
class AttemptInfo:
    """What the ledger records when it reserves a request slot."""

    purpose: str
    model: str  # the ledger identity (`fixture/<model>` in fixture mode)
    prompt_version: str
    paper_id: str | None
    attempt: int  # transport attempt within the logical call, from 1
    # The subject of a call that is not about one paper (the request's `fixture_key`).
    subject_key: str | None = None


@dataclass(frozen=True)
class AttemptOutcome:
    """How a reserved request ended. Answered requests carry usage and a known cost;
    errors carry neither, so their cost stays unknown."""

    status: SettledStatus
    latency_ms: int | None
    usage: TokenUsage | None = None
    cost_usd: float | None = None
    error: str | None = None


# ----------------------------------------------------------------------------- errors
class LLMError(Exception):
    """Base class for everything the LLM layer raises."""


class LLMConfigError(LLMError):
    """The client cannot be built from the current settings."""


class BudgetExhausted(LLMError):
    """No request slot or cost headroom is left for this job; nothing was sent."""


class ProviderError(LLMError):
    """A request that the provider did not answer. Raised by providers, handled by the
    client, which retries it or turns it into one of the errors below."""

    def __init__(
        self,
        status: ErrorStatus,
        message: str,
        *,
        retryable: bool,
        http_status: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.status: ErrorStatus = status
        self.retryable = retryable
        self.http_status = http_status
        self.retry_after = retry_after


class FatalProviderError(LLMError):
    """An error that retrying cannot fix (bad request, auth, billing, spend cap):
    the stage must stop."""

    def __init__(self, cause: ProviderError) -> None:
        super().__init__(str(cause))
        self.cause = cause


class TransportExhausted(LLMError):
    """Every attempt of a logical call failed in transport. The paper is not cached as
    failed: the failure says nothing about the paper (D4)."""

    def __init__(self, attempts: int, last: ProviderError) -> None:
        super().__init__(f"{attempts} attempt(s) failed; last: {last}")
        self.attempts = attempts
        self.last = last


class UnusableReply(LLMError):
    """The provider answered, but the answer cannot be used as it is: invalid JSON or a
    schema breach (`invalid_output`), a `max_tokens` stop (`truncated`), or a refusal
    (`refused`). Not retried by the client; whether to repair is the caller's decision.

    The request was answered, so tokens were spent: `usage` and `cost_usd` say how many and
    what they cost, for the caller's accounting."""

    def __init__(
        self,
        status: UnusableStatus,
        text: str,
        detail: str,
        *,
        usage: TokenUsage,
        cost_usd: float,
    ) -> None:
        super().__init__(f"{status}: {detail}")
        self.status: UnusableStatus = status
        self.text = text
        self.detail = detail
        self.usage = usage
        self.cost_usd = cost_usd
