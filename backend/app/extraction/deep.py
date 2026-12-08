"""Deep extraction: method steps, findings and limitations from a paper's passages (A4.5).

`deep_extract` is contract CC8 (`docs/PHASE_8_LEARNING_A4_CONTRACT.md` section 9; plan
sections 3.2 and 7). Its input is any list of passages (`PassageInput`: an id, a section path
and the stored text), so the evaluator can pass SciREX documents as well as a paper's stored
full text. The prompt (`deep_extract_v1`), the reply schema and the grounding are the same for
both.

**Input.** Passages are sent in the order given, whole, until the next one would take the
prompt copies over `settings.deep_extraction_max_input_bytes` (UTF-8 bytes of passage text);
the rest are not sent. Each is a prompt copy (`app.learn.spans.prompt_copy`: one line, control
and format characters removed, any `<passage`/`<passages` tag inside it defused) between
`<passage id="..." section="...">` and `</passage>`, all inside `<passages>`. The document
records how many passages were sent and how many there were.

# contract: plan section 7 says "capped by a byte budget section by section"; this module keeps
# the passages in their given (section) order and sends whole passages only, stopping at the
# first that does not fit, so a section is never reordered or cut inside a passage.

**Repair ladder** (the Phase 4 ladder, `app.extraction.extractor`): at most two logical calls
(`deep_extract`, then `deep_extract_repair`). A reply that is not valid JSON or breaks the
schema gets one repair call naming where it broke (never quoting it); a `max_tokens` stop gets
one more call with the original message; a refusal gets none. A second bad reply, or a refusal,
is `failed` (cached by the stage, like a Phase 4 failure). Transport failures, an exhausted
budget, a fatal provider error and a stopped job propagate: they say nothing about the paper.

**Grounding** (contract 5.1, 5.2 through `app.learn.spans`). Each item is kept only when:

1. its `passage_id` names a passage that was sent (else dropped, `unknown_passage`);
2. its quote is found in that passage's stored text (whitespace-normalised, every other
   character equal; `span`), covers whole sentences (`quote_boundary`) and is at most 450
   characters after whitespace normalisation (`quote_length`);
3. every number token of its `text` or `statement` is a number token of the quote (`number`).

The stored item carries the stored span (`passage.text[char_start:char_end]`) as its quote and
the offsets. A finding's `method`, `dataset`, `metric` and `value` are kept only when they occur
in the quote as written (whitespace-normalised, case-sensitive, not inside a longer run of
letters or digits); a field that does not is set to null and listed in `dropped` (CC8: "each as
written in its quote (or null)"). `condition` is kept as written. Nothing is reworded.

# contract: CC8 and plan 3.2 name "the contract's span rule"; this module reads it as the whole
# of 5.2's Match, Length and Whole-sentence rules (not the per-lesson caps, which are display
# rules), plus 5.3's number rule for the item's own sentence.

**Status.** `ok` when at least one item is kept; `unusable` when the reply was usable but no
item survived grounding (the document lists what was dropped); `failed` as above, with no
document.

**The document** (stored in `deep_insights.document`; `app.pipeline.course_inputs` reads
`findings[i]["method"]` and `["dataset"]`, a test pins the two in step):

    {"method_steps": [{"text", "quote", "passage_id", "section", "char_start", "char_end"}],
     "findings": [{"statement", "quote", "passage_id", "section", "char_start", "char_end",
                   "method", "dataset", "metric", "value", "condition"}],
     "limitations": [{"text", "quote", "passage_id", "section", "char_start", "char_end"}],
     "dropped": [{"list", "index", "rule"} | {"list", "index", "field", "rule"}],
     "passages_sent": int, "passages_total": int}

Dependency rule: may import `app.extraction.*`, `app.llm.*`, `app.config` and `app.learn.spans`
(the one `app.learn` module it may use); never storage.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from app.config import Settings
from app.extraction.extractor import ExtractionUsage
from app.learn import spans
from app.llm.client import Completion
from app.llm.prompts.registry import Prompt, deep_extract_prompt
from app.llm.schema import provider_schema
from app.llm.types import LLMRequest, UnusableReply, UnusableStatus

PURPOSE_DEEP = "deep_extract"
PURPOSE_DEEP_REPAIR = "deep_extract_repair"
DEEP_PURPOSES = frozenset({PURPOSE_DEEP, PURPOSE_DEEP_REPAIR})
MAX_LOGICAL_CALLS = 2
MAX_STEPS = 12
MAX_FINDINGS = 12
MAX_LIMITATIONS = 8
MAX_SECTION_CHARS = 200
MAX_FAULTS = 10
TAGS = ("passage", "passages")

_FENCE = re.compile(r"\A\s*```[A-Za-z0-9_-]*[ \t]*\n?(?P<body>.*?)\n?[ \t]*```\s*\Z", re.DOTALL)
_ALNUM_EDGE = re.compile(r"[^\W_]")

DeepStatus = Literal["ok", "unusable", "failed"]
FIELDS = ("method", "dataset", "metric", "value")


# ------------------------------------------------------------------------------ input
@dataclass(frozen=True)
class PassageInput:
    """One passage (CC8): an id, its section path and its stored text (never a sanitised
    copy). The id is any string: a stored passage id, or a SciREX paragraph's."""

    id: str
    section: str
    text: str


# ----------------------------------------------------------------------- reply schema
Sentence = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Quote = Annotated[str, StringConstraints(min_length=1, max_length=2000)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Ref = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DeepItemOut(_Strict):
    text: Sentence
    quote: Quote
    passage_id: Ref


class DeepFindingOut(_Strict):
    statement: Sentence
    quote: Quote
    passage_id: Ref
    method: Short | None
    dataset: Short | None
    metric: Short | None
    value: Short | None
    condition: Short | None


class DeepExtractionOutput(_Strict):
    method_steps: Annotated[list[DeepItemOut], Field(max_length=MAX_STEPS)]
    findings: Annotated[list[DeepFindingOut], Field(max_length=MAX_FINDINGS)]
    limitations: Annotated[list[DeepItemOut], Field(max_length=MAX_LIMITATIONS)]


def parse_output(text: str) -> DeepExtractionOutput:
    """The reply as `DeepExtractionOutput`, or `ValueError` naming only where it broke."""
    fenced = _FENCE.match(text)
    try:
        return DeepExtractionOutput.model_validate_json(fenced.group("body") if fenced else text)
    except ValidationError as exc:
        raise ValueError(fault_places(exc)) from None


def fault_places(exc: ValidationError) -> str:
    """Where a reply broke the schema and why, quoting none of its text."""
    places = []
    for error in exc.errors()[:MAX_FAULTS]:
        where = ".".join(str(part) for part in error["loc"]) or "(top level)"
        places.append(f"{where}: {error['type']}")
    return "the reply does not match the required shape (" + "; ".join(places) + ")"


# ---------------------------------------------------------------------------- result
@dataclass(frozen=True)
class DeepInsight:
    """CC8's result. `document` is None only when `status` is `failed`."""

    status: DeepStatus
    document: dict[str, Any] | None
    model: str  # the ledger identity the calls were recorded under (the cache key's model)
    usage: ExtractionUsage
    repaired: bool = False
    reason: UnusableStatus | None = None  # how the last call of a failed extraction ended
    detail: str | None = None


class Completer(Protocol):
    """The part of `LLMClient` deep extraction needs."""

    def ledger_model(self, model: str) -> str: ...

    async def complete_json(
        self, request: LLMRequest, parse: Callable[[str], DeepExtractionOutput]
    ) -> Completion[DeepExtractionOutput]: ...


# ------------------------------------------------------------------------- rendering
def select_passages(passages: Sequence[PassageInput], budget: int) -> list[PassageInput]:
    """Whole passages in the given order until the next would exceed `budget` bytes."""
    chosen: list[PassageInput] = []
    used = 0
    for passage in passages:
        size = len(spans.prompt_copy(passage.text, len(passage.text), tags=TAGS).encode("utf-8"))
        if used + size > budget:
            break
        chosen.append(passage)
        used += size
    return chosen


def _attr(value: str, cap: int) -> str:
    return spans.prompt_copy(value, cap, tags=TAGS).replace('"', "'")


def render_passages(passages: Sequence[PassageInput]) -> str:
    """The user message: each passage's prompt copy inside its tag (module docstring)."""
    lines = ["<passages>"]
    for p in passages:
        lines.append(
            f'<passage id="{_attr(p.id, 40)}" section="{_attr(p.section, MAX_SECTION_CHARS)}">'
        )
        lines.append(spans.prompt_copy(p.text, len(p.text), tags=TAGS))
        lines.append("</passage>")
    lines.append("</passages>")
    return "\n".join(lines)


def render_repair(first_user: str, error: str) -> str:
    return (
        f"{first_user}\n\n"
        "Your previous reply was rejected by the program that checks it.\n"
        f"Problem: {error[:2000]}\n"
        "Return the corrected JSON object only. Keep every rule, quote the passages exactly, "
        "and leave out anything the passages do not support."
    )


# ------------------------------------------------------------------------- grounding
def _in_quote(value: str, quote: str) -> bool:
    """`value` occurs in `quote` as written, not inside a longer run of letters or digits."""
    needle = spans.normalise_ws(value)
    hay = spans.normalise_ws(quote)
    if not needle:
        return False
    at = hay.find(needle)
    while at != -1:
        before = hay[at - 1] if at > 0 else ""
        after = hay[at + len(needle)] if at + len(needle) < len(hay) else ""
        edge_ok = not (
            (before and _ALNUM_EDGE.match(before) and _ALNUM_EDGE.match(needle[0]))
            or (after and _ALNUM_EDGE.match(after) and _ALNUM_EDGE.match(needle[-1]))
        )
        if edge_ok:
            return True
        at = hay.find(needle, at + 1)
    return False


def _numbers_ok(sentence: str, quote: str) -> bool:
    allowed = {spans.number_key(t) for t in spans.number_tokens(quote)}
    return all(spans.number_key(t) in allowed for t in spans.number_tokens(sentence))


def _span(
    item: DeepItemOut | DeepFindingOut, sentence: str, by_id: Mapping[str, PassageInput]
) -> tuple[dict[str, Any] | None, str | None]:
    """The grounded core of an item, or None and the rule that dropped it."""
    passage = by_id.get(item.passage_id)
    if passage is None:
        return None, "unknown_passage"
    located = spans.locate_quote(item.quote, passage.text, whole_sentences=True)
    if located is None:
        anywhere = spans.locate_quote(item.quote, passage.text)
        return None, "quote_boundary" if anywhere is not None else "span"
    start, end = located
    quote = passage.text[start:end]
    if not spans.quote_length_ok(quote):
        return None, "quote_length"
    if not _numbers_ok(sentence, quote):
        return None, "number"
    return {
        "quote": quote,
        "passage_id": passage.id,
        "section": passage.section,
        "char_start": start,
        "char_end": end,
    }, None


def ground(
    output: DeepExtractionOutput, passages: Sequence[PassageInput], *, total: int
) -> tuple[DeepStatus, dict[str, Any]]:
    """The grounded document (module docstring) and `ok` or `unusable`."""
    by_id = {p.id: p for p in passages}
    dropped: list[dict[str, Any]] = []
    doc: dict[str, Any] = {"method_steps": [], "findings": [], "limitations": []}
    for name in ("method_steps", "limitations"):
        items: list[DeepItemOut] = getattr(output, name)
        for index, item in enumerate(items):
            core, rule = _span(item, item.text, by_id)
            if core is None:
                dropped.append({"list": name, "index": index, "rule": rule})
                continue
            doc[name].append({"text": item.text, **core})
    for index, finding in enumerate(output.findings):
        core, rule = _span(finding, finding.statement, by_id)
        if core is None:
            dropped.append({"list": "findings", "index": index, "rule": rule})
            continue
        kept: dict[str, Any] = {"statement": finding.statement, **core}
        for field in FIELDS:
            value = getattr(finding, field)
            if value is not None and not _in_quote(value, core["quote"]):
                dropped.append(
                    {"list": "findings", "index": index, "field": field, "rule": "not_in_quote"}
                )
                value = None
            kept[field] = value
        kept["condition"] = finding.condition
        doc["findings"].append(kept)
    doc["dropped"] = dropped
    doc["passages_sent"] = len(passages)
    doc["passages_total"] = total
    usable = any(doc[name] for name in ("method_steps", "findings", "limitations"))
    return ("ok" if usable else "unusable"), doc


# ----------------------------------------------------------------------------- the call
async def deep_extract(
    passages: Sequence[PassageInput],
    *,
    client: Completer,
    settings: Settings,
    paper_id: str | None = None,
    fixture_key: str | None = None,
    prompt: Prompt | None = None,
) -> DeepInsight:
    """CC8 (module docstring). `paper_id` (a stored paper) is recorded on every request and
    names its fixture; `fixture_key` names it for passages that are not a stored paper.

    Raises `ValueError` for an empty passage list or one that does not fit the byte budget,
    and whatever the client raises when a call cannot be made (`BudgetExhausted`,
    `TransportExhausted`, `FatalProviderError`, job errors): those are not results."""
    if not passages:
        raise ValueError("deep extraction needs at least one passage")
    if len({p.id for p in passages}) != len(passages):
        raise ValueError("passage ids must be distinct")
    sent = select_passages(passages, settings.deep_extraction_max_input_bytes)
    if not sent:
        raise ValueError("the first passage alone exceeds deep_extraction_max_input_bytes")
    prompt = prompt or deep_extract_prompt()
    schema = provider_schema(DeepExtractionOutput)
    model = client.ledger_model(settings.deep_extraction_model)
    calls = 0
    input_tokens = output_tokens = 0
    cost = 0.0

    def usage() -> ExtractionUsage:
        return ExtractionUsage(calls, input_tokens, output_tokens, cost)

    first_user = render_passages(sent)
    user, purpose = first_user, PURPOSE_DEEP
    while True:
        calls += 1
        request = LLMRequest(
            purpose=purpose,
            prompt_version=prompt.version,
            model=settings.deep_extraction_model,
            system=prompt.text,
            user=user,
            schema=schema,
            max_tokens=settings.deep_extraction_max_tokens,
            effort=settings.deep_extraction_effort,
            paper_id=paper_id,
            fixture_key=fixture_key,
        )
        try:
            completion = await client.complete_json(request, parse_output)
        except UnusableReply as bad:
            input_tokens += bad.usage.prompt_tokens
            output_tokens += bad.usage.output_tokens
            cost += bad.cost_usd
            if bad.status == "refused" or calls >= MAX_LOGICAL_CALLS:
                return DeepInsight(
                    "failed", None, model, usage(), calls > 1, bad.status, bad.detail[:500]
                )
            if bad.status == "truncated":
                user = first_user
            else:
                user = render_repair(first_user, bad.detail)
            purpose = PURPOSE_DEEP_REPAIR
            continue
        input_tokens += completion.usage.prompt_tokens
        output_tokens += completion.usage.output_tokens
        cost += completion.cost_usd
        status, document = ground(completion.value, sent, total=len(passages))
        return DeepInsight(status, document, model, usage(), calls > 1)
