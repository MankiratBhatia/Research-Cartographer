"""Replay recorded responses instead of calling a provider (decision C3).

Responses live in `<fixtures_dir>/<prompt_version>/<paper_id>.json` (a `/` in an old-style
arXiv ID becomes `_`; a call that is not about one paper is found by its `fixture_key`, for
example the topic slug, instead) as `{"responses": [...]}`, replayed in order across calls for that
paper, so one file can script retries and repairs. Each entry is one of:

    {"output": {...}}  or  {"text": "..."}   plus optional "stop_reason" (default
                                            "end_turn") and "usage" (token counts)
    {"error": {"status": "rate_limited", "retryable": true, "http_status": 429,
               "retry_after": 1.0, "message": "..."}}

A missing file or a used-up sequence is a hard error, never a fallback to a real call.
Calls are recorded under `fixture/<model>`, which costs a known 0 and keeps fixture-made
insights out of the real model's cache key.

Dependency rule: may import only `app.llm.*` and `app.config`.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any, get_args

from app.llm.pricing import FIXTURE_PREFIX
from app.llm.types import (
    ErrorStatus,
    LLMError,
    LLMRequest,
    ProviderError,
    ProviderReply,
    TokenUsage,
)

_USAGE_FIELDS = (
    "input_tokens",
    "output_tokens",
    "cache_write_5m_tokens",
    "cache_write_1h_tokens",
    "cache_read_tokens",
    "thinking_tokens",
)


class FixtureError(LLMError):
    """A fixture is missing, used up or malformed. Never a reason to call the provider."""


class FixtureProvider:
    name = "fixtures"

    def __init__(self, fixtures_dir: Path) -> None:
        self.fixtures_dir = fixtures_dir
        self._played: defaultdict[Path, int] = defaultdict(int)

    def ledger_model(self, model: str) -> str:
        return f"{FIXTURE_PREFIX}{model}"

    def path_for(self, request: LLMRequest) -> Path:
        key = request.paper_id if request.paper_id is not None else request.fixture_key
        if key is None:
            raise FixtureError(
                "fixture mode needs a paper_id or a fixture_key to find the recorded response"
            )
        return self.fixtures_dir / _safe(request.prompt_version) / f"{_safe(key)}.json"

    async def send(self, request: LLMRequest) -> ProviderReply:
        path = self.path_for(request)
        if not path.is_file():
            raise FixtureError(f"no recorded response at {path}")
        try:
            responses = json.loads(path.read_text(encoding="utf-8"))["responses"]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise FixtureError(f"unreadable fixture {path}: {exc}") from exc
        index = self._played[path]
        if not isinstance(responses, list) or index >= len(responses):
            raise FixtureError(f"fixture {path} has no response left (played {index})")
        self._played[path] = index + 1
        return _replay(responses[index], path)


def _safe(name: str) -> str:
    cleaned = name.replace("/", "_").replace("\\", "_")
    if not cleaned or cleaned.startswith("."):
        raise FixtureError(f"unusable fixture name {name!r}")
    return cleaned


def _replay(entry: Any, path: Path) -> ProviderReply:
    if not isinstance(entry, dict):
        raise FixtureError(f"fixture {path}: each response must be an object")
    if "error" in entry:
        error = entry["error"]
        status = error.get("status")
        if status not in get_args(ErrorStatus):
            raise FixtureError(f"fixture {path}: unknown error status {status!r}")
        raise ProviderError(
            status,
            error.get("message", f"recorded {status}"),
            retryable=bool(error.get("retryable", False)),
            http_status=error.get("http_status"),
            retry_after=error.get("retry_after"),
        )
    if "output" in entry:
        text = json.dumps(entry["output"])
    elif isinstance(entry.get("text"), str):
        text = entry["text"]
    else:
        raise FixtureError(f"fixture {path}: a response needs 'output', 'text' or 'error'")
    usage = entry.get("usage", {})
    unknown = set(usage) - set(_USAGE_FIELDS)
    if unknown:
        raise FixtureError(f"fixture {path}: unknown usage fields {sorted(unknown)}")
    return ProviderReply(
        text=text,
        stop_reason=entry.get("stop_reason", "end_turn"),
        usage=TokenUsage(
            input_tokens=usage.get("input_tokens", 0),
            output_tokens=usage.get("output_tokens", 0),
            cache_write_5m_tokens=usage.get("cache_write_5m_tokens", 0),
            cache_write_1h_tokens=usage.get("cache_write_1h_tokens", 0),
            cache_read_tokens=usage.get("cache_read_tokens", 0),
            thinking_tokens=usage.get("thinking_tokens"),
        ),
    )
