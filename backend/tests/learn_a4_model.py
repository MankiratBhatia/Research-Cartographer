"""Helpers for the A4.5 model-side tests: a scripted provider (answers from a function of the
request, never a network), clients over an in-memory ledger, and reply builders. Every ledger
identity is `fixture/<model>`, priced at a known 0."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from app.llm.client import LLMClient
from app.llm.ledger import BudgetPolicy, InMemoryLedger
from app.llm.pricing import FIXTURE_PREFIX
from app.llm.types import LLMRequest, ProviderError, ProviderReply, TokenUsage

Answer = dict[str, Any] | ProviderReply | Exception


class Scripted:
    """A `Provider` whose replies come from `answer(request)`: a JSON object, a raw
    `ProviderReply`, or an exception to raise. Records every request it is sent."""

    name = "scripted"

    def __init__(self, answer: Callable[[LLMRequest], Answer]) -> None:
        self.answer = answer
        self.requests: list[LLMRequest] = []

    def ledger_model(self, model: str) -> str:
        return f"{FIXTURE_PREFIX}{model}"

    async def send(self, request: LLMRequest) -> ProviderReply:
        self.requests.append(request)
        out = self.answer(request)
        if isinstance(out, Exception):
            raise out
        if isinstance(out, ProviderReply):
            return out
        return ProviderReply(json.dumps(out), "end_turn", TokenUsage(10, 5))


def queue(*answers: Answer) -> Callable[[LLMRequest], Answer]:
    """Answers in order, one per request."""
    pending = list(answers)

    def answer(request: LLMRequest) -> Answer:
        if not pending:
            raise AssertionError(f"no scripted answer left for {request.purpose}")
        return pending.pop(0)

    return answer


def client(provider: Any, *, max_requests: int = 60) -> tuple[LLMClient, InMemoryLedger]:
    ledger = InMemoryLedger(
        BudgetPolicy(max_requests=max_requests, max_cost_inr=25.0, usd_to_inr=90.0)
    )
    return LLMClient(provider, ledger, concurrency=1), ledger


def refusal() -> ProviderReply:
    return ProviderReply("", "refusal", TokenUsage(3, 0))


def truncated(text: str = '{"parts": [') -> ProviderReply:
    return ProviderReply(text, "max_tokens", TokenUsage(3, 100))


def invalid(text: str = "{not json") -> ProviderReply:
    return ProviderReply(text, "end_turn", TokenUsage(3, 2))


def transport() -> ProviderError:
    """A 429 asking for longer than the client waits: `TransportExhausted` at once, no sleep."""
    return ProviderError(
        "rate_limited", "slow down", retryable=True, http_status=429, retry_after=600.0
    )


def fatal() -> ProviderError:
    return ProviderError("client_error", "bad request", retryable=False, http_status=400)


# --------------------------------------------------------------------- reply builders
_EMPTY_BLOCK: dict[str, Any] = {
    "sentences": [],
    "header": [],
    "rows": [],
    "diagram_type": None,
    "nodes": [],
    "edges": [],
    "question": None,
    "answer": None,
    "check_kind": None,
    "belief": None,
    "correction": None,
    "lines": [],
    "source": None,
    "quote": None,
    "short_name": None,
    "paper_id": None,
    "fields": [],
    "rule": None,
    "query": None,
}


def block(kind: str, label: str = "teaching", layer: str = "core", **fields: Any) -> dict[str, Any]:
    return {**_EMPTY_BLOCK, "kind": kind, "label": label, "layer": layer, **fields}


def lesson_reply(title: str, *blocks: dict[str, Any]) -> dict[str, Any]:
    return {"title": title, "blocks": list(blocks)}


def plan_reply(parts: dict[str, list[tuple[str, str, list[str], list[str]]]]) -> dict[str, Any]:
    """`{part: [(key, title, concept_ids, prerequisites), ...]}`; every aim is the title's."""
    return {
        "parts": [
            {
                "part": part,
                "lessons": [
                    {
                        "key": key,
                        "title": title,
                        "concept_ids": concepts,
                        "prerequisites": prereqs,
                        "aim": f"Learn {title.lower()}.",
                    }
                    for key, title, concepts, prereqs in lessons
                ],
            }
            for part, lessons in parts.items()
        ]
    }


_ITEM = re.compile(r"^(SENTENCE|CLAIM) (\d+):", re.MULTILINE)
_PASSAGE = re.compile(r"^  PASSAGE (\d+):", re.MULTILINE)


def count_items(user: str) -> tuple[int, int]:
    """Sentences and claims in a checker request."""
    found = _ITEM.findall(user)
    return (
        sum(1 for kind, _ in found if kind == "SENTENCE"),
        sum(1 for kind, _ in found if kind == "CLAIM"),
    )


def check_reply(
    user: str,
    *,
    verdict: str = "no_relevant_passage",
    passage_id: int | None = None,
    reference_quote: str | None = None,
    states_it: bool = True,
) -> dict[str, Any]:
    """One answer for every item of a checker request: the same verdict for every sentence."""
    sentences, claims = count_items(user)
    return {
        "sentences": [
            {
                "sentence": n,
                "verdict": verdict,
                "passage_id": passage_id if verdict == "supports" else None,
                "reference_quote": reference_quote if verdict == "supports" else None,
            }
            for n in range(1, sentences + 1)
        ],
        "claims": [{"claim": n, "states_it": states_it} for n in range(1, claims + 1)],
    }
