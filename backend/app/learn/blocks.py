"""Lesson and block models of `contract_v1` (section 3), and the plain-text rules (section 5.6).

Two families of models, both Pydantic with `extra="forbid"`:

- **Drafts** (`Draft*`): what a writer hands in, a development-session lesson file
  (`app.learn.lessonfile`) or, from A4.5, a writer model's reply. A draft names each block's
  `kind`, `label` and `layer` from the closed sets; an unknown field, kind, label or layer, or a
  label the kind does not allow, is refused by the schema.
- **Shown** (`Shown*`, `LessonDocument`, `CourseDocument`): what the verifier keeps and the
  assembler serialises. Every block has `id`, `layer`, `label`, `kind` and `sentences`; the
  shown text of a block is its sentences joined with single spaces.

Closed sets (strings exactly as in the contract; `LABELS`, `SUPPORT_METHODS` and `VERDICTS` are
pinned equal to `ClaimLabel`, `SupportMethod` and `SupportVerdict` of `app.storage.models` by a
test, since this package may not import storage).

Block kinds and the labels they allow (contract 3.1): `prose` teaching or about; `steps`,
`comparison`, `diagram`, `check`, `misconception`, `code` teaching; `widget` and `example`
example; `computed` computed; `research` research; `metadata` metadata; `gap` gap.

Sentences of structured blocks, in order: `steps` in order; `comparison` the header cells, then
each row's cells left to right; `diagram` node texts in node order, then edge texts in edge
order; `check` the question, then the answer; `misconception` the wrong belief, then the
correction. `code` blocks hold `lines`, not sentences.

# contract: 3.1/3.2 do not say how a dropped part of a structured block is shown. A dropped
# cell, node text, edge text, question, answer, belief or correction is `None` (a NULL field is
# a dropped claim, never a placeholder); `sentences` lists only the kept ones, in the order
# above. A structured block with no sentence left is dropped.
# contract: the check block's own kind (`recall`, `apply`, `predict`) is the field `check_kind`,
# because `kind` is the block kind. Diagram edges serialise their source as `from`.
# contract: per-sentence Teaching support (3.2) is the list `sentence_support`, parallel to
# `sentences`; it is empty on an `about` block and on a `code` block.

Plain text (contract 5.6), as `*_problem` functions returning the reason or None:

- `sentence_problem` (every shown string a writer wrote): no line break or control character
  (Unicode Cc, plus the line and paragraph separators and, stricter than the text, the format
  characters Cf); none of `< > ` [ ] { } | \\`; no `://`, `www.`, `javascript:` (any case); no
  `**`, `__`, `~~`; it does not start (before or after leading spaces) with `#`, `-`, `*`, `+`,
  `>` or digits followed by `.` and a space; not empty.
- `passage_text_problem` (quotes, titles, passage text, shown as stored): no control character
  other than the space; no `<` followed by a letter, `/` or `!`; no `://`, `www.`,
  `javascript:` (any case, stricter than the text) or backtick.
- `code_line_problem`: printable ASCII only; no `://`, `www.`, `javascript:` (any case) or
  backtick; no `<` followed by a letter, `/` or `!`.

Fixed sentences (contract 5.7) and the metadata templates and licence table (3.4) are here too.

Dependency rule: `app.learn.*`, the standard library and Pydantic.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from typing import Annotated, Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.learn.compute import ComputeFunction

CONTRACT_VERSION = "contract_v1"
COURSE_FORMAT = 2
DEVELOPMENT_SESSION = "development session"

Layer = Literal["core", "deeper", "under_the_hood"]
Label = Literal["teaching", "research", "metadata", "example", "computed", "gap", "about"]
Kind = Literal[
    "prose",
    "steps",
    "comparison",
    "diagram",
    "widget",
    "example",
    "computed",
    "research",
    "metadata",
    "check",
    "misconception",
    "code",
    "gap",
]
Support = Literal["referenced", "standard"]
SupportState = Literal["checked", "partly_checked", "not_checked", "none"]
SupportMethodValue = Literal["span", "model_check", "computed", "metadata"]
Verdict = Literal["supports", "does_not_support", "contradicts", "no_relevant_passage"]
CheckKind = Literal["recall", "apply", "predict"]
DiagramType = Literal["flow", "sequence", "architecture", "timeline"]
WidgetId = Literal[
    "cosine-playground",
    "bm25-explorer",
    "chunk-splitter",
    "rank-fusion",
    "hybrid-walkthrough",
    "rerank-demo",
    "metrics-calculator",
]
Rule = Literal[
    "span",
    "quote_length",
    "quote_boundary",
    "quote_cap",
    "unknown_paper",
    "unknown_passage",
    "number",
    "name",
    "comparative",
    "research_in_teaching",
    "copied_wording",
    "plain_text",
    "computed_value",
    "uncomputed_number",
    "checker_not_supported",
    "checker_contradicted",
    "checker_not_stated",
    "unknown_prerequisite",
    "not_allow_listed",
    # contract section 12 (clarifications of 2026-12-07): C2, C3, C4
    "support_consulted",
    "prerequisite_cycle",
    "not_retrieved",
]
# contract 12, C2: `kept` logs a standard Teaching sentence whose reference passages were
# consulted; it is not a drop and never counts toward `many_dropped`.
Outcome = Literal["dropped", "moved", "relabelled", "replaced", "kept"]
NeedsReviewReason = Literal["standard_share", "no_core_teaching", "many_dropped"]
MetadataField = Literal["published", "cited_by", "licence"]
# Contract 12, C4: a computed block's rule is one of the closed set `bm25` (keyword), `cosine`
# (the embedder's vectors) and `rrf` (both, k 60), each over one document per course paper
# (title and abstract), top 5, ties by paper id. The query is shown with the block (field
# `query`), held to the sentence plain-text rule and may contain no number token.
ComputedRule = Literal["bm25", "cosine", "rrf"]
COMPUTED_RULES: tuple[str, ...] = ("bm25", "cosine", "rrf")

LAYERS: tuple[str, ...] = ("core", "deeper", "under_the_hood")
LABELS: tuple[str, ...] = (
    "teaching",
    "research",
    "metadata",
    "example",
    "computed",
    "gap",
    "about",
)
SUPPORT_METHODS: tuple[str, ...] = ("span", "model_check", "computed", "metadata")
VERDICTS: tuple[str, ...] = ("supports", "does_not_support", "contradicts", "no_relevant_passage")

# Kinds whose label is (or may be) teaching: the kinds the research-in-Teaching rule reads.
TEACHING_KINDS = frozenset({"prose", "steps", "comparison", "diagram", "check", "misconception"})

PART_GAP = "This part of the course has no lesson yet."
POINT_GAP = "No stored source supports this point, so the lesson does not state it."
UNWRITTEN = "This lesson has not been written yet. It is written only in Generation Mode."

BLOCK_ID = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,40}$")

# ------------------------------------------------------------------------------ plain text
_SENTENCE_FORBIDDEN = frozenset("<>`[]{}|\\")
_LINK = re.compile(r"://|www\.|javascript:", re.IGNORECASE)
_MARKDOWN = re.compile(r"\*\*|__|~~")
_LEADING = re.compile(r"^(?:[#\-*+>]|\d+\. )")
_TAG_START = re.compile(r"<[A-Za-z/!]")
_LINE_BREAKS = frozenset("  \x85")


def sentence_problem(text: str) -> str | None:
    """Why `text` breaks the sentence plain-text rule, or None (module docstring)."""
    if not text.strip():
        return "empty"
    for char in text:
        category = unicodedata.category(char)
        # contract: 5.6 names "line break or other control character"; format characters
        # (Cf: zero-width and bidirectional controls) and the Unicode line and paragraph
        # separators are refused too, a stricter reading.
        if char in _LINE_BREAKS or category in ("Cc", "Cf", "Zl", "Zp"):
            return "line break or control character"
        if char in _SENTENCE_FORBIDDEN:
            return f"forbidden character {char!r}"
    # contract: 5.6 writes `://`, `www.` and `javascript:` "(any case)" for sentences; the same
    # case-insensitive pattern is used for quotes and code lines, a stricter reading there.
    if _LINK.search(text):
        return "link"
    if _MARKDOWN.search(text):
        return "markdown emphasis"
    # contract: "does not start with" is checked on the string and, stricter, after leading
    # spaces are stripped.
    if _LEADING.match(text) or _LEADING.match(text.lstrip()):
        return "starts like a markdown list or heading"
    return None


def passage_text_problem(text: str) -> str | None:
    """Why stored text (a quote, a title, passage text) may not be shown, or None."""
    for char in text:
        if char != " " and unicodedata.category(char) == "Cc":
            return "control character"
    if _TAG_START.search(text):
        return "markup"
    if _LINK.search(text):
        return "link"
    if "`" in text:
        return "backtick"
    return None


def code_line_problem(line: str) -> str | None:
    """Why a pseudocode line breaks the code plain-text rule, or None."""
    if any(not 0x20 <= ord(c) <= 0x7E for c in line):
        return "not printable ASCII"
    if _LINK.search(line):
        return "link"
    if "`" in line:
        return "backtick"
    if _TAG_START.search(line):
        return "markup"
    return None


# --------------------------------------------------------------------------- metadata (3.4)
_LICENCES: tuple[tuple[str, str], ...] = (
    ("/licenses/by/4.0/", "CC BY 4.0"),
    ("/by-sa/4.0/", "CC BY-SA 4.0"),
    ("/by-nc-sa/4.0/", "CC BY-NC-SA 4.0"),
    ("/by-nc-nd/4.0/", "CC BY-NC-ND 4.0"),
    ("/publicdomain/zero/1.0/", "CC0 1.0"),
)
_ARXIV_LICENCE = "http://arxiv.org/licenses/nonexclusive-distrib/1.0/"


def licence_name(url: str | None) -> str:
    """The fixed name for a stored licence URL; anything else is "unknown".

    # contract: 3.4 writes the creative-commons rows with a leading "…"; they are matched as
    # suffixes of the stored URL, trailing slash included. The arXiv row is matched exactly.
    """
    if url is None:
        return "unknown"
    if url == _ARXIV_LICENCE:
        return "arXiv non-exclusive licence"
    for suffix, name in _LICENCES:
        if url.endswith(suffix):
            return name
    return "unknown"


# ---------------------------------------------------------------------------------- models
class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _check_plain_list(values: list[str]) -> list[str]:
    for value in values:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("every sentence must be non-empty text")
    return values


class _DraftBase(_Strict):
    """Common fields of a written block. The plain-text rule is the verifier's (a failing
    sentence is dropped and logged), so drafts only refuse an empty string."""

    ALLOWED: ClassVar[tuple[str, ...]] = ()

    id: str
    layer: Layer
    label: Label

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not BLOCK_ID.match(value):
            raise ValueError("block id: lowercase letters, digits, '.', '_' and '-'")
        return value

    @field_validator("sentences", check_fields=False)
    @classmethod
    def _sentences(cls, value: list[str]) -> list[str]:
        return _check_plain_list(value)

    @model_validator(mode="after")
    def _label_fits_kind(self) -> _DraftBase:
        if self.label not in self.ALLOWED:
            kind = getattr(self, "kind", "?")
            raise ValueError(f"a {kind} block cannot have the label {self.label!r}")
        return self


class DraftProse(_DraftBase):
    ALLOWED = ("teaching", "about")
    kind: Literal["prose"]
    sentences: list[str] = Field(min_length=1)


class DraftSteps(_DraftBase):
    ALLOWED = ("teaching",)
    kind: Literal["steps"]
    sentences: list[str] = Field(min_length=1)


class DraftComparison(_DraftBase):
    ALLOWED = ("teaching",)
    kind: Literal["comparison"]
    header: list[str] = Field(min_length=1)
    rows: list[list[str]] = Field(min_length=1)

    @model_validator(mode="after")
    def _shape(self) -> DraftComparison:
        _check_plain_list(self.header)
        for row in self.rows:
            if len(row) != len(self.header):
                raise ValueError("every row has as many cells as the header")
            _check_plain_list(row)
        return self


class DiagramNode(_Strict):
    id: str
    text: str


class DiagramEdge(_Strict):
    model_config = ConfigDict(
        extra="forbid", frozen=True, validate_by_name=True, serialize_by_alias=True
    )

    source: str = Field(alias="from")
    to: str
    text: str | None = None


class DraftDiagram(_DraftBase):
    ALLOWED = ("teaching",)
    kind: Literal["diagram"]
    diagram_type: DiagramType
    nodes: list[DiagramNode] = Field(min_length=1)
    edges: list[DiagramEdge] = Field(default_factory=list)

    @model_validator(mode="after")
    def _shape(self) -> DraftDiagram:
        ids = [n.id for n in self.nodes]
        if len(set(ids)) != len(ids):
            raise ValueError("diagram node ids must be distinct")
        _check_plain_list([n.text for n in self.nodes])
        for edge in self.edges:
            if edge.source not in ids or edge.to not in ids:
                raise ValueError("a diagram edge must join two of its nodes")
            if edge.text is not None:
                _check_plain_list([edge.text])
        return self


class DraftWidget(_DraftBase):
    ALLOWED = ("example",)
    kind: Literal["widget"]
    widget: WidgetId
    inputs: dict[str, Any]
    sentences: list[str] = Field(default_factory=list)


class DraftComputeRecord(_Strict):
    """A compute record as written: `outputs` is the writer's own figure, if any; the verifier
    replaces it with the catalogue's value (contract section 6)."""

    function: ComputeFunction
    inputs: dict[str, Any]
    precision: int = Field(ge=0, le=12)
    outputs: Any = None


class DraftExample(_DraftBase):
    ALLOWED = ("example",)
    kind: Literal["example"]
    sentences: list[str] = Field(min_length=1)
    records: list[DraftComputeRecord] = Field(min_length=1)


class DraftComputed(_DraftBase):
    """A ranking NOVARA computes on the course's papers (contract 3.1). The writer names the
    rule and the query; the paper ids are always computed by code. `paper_ids`, if a writer
    gives them, are never shown: a different list is logged `computed_value` / `replaced`."""

    ALLOWED = ("computed",)
    kind: Literal["computed"]
    rule: ComputedRule
    query: str
    paper_ids: list[str] | None = None
    sentences: list[str] = Field(default_factory=list)


class DraftResearch(_DraftBase):
    """One quote and the claim sentences that restate it (contract 3.3). Either `passage_id`
    (a full-text quote) or `abstract: true` (offsets into the stored abstract)."""

    ALLOWED = ("research",)
    kind: Literal["research"]
    paper_id: str
    passage_id: int | None = None
    abstract: bool = False
    char_start: int
    char_end: int
    quote: str
    short_name: str | None = None
    sentences: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def _one_source(self) -> DraftResearch:
        if (self.passage_id is None) == (not self.abstract):
            raise ValueError("a research block quotes either a passage or the abstract")
        return self


class DraftMetadata(_DraftBase):
    """Sentences generated by code from a stored record (contract 3.4); never written."""

    ALLOWED = ("metadata",)
    kind: Literal["metadata"]
    paper_id: str
    fields: list[MetadataField] = Field(min_length=1)


class DraftCheck(_DraftBase):
    ALLOWED = ("teaching",)
    kind: Literal["check"]
    question: str
    answer: str
    check_kind: CheckKind

    @model_validator(mode="after")
    def _plain(self) -> DraftCheck:
        _check_plain_list([self.question, self.answer])
        return self


class DraftMisconception(_DraftBase):
    ALLOWED = ("teaching",)
    kind: Literal["misconception"]
    belief: str
    correction: str

    @model_validator(mode="after")
    def _plain(self) -> DraftMisconception:
        _check_plain_list([self.belief, self.correction])
        return self


class DraftCode(_DraftBase):
    ALLOWED = ("teaching",)
    kind: Literal["code"]
    lines: list[str] = Field(min_length=1)


class DraftGap(_DraftBase):
    """A Point Gap: the contract's fixed sentence is inserted; nothing is written."""

    ALLOWED = ("gap",)
    kind: Literal["gap"]


DraftBlock = Annotated[
    DraftProse
    | DraftSteps
    | DraftComparison
    | DraftDiagram
    | DraftWidget
    | DraftExample
    | DraftComputed
    | DraftResearch
    | DraftMetadata
    | DraftCheck
    | DraftMisconception
    | DraftCode
    | DraftGap,
    Field(discriminator="kind"),
]


class DraftLesson(_Strict):
    key: str
    title: str
    writer: str
    concept_ids: list[str] = Field(default_factory=list)
    prerequisites: list[str] = Field(default_factory=list)
    blocks: list[DraftBlock] = Field(min_length=1)

    @model_validator(mode="after")
    def _distinct(self) -> DraftLesson:
        ids = [b.id for b in self.blocks]
        if len(set(ids)) != len(ids):
            raise ValueError("block ids must be distinct within a lesson")
        if len(set(self.prerequisites)) != len(self.prerequisites):
            raise ValueError("a prerequisite is listed twice")
        problem = sentence_problem(self.title)
        if problem:
            raise ValueError(f"title: {problem}")
        return self


def draft_sentences(block: BaseModel) -> list[str]:
    """The written sentences of a draft block, in the order of contract 3.1 (metadata and gap
    blocks have none written; code blocks hold lines)."""
    if isinstance(block, DraftComparison):
        return [*block.header, *(cell for row in block.rows for cell in row)]
    if isinstance(block, DraftDiagram):
        return [n.text for n in block.nodes] + [e.text for e in block.edges if e.text is not None]
    if isinstance(block, DraftCheck):
        return [block.question, block.answer]
    if isinstance(block, DraftMisconception):
        return [block.belief, block.correction]
    if isinstance(block, DraftMetadata | DraftGap | DraftCode):
        return []
    sentences: list[str] = getattr(block, "sentences", [])
    return list(sentences)


def written_units(lesson: DraftLesson) -> int:
    """Units of contract 5.8 (`many_dropped`): every written sentence plus every code line."""
    total = 0
    for block in lesson.blocks:
        total += len(draft_sentences(block))
        if isinstance(block, DraftCode):
            total += len(block.lines)
    return total


# --------------------------------------------------------------------------- shown models
class SupportRecord(_Strict):
    """A Teaching·referenced sentence's support: the checker found the passage supports it."""

    passage_id: int
    method: Literal["model_check"] = "model_check"
    verdict: Literal["supports"] = "supports"
    reference_quote: str | None = None
    char_start: int | None = None
    char_end: int | None = None


class TeachingSupport(_Strict):
    support: Support
    support_checked: bool
    support_records: list[SupportRecord] = Field(default_factory=list)

    @model_validator(mode="after")
    def _records(self) -> TeachingSupport:
        if (self.support == "referenced") != bool(self.support_records):
            raise ValueError("a referenced sentence has support records; a standard one none")
        if self.support == "referenced" and not self.support_checked:
            raise ValueError("a referenced sentence was checked")
        return self


class _ShownBase(_Strict):
    id: str
    layer: Layer
    label: Label
    sentences: list[str]


class _ShownTeaching(_ShownBase):
    sentence_support: list[TeachingSupport] = Field(default_factory=list)


class ShownProse(_ShownTeaching):
    kind: Literal["prose"] = "prose"


class ShownSteps(_ShownTeaching):
    kind: Literal["steps"] = "steps"


class ShownComparison(_ShownTeaching):
    kind: Literal["comparison"] = "comparison"
    header: list[str | None]
    rows: list[list[str | None]]


class ShownNode(_Strict):
    id: str
    text: str | None


class ShownDiagram(_ShownTeaching):
    kind: Literal["diagram"] = "diagram"
    diagram_type: DiagramType
    nodes: list[ShownNode]
    edges: list[DiagramEdge]


class ShownCheck(_ShownTeaching):
    kind: Literal["check"] = "check"
    question: str | None
    answer: str | None
    check_kind: CheckKind


class ShownMisconception(_ShownTeaching):
    kind: Literal["misconception"] = "misconception"
    belief: str | None
    correction: str | None


class ShownCode(_ShownTeaching):
    kind: Literal["code"] = "code"
    lines: list[str]


class ShownWidget(_ShownBase):
    kind: Literal["widget"] = "widget"
    widget: WidgetId
    inputs: dict[str, Any]


class ComputeRecord(_Strict):
    function: ComputeFunction
    inputs: dict[str, Any]
    outputs: Any
    precision: int


class ShownExample(_ShownBase):
    kind: Literal["example"] = "example"
    records: list[ComputeRecord]


class ShownComputed(_ShownBase):
    """`paper_ids` in rank order, computed by the injected ranker, never written."""

    kind: Literal["computed"] = "computed"
    rule: ComputedRule
    query: str
    paper_ids: list[str]


class ShownResearch(_ShownBase):
    kind: Literal["research"] = "research"
    paper_id: str
    quote: str
    short_name: str | None
    abstract: bool
    passage_id: int | None
    source_id: int | None
    abstract_sha256: str | None
    char_start: int
    char_end: int


class MetadataRecord(_Strict):
    source: Literal["arxiv", "openalex"]
    record_key: str
    field: str
    value: str
    fetched_on: date | None


class ShownMetadata(_ShownBase):
    kind: Literal["metadata"] = "metadata"
    records: list[MetadataRecord]


class ShownGap(_ShownBase):
    kind: Literal["gap"] = "gap"


ShownBlock = Annotated[
    ShownProse
    | ShownSteps
    | ShownComparison
    | ShownDiagram
    | ShownCheck
    | ShownMisconception
    | ShownCode
    | ShownWidget
    | ShownExample
    | ShownComputed
    | ShownResearch
    | ShownMetadata
    | ShownGap,
    Field(discriminator="kind"),
]


class LogEntry(_Strict):
    """One entry of the verification log (contract section 4). Never shown or served.

    `candidates` lists the retrieved passages, in rank order, for every rule that consulted
    retrieval: a passage by its integer id, an abstract sentence as
    `"abstract:<paper id>:<start>:<end>"`. `candidates` are the course-paper candidates (the
    move of 5.4, copied wording), `reference_candidates` the reference candidates (copied
    wording, the support check, and a kept standard sentence's `support_consulted` entry,
    contract 12, C2). `moved_to` names the Research block a moved sentence went to.
    `discarded_passage_id` (contract 16, C17 (f)) is set on a `not_retrieved` or
    `not_allow_listed` entry to the passage id the checker's discarded `supports` verdict
    named. A removed cyclic prerequisite (`prerequisite_cycle`, contract 12, C3) has an empty
    `block_id`.

    # contract: section 4 asks for "the passage ids retrieved"; with two candidate lists (5.5)
    # they are recorded in two fields, and abstract sentences by the string form above.
    """

    lesson_key: str
    block_id: str
    original: str
    rule: Rule
    outcome: Outcome
    verdict: str | None = None
    candidates: list[int | str] | None = None
    reference_candidates: list[int | str] | None = None
    moved_to: str | None = None
    discarded_passage_id: int | None = None


class Footer(_Strict):
    papers: int
    quotes: int
    computed_examples: int
    teaching_referenced: int
    teaching_standard: int
    about_unverified: int
    referenced_share: float | None
    review_state: Literal["reviewed", "not_reviewed"]


class LessonSummary(_Strict):
    key: str
    version: int
    title: str
    concept_ids: list[str]
    prerequisites: list[str]
    shared: bool
    writer: str
    written: bool
    needs_review: bool
    needs_review_reasons: list[NeedsReviewReason]
    support_state: SupportState
    review: int | None


class LessonDocument(LessonSummary):
    blocks: list[ShownBlock]
    footer: Footer

    def summary(self) -> LessonSummary:
        return LessonSummary.model_validate(self.model_dump(exclude={"blocks", "footer"}))


class OutlinePart(_Strict):
    part: str
    title: str
    lessons: list[str]
    gap: str | None


class Coverage(_Strict):
    lessons: int
    written: int
    unwritten: int
    shared: int
    part_gaps: int
    needs_review: int
    writers: list[str]
    checker: str | None
    writer_checker_same: bool


class CourseDocument(_Strict):
    format: Literal[2] = 2
    topic: str
    contract_version: str
    outline: list[OutlinePart]
    lessons: dict[str, LessonSummary]
    coverage: Coverage
    version_hash: str | None = None
