"""The Anthropic provider, driven through the real SDK over an in-process mock transport.

No socket is opened: `httpx2.MockTransport` answers every request.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx2
import pytest

from app.config import Settings
from app.llm.providers import make_provider
from app.llm.providers.anthropic import AnthropicProvider, parse_retry_after
from app.llm.providers.fixtures import FixtureProvider
from app.llm.types import LLMConfigError, LLMRequest, ProviderError, TokenUsage

REQUEST = LLMRequest(
    purpose="extract",
    prompt_version="extract_v1",
    model="claude-haiku-5-5",
    system="Extract the paper.",
    user="Title: SparseRAG",
    schema={"type": "object", "properties": {}, "required": [], "additionalProperties": False},
    max_tokens=8192,
    effort="low",
    paper_id="2401.00001",
)


def message(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "id": "msg_01",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": [
            {"type": "thinking", "thinking": "", "signature": "sig"},
            {"type": "text", "text": '{"a": '},
            {"type": "text", "text": "1}"},
        ],
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {
            "input_tokens": 1200,
            "output_tokens": 900,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
            "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 0},
            "output_tokens_details": {"thinking_tokens": 600},
        },
    }
    body.update(overrides)
    return body


class Recorder:
    def __init__(self, respond: Callable[[httpx2.Request], httpx2.Response]) -> None:
        self.respond = respond
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self.respond(request)


def provider(
    respond: Callable[[httpx2.Request], httpx2.Response],
) -> tuple[AnthropicProvider, Recorder]:
    recorder = Recorder(respond)
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(recorder))
    return AnthropicProvider(api_key="sk-test", timeout_seconds=5, http_client=http), recorder


def error(status: int, headers: dict[str, str] | None = None) -> httpx2.Response:
    body = {"type": "error", "error": {"type": "error", "message": f"status {status}"}}
    return httpx2.Response(status, json=body, headers=headers or {})


async def test_the_request_uses_structured_outputs_and_no_sampling_or_thinking(
    monkeypatch: pytest.MonkeyPatch,
):
    # Ambient SDK settings must not leak in: only the explicit key and base URL count.
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://elsewhere.invalid")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "ambient-token")
    llm, recorder = provider(lambda _: httpx2.Response(200, json=message()))
    await llm.send(REQUEST)

    sent = recorder.requests[0]
    assert sent.url == "https://api.anthropic.com/v1/messages"
    # SDK 2.x sends an API key as a bearer token; the ambient token must not be used.
    assert sent.headers["authorization"] == "Bearer sk-test"
    assert sent.headers["anthropic-version"] == "2026-10-21"
    body = json.loads(sent.content)
    assert body["model"] == "claude-haiku-5-5" and body["max_tokens"] == 8192
    assert body["system"] == "Extract the paper."
    assert body["messages"] == [{"role": "user", "content": "Title: SparseRAG"}]
    assert body["output_config"] == {
        "format": {"type": "json_schema", "schema": REQUEST.schema},
        "effort": "low",
    }
    for absent in ("temperature", "top_p", "top_k", "thinking"):
        assert absent not in body


async def test_the_reply_joins_text_blocks_and_reads_usage():
    llm, _ = provider(lambda _: httpx2.Response(200, json=message()))
    reply = await llm.send(REQUEST)
    assert reply.text == '{"a": 1}' and reply.stop_reason == "end_turn"
    assert reply.usage == TokenUsage(input_tokens=1200, output_tokens=900, thinking_tokens=600)


@pytest.mark.parametrize("stop_reason", ["max_tokens", "refusal"])
async def test_stop_reasons_pass_through_for_the_client_to_judge(stop_reason: str):
    llm, _ = provider(lambda _: httpx2.Response(200, json=message(stop_reason=stop_reason)))
    assert (await llm.send(REQUEST)).stop_reason == stop_reason


async def test_cache_writes_without_a_breakdown_are_priced_as_one_hour_writes():
    usage = {**message()["usage"], "cache_creation_input_tokens": 300, "cache_creation": None}
    llm, _ = provider(lambda _: httpx2.Response(200, json=message(usage=usage)))
    assert (await llm.send(REQUEST)).usage.cache_write_1h_tokens == 300


@pytest.mark.parametrize(
    ("status", "headers", "expected", "retryable"),
    [
        (400, None, "client_error", False),
        (401, None, "client_error", False),
        (402, None, "client_error", False),
        (403, None, "client_error", False),
        (404, None, "client_error", False),
        (413, None, "client_error", False),
        (422, None, "client_error", False),
        (429, {"retry-after": "3"}, "rate_limited", True),
        (429, None, "rate_limited", False),
        (500, None, "server_error", True),
        (503, None, "server_error", True),
        (504, None, "server_error", True),
        (529, None, "overloaded", True),
    ],
)
async def test_status_codes_map_to_ledger_statuses(
    status: int, headers: dict[str, str] | None, expected: str, retryable: bool
):
    llm, recorder = provider(lambda _: error(status, headers))
    with pytest.raises(ProviderError) as caught:
        await llm.send(REQUEST)
    assert (caught.value.status, caught.value.retryable) == (expected, retryable)
    assert caught.value.http_status == status
    assert len(recorder.requests) == 1  # the SDK's own retries are off


async def test_retry_after_is_read_from_a_429():
    llm, _ = provider(lambda _: error(429, {"retry-after": "12"}))
    with pytest.raises(ProviderError) as caught:
        await llm.send(REQUEST)
    assert caught.value.retry_after == 12.0


async def test_a_timeout_is_classified_as_a_timeout():
    def respond(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("slow", request=request)

    llm, recorder = provider(respond)
    with pytest.raises(ProviderError) as caught:
        await llm.send(REQUEST)
    assert (caught.value.status, caught.value.retryable) == ("timeout", True)
    assert len(recorder.requests) == 1


async def test_a_connection_failure_is_classified_as_a_connection_error():
    def respond(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused", request=request)

    llm, _ = provider(respond)
    with pytest.raises(ProviderError) as caught:
        await llm.send(REQUEST)
    assert (caught.value.status, caught.value.retryable) == ("connection_error", True)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, None), ("5", 5.0), ("0.5", 0.5), ("-3", 0.0), ("soon", None), ("nan", None)],
)
def test_parse_retry_after(value: str | None, expected: float | None):
    assert parse_retry_after(value) == expected


def test_parse_retry_after_accepts_an_http_date_in_the_past_as_zero():
    assert parse_retry_after("Wed, 21 Oct 2015 07:28:00 GMT") == 0.0


# ----------------------------------------------------------------- choosing a provider
def test_an_empty_api_key_refuses_to_start():
    with pytest.raises(LLMConfigError, match="ANTHROPIC_API_KEY"):
        make_provider(Settings(_env_file=None, anthropic_api_key=""))


def test_gemini_is_deferred_not_silently_ignored():
    with pytest.raises(LLMConfigError, match="deferred"):
        make_provider(Settings(_env_file=None, llm_provider="gemini", anthropic_api_key="k"))


def test_the_configured_key_builds_the_anthropic_provider():
    built = make_provider(Settings(_env_file=None, anthropic_api_key="sk-test"))
    assert isinstance(built, AnthropicProvider)
    assert built.ledger_model("claude-haiku-5-5") == "claude-haiku-5-5"


def test_fixture_mode_needs_no_key_and_never_builds_the_real_provider(tmp_path: Any):
    built = make_provider(
        Settings(_env_file=None, use_llm_fixtures=True, llm_fixtures_dir=tmp_path)
    )
    assert isinstance(built, FixtureProvider)
