"""Extract one paper's insight: call the model, validate, repair once, ground (plan 10.4).

The ladder allows at most two logical calls per paper (transport retries inside a call are
the client's business and are counted by the ledger, not here):

- A reply that is not valid JSON, or breaks the schema, gets one repair call that shows the
  model its own rejected output and the error. Code fences around the JSON are stripped
  before parsing, so they never cost a repair.
- A reply cut off at `max_tokens` gets one more call with the original request.
- A refusal gets no repair: it is a property of the paper, and asking again will not help.
- A second bad reply is a failure the caller may cache; the paper does not get a third try.

Grounding then keeps what the paper supports and drops the rest (`ground`). Failures that
say nothing about the paper (transport errors, an exhausted budget, a stopped job)
propagate as exceptions and are never reported as an `ExtractionFailed`.

The extractor never touches the database. Dependency rule: may import `app.extraction.*`,
`app.llm.*` and `app.config`, never storage.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from app.extraction.grounding import GroundedInsight, ground
from app.extraction.schemas import ExtractionOutput
from app.llm.client import Completion
from app.llm.prompts.registry import Prompt
from app.llm.schema import provider_schema
from app.llm.types import Effort, LLMRequest, UnusableReply, UnusableStatus

PURPOSE_EXTRACT = "extract"
PURPOSE_REPAIR = "extract_repair"
MAX_LOGICAL_CALLS = 2
MAX_ERROR_CHARS = 2000  # of a validation error shown to the model in a repair call

_FENCE = re.compile(r"\A\s*```[A-Za-z0-9_-]*[ \t]*\n?(?P<body>.*?)\n?[ \t]*```\s*\Z", re.DOTALL)
_PAPER_TAG = re.compile(r"<(/?)\s*paper\b", re.IGNORECASE)

FailureReason = UnusableStatus


@dataclass(frozen=True)
class PaperText:
    paper_id: str
    title: str
    abstract: str


@dataclass(frozen=True)
class ExtractionUsage:
    """Everything the paper's logical calls used, failed ones included."""

    logical_calls: int
    input_tokens: int  # all prompt tokens, cached or not
    output_tokens: int  # thinking included
    cost_usd: float


@dataclass(frozen=True)
class Extracted:
    paper_id: str
    insight: GroundedInsight  # `insight.usable` says whether it is worth keeping as `ok`
    usage: ExtractionUsage
    repaired: bool  # the first reply was rejected and the repair call produced this one
    model: str  # the ledger identity the calls were recorded under


@dataclass(frozen=True)
class ExtractionFailed:
    paper_id: str
    reason: FailureReason  # how the last call ended
    detail: str
    usage: ExtractionUsage
    model: str


ExtractionResult = Extracted | ExtractionFailed


class Completer(Protocol):
    """The part of `LLMClient` the extractor needs."""

    def ledger_model(self, model: str) -> str: ...

    async def complete_json(
        self, request: LLMRequest, parse: Callable[[str], ExtractionOutput]
    ) -> Completion[ExtractionOutput]: ...


def parse_output(text: str) -> ExtractionOutput:
    """Parse and validate a reply, accepting JSON wrapped in a markdown code fence.

    Raises `ValueError` (pydantic's `ValidationError` is one) for anything else.
    """
    fenced = _FENCE.match(text)
    return ExtractionOutput.model_validate_json(fenced.group("body") if fenced else text)


def render_paper(paper: PaperText) -> str:
    """The user message: the paper's text between `<paper>` tags.

    A `<paper>` or `</paper>` tag inside the title or abstract is defused with a space
    (`< /paper>`), so the text cannot close the block early and pose as instructions. A
    quote that spans the changed spot will not be found in the real text and is dropped.
    """

    def defuse(text: str) -> str:
        return _PAPER_TAG.sub(lambda m: f"< {m.group(1)}paper", text)

    return f"<paper>\nTitle: {defuse(paper.title)}\n\nAbstract: {defuse(paper.abstract)}\n</paper>"


def render_repair(paper: PaperText, rejected: str, error: str) -> str:
    """The user message of a repair call: the original input, the rejected reply and why."""
    return (
        f"{render_paper(paper)}\n\n"
        "Your previous reply was rejected.\n\n"
        f"<rejected_reply>\n{rejected}\n</rejected_reply>\n\n"
        f"<error>\n{error[:MAX_ERROR_CHARS]}\n</error>\n\n"
        "Return the corrected JSON object only. Keep every rule above, quote the text "
        "exactly, and return null or an empty list for anything the text does not support."
    )


def second_call_message(paper: PaperText, bad: UnusableReply, original_user: str) -> str:
    """What to say on the second call. A truncated reply has nothing to correct, so the
    original request is sent again; an invalid one is shown its rejected output."""
    if bad.status == "truncated":
        return original_user
    return render_repair(paper, bad.text, bad.detail)


class Extractor:
    def __init__(
        self,
        client: Completer,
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
        self._schema = provider_schema(ExtractionOutput)

    @property
    def ledger_model(self) -> str:
        """The model identity recorded in the ledger and used in insight cache keys."""
        return self._client.ledger_model(self._model)

    async def extract(self, paper: PaperText) -> ExtractionResult:
        """Extract one paper. Raises whatever the client raises when a call cannot be made
        (`BudgetExhausted`, `TransportExhausted`, `FatalProviderError`, job errors): those
        say nothing about the paper, so they are not turned into a result."""
        model = self.ledger_model
        calls = 0
        input_tokens = output_tokens = 0
        cost = 0.0

        def usage() -> ExtractionUsage:
            return ExtractionUsage(calls, input_tokens, output_tokens, cost)

        first_user = render_paper(paper)
        user, purpose = first_user, PURPOSE_EXTRACT
        while True:
            calls += 1
            try:
                completion = await self._client.complete_json(
                    self._request(paper, purpose, user), parse_output
                )
            except UnusableReply as bad:
                input_tokens += bad.usage.prompt_tokens
                output_tokens += bad.usage.output_tokens
                cost += bad.cost_usd
                if bad.status == "refused" or calls >= MAX_LOGICAL_CALLS:
                    return ExtractionFailed(paper.paper_id, bad.status, bad.detail, usage(), model)
                user, purpose = second_call_message(paper, bad, first_user), PURPOSE_REPAIR
                continue
            input_tokens += completion.usage.prompt_tokens
            output_tokens += completion.usage.output_tokens
            cost += completion.cost_usd
            insight = ground(completion.value, title=paper.title, abstract=paper.abstract)
            return Extracted(paper.paper_id, insight, usage(), calls > 1, model)

    def _request(self, paper: PaperText, purpose: str, user: str) -> LLMRequest:
        return LLMRequest(
            purpose=purpose,
            prompt_version=self._prompt.version,
            model=self._model,
            system=self._prompt.text,
            user=user,
            schema=self._schema,
            max_tokens=self._max_tokens,
            effort=self._effort,
            paper_id=paper.paper_id,
        )
