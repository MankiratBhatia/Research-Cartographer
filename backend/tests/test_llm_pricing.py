from __future__ import annotations

import pytest

from app.llm.pricing import UnknownModelPrice, cost_usd, worst_case_usd
from app.llm.types import LLMRequest, TokenUsage

HAIKU = "claude-haiku-5-5"


def test_haiku_standard_tier():
    usage = TokenUsage(input_tokens=100_000, output_tokens=1_000_000)
    assert cost_usd(HAIKU, usage) == pytest.approx(0.01 + 0.50)


def test_haiku_cache_tokens_are_priced_at_their_own_rates():
    usage = TokenUsage(
        input_tokens=0,
        output_tokens=0,
        cache_write_5m_tokens=30_000,
        cache_write_1h_tokens=30_000,
        cache_read_tokens=30_000,
    )
    assert cost_usd(HAIKU, usage) == pytest.approx(30_000 * (0.125 + 0.20 + 0.01) / 1e6)


def test_prompts_over_100k_tokens_use_the_long_prompt_tier_for_everything():
    at_limit = TokenUsage(input_tokens=100_000, output_tokens=1000)
    over = TokenUsage(input_tokens=60_000, output_tokens=1000, cache_read_tokens=40_001)
    assert cost_usd(HAIKU, at_limit) == pytest.approx((100_000 * 0.10 + 1000 * 0.50) / 1e6)
    assert cost_usd(HAIKU, over) == pytest.approx(
        (60_000 * 0.50 + 1000 * 2.50 + 40_001 * 0.05) / 1e6
    )


def test_thinking_tokens_are_not_billed_twice():
    plain = TokenUsage(input_tokens=10, output_tokens=500)
    with_breakdown = TokenUsage(input_tokens=10, output_tokens=500, thinking_tokens=400)
    assert cost_usd(HAIKU, plain) == cost_usd(HAIKU, with_breakdown)


def test_an_unknown_model_is_refused_never_priced_at_zero():
    with pytest.raises(UnknownModelPrice):
        cost_usd("claude-haiku-4-5", TokenUsage(input_tokens=1, output_tokens=1))
    with pytest.raises(UnknownModelPrice):
        worst_case_usd("claude-haiku-4-5", 100, 100)


def test_fixture_identities_cost_a_known_zero():
    usage = TokenUsage(input_tokens=5000, output_tokens=5000)
    assert cost_usd(f"fixture/{HAIKU}", usage) == 0.0
    assert worst_case_usd(f"fixture/{HAIKU}", 5000, 5000) == 0.0


def test_negative_token_counts_are_rejected():
    with pytest.raises(ValueError):
        TokenUsage(input_tokens=-1, output_tokens=0)


@pytest.mark.parametrize(
    "usage",
    [
        TokenUsage(input_tokens=1_917, output_tokens=8192),  # one token per byte
        TokenUsage(input_tokens=0, output_tokens=8192, cache_write_1h_tokens=1_917),
        TokenUsage(input_tokens=500, output_tokens=3000, cache_read_tokens=1_400),
    ],
)
def test_the_worst_case_is_never_below_the_actual_cost(usage: TokenUsage):
    request = LLMRequest(
        purpose="extract",
        prompt_version="extract_v1",
        model=HAIKU,
        system="s" * 500,
        user="u" * 1_400,
        schema={"type": "object"},
        max_tokens=8192,
        effort="low",
    )
    assert usage.prompt_tokens <= request.size_bytes()
    assert worst_case_usd(HAIKU, request.size_bytes(), 8192) >= cost_usd(HAIKU, usage)


def test_the_worst_case_switches_tier_with_the_byte_bound():
    assert worst_case_usd(HAIKU, 100_001, 0) == pytest.approx(100_001 * 1.00 / 1e6)


def test_request_size_counts_utf8_bytes():
    request = LLMRequest(
        purpose="extract",
        prompt_version="v",
        model=HAIKU,
        system="é",
        user="日本",
        schema={},
        max_tokens=1,
        effort="low",
    )
    assert request.size_bytes() == 2 + 6 + 2  # "{}" for the schema
