"""The support checker (`check_v1`): one call per lesson, judged from passages only (A4.5).

Plan sections 3.1, 3.4 (plan 13.1 kept), 5 (step 5) and 7; contract 5.8. The checker is a
separate call with its own prompt. It sees only, for each Teaching sentence the verifier sends
to the support check, the sentence and its retrieved reference passages
(`VerifiedLesson.teaching_items`), and for each Research claim that passed the code checks, the
claim and its quote (`VerifiedLesson.research_items`): never the lesson's title, aim, other
blocks, research packets or the writer's brief.

**Input**, between `<<<BEGIN ITEMS>>>` and `<<<END ITEMS>>>`: numbered sentences, each followed
by its passages (`PASSAGE <id>: <text>`) or `(no passages)`, then numbered claims, each followed
by its quote. Every string is a prompt copy (`app.learn.spans.prompt_copy`, one line, no
control or format character, no marker run). A lesson with no such sentence and no claim sends
no request.

**Structure** (`parse`; a fault makes the reply unusable): a `CheckReply` with exactly one
verdict for every sentence number and one answer for every claim number, no other numbers, and a
`passage_id` with every `supports` verdict. The passage named is not checked here: the stage's
`app.learn.verify.apply_checks` discards a `supports` on a passage off the allow-list
(`not_allow_listed`) or not among the sentence's candidates (`not_retrieved`, contract 12, C4).

**Outcome** (`app.learn.verify.CheckOutcome`): each sentence's verdict by its address; a
`supports` verdict's `reference_quote` is kept with the offsets of its first occurrence in the
named passage's stored text (`spans.locate_quote`, preferring whole sentences) when that passage
is one of the sentence's candidates, else dropped (the verifier checks a kept quote against
contract 5.2 and removes it if it fails). Every claim answered `states_it: false` is in
`not_stated`.

**Failures.** One logical call, no retry (contract CC7 names no check retry): an unusable reply
(invalid, truncated, refused), `TransportExhausted` or `BudgetExhausted` give the **fallback**:
no verdict (`outcome` None), so every Teaching sentence stays "standard, not checked" and every
claim stays on the code checks alone. Anything else (a fatal provider error, a stopped job, a
fixture error, cancellation) propagates.

Dependency rule: `app.learn.*`, `app.llm.*`, the standard library and Pydantic (one of the three
`app.learn` modules that may import `app.llm`, plan section 3.1).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, StringConstraints, ValidationError

from app.learn import spans
from app.learn.blocks import Verdict
from app.learn.retrieve import Candidate
from app.learn.verify import Address, CheckOutcome, SentenceCheck, VerifiedLesson
from app.llm.client import Completion
from app.llm.prompts.registry import Prompt
from app.llm.schema import provider_schema
from app.llm.types import (
    BudgetExhausted,
    Effort,
    LLMRequest,
    TransportExhausted,
    UnusableReply,
)

PURPOSE_CHECK = "check"
_CAP_TEXT = 4000
_CAP_SENTENCE = 1000
_MAX_FAULTS = 12

_FENCE = re.compile(r"\A\s*```[A-Za-z0-9_-]*[ \t]*\n?(?P<body>.*?)\n?[ \t]*```\s*\Z", re.DOTALL)


# ----------------------------------------------------------------------- reply schema
class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SentenceVerdictOut(_Strict):
    sentence: int
    verdict: Verdict
    passage_id: int | None
    reference_quote: Annotated[str, StringConstraints(max_length=2000)] | None


class ClaimVerdictOut(_Strict):
    claim: int
    states_it: bool


class CheckReply(_Strict):
    sentences: list[SentenceVerdictOut]
    claims: list[ClaimVerdictOut]


# ------------------------------------------------------------------------------ input
@dataclass(frozen=True)
class CheckItems:
    teaching: tuple[tuple[Address, str, tuple[Candidate, ...]], ...]
    research: tuple[tuple[Address, str, str], ...]

    @classmethod
    def of(cls, lesson: VerifiedLesson) -> CheckItems:
        return cls(
            teaching=tuple((a, t, tuple(c)) for a, t, c in lesson.teaching_items()),
            research=tuple(lesson.research_items()),
        )

    @property
    def empty(self) -> bool:
        return not self.teaching and not self.research


def _line(text: str, cap: int) -> str:
    return spans.prompt_copy(text, cap, tags=()) or "(empty)"


def render_items(items: CheckItems) -> str:
    """The user message (module docstring); the same items give the same bytes."""
    lines = ["<<<BEGIN ITEMS>>>"]
    for n, (_, sentence, candidates) in enumerate(items.teaching, start=1):
        lines.append(f"SENTENCE {n}: {_line(sentence, _CAP_SENTENCE)}")
        passages = [c for c in candidates if c.passage_id is not None]
        if not passages:
            lines.append("  (no passages)")
        for c in passages:
            lines.append(f"  PASSAGE {c.passage_id}: {_line(c.window, _CAP_TEXT)}")
    for n, (_, claim, quote) in enumerate(items.research, start=1):
        lines.append(f"CLAIM {n}: {_line(claim, _CAP_SENTENCE)}")
        lines.append(f"  QUOTE: {_line(quote, _CAP_TEXT)}")
    lines.append("<<<END ITEMS>>>")
    return "\n".join(lines)


# ------------------------------------------------------------------------- structure
def structural_faults(reply: CheckReply, *, sentences: int, claims: int) -> list[str]:
    faults: list[str] = []
    for name, numbers, expected in (
        ("sentence", [v.sentence for v in reply.sentences], sentences),
        ("claim", [c.claim for c in reply.claims], claims),
    ):
        wanted = set(range(1, expected + 1))
        missing = sorted(wanted - set(numbers))
        if missing:
            faults.append(f"missing {name} number(s): " + ", ".join(map(str, missing[:20])))
        extra = sorted(set(numbers) - wanted)
        if extra:
            faults.append(f"{name} number(s) not in the items: " + ", ".join(map(str, extra[:20])))
        repeated = sorted({n for n in numbers if numbers.count(n) > 1})
        if repeated:
            faults.append(f"{name} number(s) given twice: " + ", ".join(map(str, repeated[:20])))
    for v in reply.sentences:
        if v.verdict == "supports" and v.passage_id is None:
            faults.append(f"sentence {v.sentence}: a supports verdict needs a passage_id")
    return faults[:_MAX_FAULTS]


def make_parser(*, sentences: int, claims: int) -> Callable[[str], CheckReply]:
    def parse(text: str) -> CheckReply:
        fenced = _FENCE.match(text)
        try:
            reply = CheckReply.model_validate_json(fenced.group("body") if fenced else text)
        except ValidationError as exc:
            places = sorted({".".join(str(p) for p in e["loc"]) or "(top)" for e in exc.errors()})
            raise ValueError(
                "the reply is not a JSON object of the required shape (problems at: "
                + ", ".join(places[:_MAX_FAULTS])
                + ")"
            ) from None
        faults = structural_faults(reply, sentences=sentences, claims=claims)
        if faults:
            raise ValueError("; ".join(faults))
        return reply

    return parse


def to_outcome(reply: CheckReply, items: CheckItems) -> CheckOutcome:
    """The verdicts by address (module docstring)."""
    teaching: dict[Address, SentenceCheck] = {}
    for v in reply.sentences:
        address, _, candidates = items.teaching[v.sentence - 1]
        if v.verdict != "supports":
            teaching[address] = SentenceCheck(verdict=v.verdict)
            continue
        quote, start, end = None, None, None
        named = next((c for c in candidates if c.passage_id == v.passage_id), None)
        if named is not None and v.reference_quote:
            found = spans.locate_quote(
                v.reference_quote, named.text, whole_sentences=True
            ) or spans.locate_quote(v.reference_quote, named.text)
            if found is not None:
                start, end = found
                quote = named.text[start:end]
        teaching[address] = SentenceCheck(
            verdict="supports",
            passage_id=v.passage_id,
            reference_quote=quote,
            char_start=start,
            char_end=end,
        )
    not_stated = frozenset(items.research[c.claim - 1][0] for c in reply.claims if not c.states_it)
    return CheckOutcome(teaching=teaching, not_stated=not_stated)


# ---------------------------------------------------------------------------- outcome
@dataclass(frozen=True)
class CheckEvent:
    kind: Literal["unusable", "transport", "budget"]
    detail: str


@dataclass(frozen=True)
class CheckResult:
    outcome: CheckOutcome | None  # None: no verdict ("support not checked")
    requested: bool  # a call was attempted (False: the lesson had nothing to check)
    events: list[CheckEvent] = field(default_factory=list)


class CheckCompleter(Protocol):
    def ledger_model(self, model: str) -> str: ...

    async def complete_json(
        self, request: LLMRequest, parse: Callable[[str], CheckReply]
    ) -> Completion[CheckReply]: ...


class Checker:
    def __init__(
        self,
        client: CheckCompleter,
        prompt: Prompt,
        *,
        model: str,
        effort: Effort,
        max_tokens: int,
    ) -> None:
        self._client = client
        self._prompt = prompt
        self._model = model
        self._effort: Effort = effort
        self._max_tokens = max_tokens
        self._schema = provider_schema(CheckReply)

    @property
    def identity(self) -> str:
        return self._client.ledger_model(self._model)

    async def check(self, lesson: VerifiedLesson) -> CheckResult:
        """Contract 5.8 for one lesson (module docstring); `fixture_key` is `check:<key>`."""
        items = CheckItems.of(lesson)
        if items.empty:
            return CheckResult(None, requested=False)
        request = LLMRequest(
            purpose=PURPOSE_CHECK,
            prompt_version=self._prompt.version,
            model=self._model,
            system=self._prompt.text,
            user=render_items(items),
            schema=self._schema,
            max_tokens=self._max_tokens,
            effort=self._effort,
            fixture_key=f"check:{lesson.draft.key}",
        )
        parse = make_parser(sentences=len(items.teaching), claims=len(items.research))
        try:
            done = await self._client.complete_json(request, parse)
        except UnusableReply as bad:
            return CheckResult(None, True, [CheckEvent("unusable", bad.status)])
        except TransportExhausted as exc:
            return CheckResult(None, True, [CheckEvent("transport", str(exc))])
        except BudgetExhausted as exc:
            return CheckResult(None, True, [CheckEvent("budget", str(exc))])
        return CheckResult(to_outcome(done.value, items), True)
