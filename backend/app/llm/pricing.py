"""Model prices and request cost (decision D7).

Prices are USD per million tokens, checked against Anthropic's pricing page on
2026-10-31 (https://platform.claude.com/docs/en/about-claude/pricing). Re-check them when
the model changes. Thinking tokens are billed as output and already sit inside
`output_tokens`. An unknown model is an error: its cost is never recorded as 0.

Fixture identities (`fixture/<model>`) and offline ones (`offline/<model>`, the refusing
provider of zero-spend builds) cost a known 0: nothing was sent.

Dependency rule: may import only `app.llm.*` and `app.config`.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.llm.types import TokenUsage

FIXTURE_PREFIX = "fixture/"
OFFLINE_PREFIX = "offline/"
_FREE_PREFIXES = (FIXTURE_PREFIX, OFFLINE_PREFIX)
PRICES_CHECKED_ON = "2026-10-31"
_PER_TOKEN = 1_000_000


@dataclass(frozen=True)
class Rates:
    """USD per million tokens, for one prompt-length tier."""

    input: float
    output: float
    cache_write_5m: float
    cache_write_1h: float
    cache_read: float

    @property
    def max_input(self) -> float:
        """The dearest way an input token can be billed."""
        return max(self.input, self.cache_write_5m, self.cache_write_1h, self.cache_read)


@dataclass(frozen=True)
class ModelPrice:
    standard: Rates
    long_prompt: Rates  # prompts over `long_prompt_over` tokens
    long_prompt_over: int

    def rates(self, prompt_tokens: int) -> Rates:
        return self.long_prompt if prompt_tokens > self.long_prompt_over else self.standard


PRICES: dict[str, ModelPrice] = {
    "claude-haiku-5-5": ModelPrice(
        standard=Rates(
            input=0.10, output=0.50, cache_write_5m=0.125, cache_write_1h=0.20, cache_read=0.01
        ),
        long_prompt=Rates(
            input=0.50, output=2.50, cache_write_5m=0.625, cache_write_1h=1.00, cache_read=0.05
        ),
        long_prompt_over=100_000,
    ),
}


class UnknownModelPrice(KeyError):
    """No price is known for this model, so no cost can be computed or bounded."""


def _price(model: str) -> ModelPrice:
    try:
        return PRICES[model]
    except KeyError:
        raise UnknownModelPrice(f"no price is recorded for model {model!r}") from None


def cost_usd(model: str, usage: TokenUsage) -> float:
    """The cost of one answered request."""
    if model.startswith(_FREE_PREFIXES):
        return 0.0
    rates = _price(model).rates(usage.prompt_tokens)
    total = (
        usage.input_tokens * rates.input
        + usage.output_tokens * rates.output
        + usage.cache_write_5m_tokens * rates.cache_write_5m
        + usage.cache_write_1h_tokens * rates.cache_write_1h
        + usage.cache_read_tokens * rates.cache_read
    )
    return total / _PER_TOKEN


def worst_case_usd(model: str, input_bytes: int, max_tokens: int) -> float:
    """An upper bound on what one request can cost, known before it is sent (C4).

    A token is at least one byte, so `input_bytes` bounds the prompt tokens; the tier is
    chosen from that bound, and every input token is priced at the dearest input rate.
    Output, thinking included, cannot exceed `max_tokens`.
    """
    if model.startswith(_FREE_PREFIXES):
        return 0.0
    rates = _price(model).rates(input_bytes)
    return (input_bytes * rates.max_input + max_tokens * rates.output) / _PER_TOKEN
