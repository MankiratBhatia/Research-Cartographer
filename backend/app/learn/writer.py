"""The lesson writer (`lesson_v1`): a model writes one lesson's blocks from a brief (A4.5).

Plan sections 3.1, 5 (step 4) and 7. The writer's lesson is a `DraftLesson`, like a
development-session file: the same verifier, assembly and storage follow (plan 0.3, "one
pipeline for both writers"); only `writer` differs (the model's ledger identity).

**Input** (`LessonBrief`, the only thing the model sees), between `<<<BEGIN LESSON BRIEF>>>` and
`<<<END LESSON BRIEF>>>`: the lesson's key, title, aim, concept labels and its prerequisites with
their titles and aims; research packets (the top course-paper candidates retrieved for the
lesson, each with a reference: `p<passage id>` for a full-text passage, `a:<paper id>` for an
abstract sentence) and reference passages (`r<passage id>`). Every untrusted string is a prompt
copy (`app.learn.spans.prompt_copy`: one line, no control or format character, no marker run).

**Reply** (`LessonReply`): a title and 1 to 40 flat blocks; every field is present and unused
ones are null or empty. Kinds: `prose`, `steps`, `comparison`, `diagram`, `check`,
`misconception`, `code`, `research`, `metadata`, `computed`, `gap`. Code turns it into a
`DraftLesson` (`to_draft`): block ids `b1`, `b2`, ... in reply order; a research block's
`source` must be a research packet reference and its paper, passage and offsets come from that
packet (the offsets of the quote's first occurrence in the stored text, `spans.locate_quote`,
preferring one that covers whole sentences; a quote not found gets offsets 0 and 0, so the
verifier drops its claims with rule `span` and logs them). Any fault (an unknown kind or source,
a label the kind does not allow, a comparison row of the wrong length, a diagram edge to an
unknown node, an empty sentence, a title that is not plain text) makes the reply unusable
(`invalid_output`), naming only where it broke.

# contract: lesson_v1 offers no `example` or `widget` block: their inputs are free-form objects
# that a closed structured-output schema cannot carry. A later prompt version may add them with
# typed inputs. Metadata and gap sentences are never written by the model (contract 3.4, 5.7).
# contract: the writer's reply carries no prerequisites, so CC1's unknown-prerequisite rule for
# "a planner or writer reply" has nothing to act on here: a written lesson's prerequisites and
# concept ids are those of its outline entry (the planner's, or the library concept's).

**Calls and failures** (at most two logical calls, `lesson` then `lesson_repair`): an invalid
reply gets one repair naming its faults; a `max_tokens` stop one more call with the brief; a
refusal none. A second bad reply, a refusal, `TransportExhausted` or `BudgetExhausted` give the
**fallback**: no draft, and the stage stores the lesson unwritten and marked (CS18). Anything
else (a fatal provider error, a stopped job, a fixture error, cancellation) propagates.

Dependency rule: `app.learn.*`, `app.llm.*`, the standard library and Pydantic (one of the three
`app.learn` modules that may import `app.llm`, plan section 3.1).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from app.learn import spans
from app.learn.blocks import (
    CheckKind,
    ComputedRule,
    DiagramType,
    DraftLesson,
    Label,
    Layer,
    MetadataField,
)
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

PURPOSE_LESSON = "lesson"
PURPOSE_LESSON_REPAIR = "lesson_repair"
MAX_BLOCKS = 40
MAX_FAULTS = 12
_CAP_TEXT = 4000
_CAP_LINE = 300

WriterKind = Literal[
    "prose",
    "steps",
    "comparison",
    "diagram",
    "check",
    "misconception",
    "code",
    "research",
    "metadata",
    "computed",
    "gap",
]

_FENCE = re.compile(r"\A\s*```[A-Za-z0-9_-]*[ \t]*\n?(?P<body>.*?)\n?[ \t]*```\s*\Z", re.DOTALL)


# ------------------------------------------------------------------------------ input
@dataclass(frozen=True)
class PacketItem:
    """A retrieved candidate as the brief shows it. `text` is the stored container (passage
    text or whole abstract); `start`/`end` the window shown (the abstract sentence)."""

    ref: str  # "p<passage id>", "a:<paper id>" (research) or "r<passage id>" (reference)
    paper_id: str
    passage_id: int | None
    text: str
    start: int = 0
    end: int | None = None

    @property
    def window(self) -> str:
        return self.text[self.start : len(self.text) if self.end is None else self.end]


@dataclass(frozen=True)
class Prerequisite:
    key: str
    title: str
    aim: str


@dataclass(frozen=True)
class LessonBrief:
    key: str
    title: str
    aim: str
    concept_ids: tuple[str, ...]
    concept_labels: tuple[str, ...]
    prerequisites: tuple[Prerequisite, ...]
    research: tuple[PacketItem, ...]
    reference: tuple[PacketItem, ...]


def _line(text: str, cap: int = _CAP_LINE) -> str:
    return spans.prompt_copy(text, cap, tags=()) or "(none)"


def render_brief(brief: LessonBrief) -> str:
    """The user message (module docstring); the same brief gives the same bytes."""
    lines = ["<<<BEGIN LESSON BRIEF>>>", "LESSON"]
    lines.append(f"key: {_line(brief.key)}")
    lines.append(f"title: {_line(brief.title)}")
    lines.append(f"aim: {_line(brief.aim)}")
    lines.append("concepts: " + (", ".join(_line(c) for c in brief.concept_labels) or "(none)"))
    lines.append("PREREQUISITES (key | title | aim)")
    if not brief.prerequisites:
        lines.append("(none)")
    for p in brief.prerequisites:
        lines.append(f"{_line(p.key)} | {_line(p.title)} | {_line(p.aim)}")
    lines.append("RESEARCH PASSAGES (reference | paper | text)")
    if not brief.research:
        lines.append("(none)")
    for item in brief.research:
        lines.append(f"{item.ref} | {_line(item.paper_id)} | {_line(item.window, _CAP_TEXT)}")
    lines.append("REFERENCE PASSAGES (reference | text)")
    if not brief.reference:
        lines.append("(none)")
    for item in brief.reference:
        lines.append(f"{item.ref} | {_line(item.window, _CAP_TEXT)}")
    lines.append("<<<END LESSON BRIEF>>>")
    return "\n".join(lines)


# ----------------------------------------------------------------------- reply schema
class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


Str = Annotated[str, StringConstraints(max_length=2000)]


class NodeOut(_Strict):
    id: Annotated[str, StringConstraints(max_length=40)]
    text: Str


class EdgeOut(_Strict):
    source: Annotated[str, StringConstraints(max_length=40)]
    target: Annotated[str, StringConstraints(max_length=40)]
    text: Str | None


class BlockOut(_Strict):
    kind: WriterKind
    layer: Layer
    label: Label
    sentences: list[Str]
    header: list[Str]
    rows: list[list[Str]]
    diagram_type: DiagramType | None
    nodes: list[NodeOut]
    edges: list[EdgeOut]
    question: Str | None
    answer: Str | None
    check_kind: CheckKind | None
    belief: Str | None
    correction: Str | None
    lines: list[Str]
    source: Annotated[str, StringConstraints(max_length=60)] | None
    quote: Str | None
    short_name: Annotated[str, StringConstraints(max_length=120)] | None
    paper_id: Annotated[str, StringConstraints(max_length=40)] | None
    fields: list[MetadataField]
    rule: ComputedRule | None
    query: Annotated[str, StringConstraints(max_length=300)] | None


class LessonReply(_Strict):
    title: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    blocks: Annotated[list[BlockOut], Field(min_length=1, max_length=MAX_BLOCKS)]


# ------------------------------------------------------------------- reply -> draft
class ReplyFault(ValueError):
    """The reply cannot become a draft; the message quotes no reply text."""


def _locate(quote: str, text: str) -> tuple[int, int]:
    found = spans.locate_quote(quote, text, whole_sentences=True) or spans.locate_quote(quote, text)
    return found if found is not None else (0, 0)


def _block(index: int, block: BlockOut, sources: Mapping[str, PacketItem]) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": f"b{index + 1}",
        "layer": block.layer,
        "label": block.label,
        "kind": block.kind,
    }
    kind = block.kind
    if kind in ("prose", "steps"):
        return {**base, "sentences": list(block.sentences)}
    if kind == "comparison":
        return {**base, "header": list(block.header), "rows": [list(r) for r in block.rows]}
    if kind == "diagram":
        return {
            **base,
            "diagram_type": block.diagram_type,
            "nodes": [{"id": n.id, "text": n.text} for n in block.nodes],
            "edges": [{"from": e.source, "to": e.target, "text": e.text} for e in block.edges],
        }
    if kind == "check":
        return {
            **base,
            "question": block.question,
            "answer": block.answer,
            "check_kind": block.check_kind,
        }
    if kind == "misconception":
        return {**base, "belief": block.belief, "correction": block.correction}
    if kind == "code":
        return {**base, "lines": list(block.lines)}
    if kind == "metadata":
        return {**base, "paper_id": block.paper_id, "fields": list(block.fields)}
    if kind == "computed":
        sentences = list(block.sentences)
        return {**base, "rule": block.rule, "query": block.query, "sentences": sentences}
    if kind == "gap":
        return base
    # research
    item = sources.get(block.source or "")
    if item is None or item.ref.startswith("r"):
        raise ReplyFault(f"blocks.{index}.source: not a research passage reference of the brief")
    start, end = _locate(block.quote or "", item.text)
    return {
        **base,
        "paper_id": item.paper_id,
        "passage_id": item.passage_id,
        "abstract": item.passage_id is None,
        "char_start": start,
        "char_end": end,
        "quote": block.quote or "",
        "short_name": block.short_name,
        "sentences": list(block.sentences),
    }


def to_draft(
    reply: LessonReply, *, brief: LessonBrief, writer: str, prerequisites: Sequence[str]
) -> DraftLesson:
    """The reply as a `DraftLesson` (module docstring); `ReplyFault` when it cannot be one."""
    sources = {item.ref: item for item in brief.research}
    blocks = [_block(i, b, sources) for i, b in enumerate(reply.blocks)]
    try:
        return DraftLesson.model_validate(
            {
                "key": brief.key,
                "title": spans.normalise_ws(reply.title),
                "writer": writer,
                "concept_ids": list(brief.concept_ids),
                "prerequisites": list(prerequisites),
                "blocks": blocks,
            }
        )
    except ValidationError as exc:
        raise ReplyFault(_places(exc)) from None


def _places(exc: ValidationError) -> str:
    places = []
    for error in exc.errors()[:MAX_FAULTS]:
        where = ".".join(str(part) for part in error["loc"]) or "(top level)"
        places.append(f"{where}: {error['type']}")
    return "the reply does not make a valid lesson (" + "; ".join(places) + ")"


def make_parser(
    *, brief: LessonBrief, writer: str, prerequisites: Sequence[str]
) -> Callable[[str], DraftLesson]:
    def parse(text: str) -> DraftLesson:
        fenced = _FENCE.match(text)
        try:
            reply = LessonReply.model_validate_json(fenced.group("body") if fenced else text)
        except ValidationError as exc:
            raise ValueError(_places(exc)) from None
        return to_draft(reply, brief=brief, writer=writer, prerequisites=prerequisites)

    return parse


# ---------------------------------------------------------------------------- outcome
@dataclass(frozen=True)
class WriteEvent:
    call: str
    kind: Literal["unusable", "transport", "budget"]
    detail: str


@dataclass(frozen=True)
class WriteOutcome:
    draft: DraftLesson | None  # None: the lesson is unwritten (CS18)
    repaired: bool = False
    events: list[WriteEvent] = field(default_factory=list)


class LessonCompleter(Protocol):
    def ledger_model(self, model: str) -> str: ...

    async def complete_json(
        self, request: LLMRequest, parse: Callable[[str], DraftLesson]
    ) -> Completion[DraftLesson]: ...


class Writer:
    def __init__(
        self,
        client: LessonCompleter,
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
        self._schema = provider_schema(LessonReply)

    @property
    def identity(self) -> str:
        """The writer recorded on a written lesson: the model's ledger identity."""
        return self._client.ledger_model(self._model)

    def _request(self, purpose: str, user: str, key: str) -> LLMRequest:
        return LLMRequest(
            purpose=purpose,
            prompt_version=self._prompt.version,
            model=self._model,
            system=self._prompt.text,
            user=user,
            schema=self._schema,
            max_tokens=self._max_tokens,
            effort=self._effort,
            fixture_key=f"lesson:{key}",
        )

    async def write(self, brief: LessonBrief, *, prerequisites: Sequence[str]) -> WriteOutcome:
        """One lesson (module docstring); `fixture_key` is `lesson:<key>` (contract CC7)."""
        parse = make_parser(brief=brief, writer=self.identity, prerequisites=prerequisites)
        first_user = render_brief(brief)
        user, purpose = first_user, PURPOSE_LESSON
        events: list[WriteEvent] = []
        for call in (1, 2):
            try:
                done = await self._client.complete_json(
                    self._request(purpose, user, brief.key), parse
                )
            except UnusableReply as bad:
                events.append(WriteEvent(purpose, "unusable", bad.status))
                if bad.status == "refused" or call == 2:
                    return WriteOutcome(None, call > 1, events)
                if bad.status == "truncated":
                    user = first_user
                else:
                    user = (
                        f"{first_user}\n\nYour previous reply was rejected by the program that "
                        f"checks it: {bad.detail[:2000]}\nReturn the whole corrected lesson as "
                        "the JSON object only."
                    )
                purpose = PURPOSE_LESSON_REPAIR
                continue
            except TransportExhausted as exc:
                events.append(WriteEvent(purpose, "transport", str(exc)))
                return WriteOutcome(None, call > 1, events)
            except BudgetExhausted as exc:
                events.append(WriteEvent(purpose, "budget", str(exc)))
                return WriteOutcome(None, call > 1, events)
            return WriteOutcome(done.value, call > 1, events)
        raise AssertionError("unreachable: the second call always returns")
