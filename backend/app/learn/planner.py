"""The course planner (`plan_v1`): a model proposes the outline; code checks it (A4.5).

Plan sections 3.1, 5 (step 3) and 7; contract CC1 ("Outline", "Unknown prerequisites in model
replies") and section 12, C3. The planner runs only when a topic has no outline file and a
client is given (the stage decides).

**Input** (`PlanSheet`, the only thing the model sees): the topic's key and name, the 14 spine
parts, the concept library (slug, label, kind, level, prerequisites), the lesson files that
already exist (key and prerequisites), the map's theme titles, the foundation papers' titles and
method and dataset names from the topic's papers. Every untrusted string is a prompt copy
(`app.learn.spans.prompt_copy`, one line, capped) between `<<<BEGIN PLANNING SHEET>>>` and
`<<<END PLANNING SHEET>>>`, and the system prompt says the sheet is data.

**Structure** (`parse`; a fault makes the reply unusable, `invalid_output`): a `PlanReply`
whose part ids are spine ids, each at most once; 1 to 40 lessons, at most 8 per part; every key
`library/<library slug>` or `<topic>/<id>` (`LESSON_ID`), each once; every concept id a library
slug; every title and aim non-empty plain text (`blocks.sentence_problem`), title at most 80 and
aim at most 300 characters.

**Prerequisites of a usable reply**, in this order:

1. A lesson that exists as a file keeps the file's prerequisites exactly as written; the
   reply's are ignored, steps 2 and 3 never change them and nothing is logged for that lesson
   (C3 and CC1's removals apply to model replies only, C11). So a shared library lesson's
   document and log never depend on a course's plan (C12, D-3, CS17). A library file's
   prerequisite whose lesson is neither in the outline nor a file is the stage's `unavailable`
   plan problem (C12); a topic file's prerequisite that is not in the planned outline is the
   stage's `InvalidLessonFile` right after planning (C15). Neither is a log entry here.
2. A prerequisite the MODEL proposed that is neither a key of the plan nor a library slug is
   removed and logged (`unknown_prerequisite`, contract CC1, CP18). The planner is not retried
   for it.
3. Every edge that closes a cycle is removed and logged (`outline.break_cycles`, C3). Every
   lesson file's edges are `fixed`: kept first and never removed (the files are acyclic, C11,
   checked at load), so the removed edge is always a model-proposed one.
4. A prerequisite that comes later in the outline triggers ONE retry (`plan_retry`), with the
   same sheet and a feedback block naming each such edge. If the retry's reply is usable, it is
   used (steps 1 to 3 again) and, if still out of order, deterministically reordered
   (`outline.reorder`); if it is not, the first reply is reordered.

**Calls and failures** (at most two logical calls, `plan` then `plan_retry`): an unusable first
reply (invalid, truncated or refused) also gets the one retry, with feedback naming its faults
(never quoting it). `TransportExhausted` or `BudgetExhausted`: no further call. With no usable
reply, the **fallback**: the deterministic outline. Anything else (a fatal provider error, a
stopped job, a fixture error, cancellation) propagates.

**Fallback** (`fallback_outline`): the deterministic outline, built from

- every library concept, as its shared lesson `library/<slug>` (title the concept's label,
  concepts `[slug]`, aim empty), placed in a spine part by the concept's kind (`KIND_PART`:
  foundation p02, technique p05, architecture p06, evaluation p07, application p13); and
- every existing topic lesson file of the topic (`PlanSheet.files`; title and concepts the
  file's, aim empty), placed by the kind of its FIRST concept id through the same table; a file
  with no concept id, or whose first concept id is not a library slug, goes to
  `DEFAULT_TOPIC_PART` (p04, "How it works, step by step").

Within a part: library lessons first, in the library's topological order (ties by slug), then
topic lessons by key. Prerequisites: a lesson with a file keeps the file's (`PlanSheet.existing`,
step 1), a library concept without a file has its library prerequisites; then steps 2 and 3,
and `outline.reorder` so a prerequisite in a later part (or later in its part) moves earlier.
No topic lesson file is left out of a fallback outline.

# contract: plan section 7 names the fallback "the deterministic outline from the library's
# topological order and the spine" without a rule for placing a lesson in a part; the kind table
# above (owner-approved, 2026-12-08) is this module's reading, applied to library concepts and,
# by their first concept, to the topic's lesson files, with p04 as the default part.
# contract: CC1's unknown-prerequisite rule (step 2) drops and logs a prerequisite the MODEL
# proposed. A topic lesson FILE in a planned outline whose prerequisite is neither a lesson key of
# that outline nor a library slug is refused by the stage (`InvalidLessonFile`, owner-approved
# 2026-12-08), so step 2 never decides for a file lesson that reaches storage.

Dependency rule: `app.learn.*`, `app.llm.*`, the standard library and Pydantic (one of the three
`app.learn` modules that may import `app.llm`, plan section 3.1).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from app.learn import spans
from app.learn.blocks import LogEntry, sentence_problem
from app.learn.curriculum import Library
from app.learn.outline import (
    LIBRARY_PREFIX,
    Outline,
    break_cycles,
    drop_unknown_prerequisites,
    order_problems,
    reorder,
)
from app.learn.spine import PART_IDS, SPINE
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

PURPOSE_PLAN = "plan"
PURPOSE_PLAN_RETRY = "plan_retry"
MAX_LESSONS = 40
MAX_PER_PART = 8
MAX_TITLE_CHARS = 80
MAX_AIM_CHARS = 300
LESSON_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,80}$")
KIND_PART: dict[str, str] = {
    "foundation": "p02",
    "technique": "p05",
    "architecture": "p06",
    "evaluation": "p07",
    "application": "p13",
}
DEFAULT_TOPIC_PART = "p04"  # a topic lesson file with no (known) first concept
_CAP_NAME = 120
_CAP_LINE = 200
_MAX_SHEET_ITEMS = 40
_MAX_FAULTS = 12

Source = Literal["model", "fallback"]


# ----------------------------------------------------------------------- reply schema
class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


Text = Annotated[str, StringConstraints(min_length=1, max_length=MAX_AIM_CHARS)]
Key = Annotated[str, StringConstraints(min_length=1, max_length=200)]


class PlannedLessonOut(_Strict):
    key: Key
    title: Text
    concept_ids: Annotated[list[Key], Field(max_length=12)]
    prerequisites: Annotated[list[Key], Field(max_length=12)]
    aim: Text


class PlannedPartOut(_Strict):
    part: Key
    lessons: Annotated[list[PlannedLessonOut], Field(max_length=MAX_PER_PART)]


class PlanReply(_Strict):
    parts: Annotated[list[PlannedPartOut], Field(max_length=len(PART_IDS))]


# ------------------------------------------------------------------------------ input
@dataclass(frozen=True)
class LessonFileInfo:
    """What the fallback needs of an existing topic lesson file (never shown to the model)."""

    title: str
    concept_ids: tuple[str, ...]


@dataclass(frozen=True)
class PlanSheet:
    topic: str  # the topic's slug: the prefix of its lesson keys
    topic_name: str
    library: Library
    existing: Mapping[str, Sequence[str]]  # lesson file key -> its prerequisites
    files: Mapping[str, LessonFileInfo] = field(default_factory=dict)  # topic lesson files
    themes: Sequence[str] = ()
    foundations: Sequence[str] = ()
    names: Sequence[str] = ()


def _line(text: str, cap: int = _CAP_LINE) -> str:
    return spans.prompt_copy(text, cap, tags=()) or "(none)"


def render_sheet(sheet: PlanSheet) -> str:
    """The user message (module docstring); the same inputs give the same bytes."""
    lines = ["<<<BEGIN PLANNING SHEET>>>"]
    lines.append(f"TOPIC: key {_line(sheet.topic, 80)}; name {_line(sheet.topic_name)}")
    lines.append("OUTLINE PARTS")
    lines.extend(f"{part.id} {part.title}" for part in SPINE)
    lines.append("CONCEPT LIBRARY (slug | label | kind | level | needs first)")
    for c in sorted(sheet.library.concepts, key=lambda c: c.slug):
        needs = ", ".join(c.prerequisites) or "-"
        lines.append(f"{c.slug} | {_line(c.label, _CAP_NAME)} | {c.kind} | {c.level} | {needs}")
    lines.append("EXISTING LESSON FILES (key | needs first)")
    if not sheet.existing:
        lines.append("(none)")
    for key in sorted(sheet.existing):
        needs = ", ".join(_line(p, _CAP_NAME) for p in sheet.existing[key]) or "-"
        lines.append(f"{_line(key, _CAP_NAME)} | {needs}")
    for title, items in (
        ("MAP THEMES", sheet.themes),
        ("FOUNDATION PAPERS", sheet.foundations),
        ("METHOD AND DATASET NAMES FROM THE TOPIC'S PAPERS", sheet.names),
    ):
        lines.append(title)
        shown = [_line(t) for t in list(items)[:_MAX_SHEET_ITEMS] if t.strip()]
        if shown:
            lines.extend(f"- {t}" for t in shown)
        else:
            lines.append("(none)")
    lines.append("<<<END PLANNING SHEET>>>")
    return "\n".join(lines)


# ---------------------------------------------------------------------------- outcome
@dataclass(frozen=True)
class PlannedEntry:
    key: str
    title: str
    concept_ids: tuple[str, ...]
    prerequisites: tuple[str, ...]
    aim: str


@dataclass(frozen=True)
class PlanEvent:
    call: str  # the purpose of the call
    kind: Literal["unusable", "transport", "budget"]
    detail: str


@dataclass(frozen=True)
class PlanOutcome:
    outline: Outline
    entries: dict[str, PlannedEntry]  # every key of the outline
    log: list[LogEntry]  # unknown_prerequisite and prerequisite_cycle entries of the reply used
    source: Source
    reordered: bool = False
    retried: bool = False
    events: list[PlanEvent] = field(default_factory=list)


# ------------------------------------------------------------------------- structure
def _key_ok(key: str, topic: str, slugs: frozenset[str]) -> bool:
    if key.startswith(LIBRARY_PREFIX):
        return key.removeprefix(LIBRARY_PREFIX) in slugs
    prefix, _, lesson_id = key.partition("/")
    return prefix == topic and bool(LESSON_ID.match(lesson_id))


def structural_faults(reply: PlanReply, *, topic: str, library: Library) -> list[str]:
    """Why a parsed reply cannot be used, as messages that quote no reply text."""
    faults: list[str] = []
    slugs = library.slugs()
    seen_parts: set[str] = set()
    seen_keys: set[str] = set()
    total = 0
    for p_index, part in enumerate(reply.parts):
        if part.part not in PART_IDS:
            faults.append(f"parts.{p_index}: not one of the outline part ids p01 to p14")
        elif part.part in seen_parts:
            faults.append(f"parts.{p_index}: part {part.part} is given twice")
        seen_parts.add(part.part)
        for l_index, lesson in enumerate(part.lessons):
            where = f"parts.{p_index}.lessons.{l_index}"
            total += 1
            if not _key_ok(lesson.key, topic, slugs):
                faults.append(f"{where}.key: not 'library/<library slug>' or '{topic}/<id>'")
            elif lesson.key in seen_keys:
                faults.append(f"{where}.key: the key is used twice")
            seen_keys.add(lesson.key)
            if any(c not in slugs for c in lesson.concept_ids):
                faults.append(f"{where}.concept_ids: not every id is a library slug")
            if len(lesson.title) > MAX_TITLE_CHARS or sentence_problem(lesson.title):
                faults.append(f"{where}.title: not plain text of at most {MAX_TITLE_CHARS} chars")
            if sentence_problem(lesson.aim):
                faults.append(f"{where}.aim: not plain text")
    if total == 0:
        faults.append("the plan has no lesson")
    if total > MAX_LESSONS:
        faults.append(f"the plan has {total} lessons (at most {MAX_LESSONS})")
    return faults[:_MAX_FAULTS]


def make_parser(*, topic: str, library: Library) -> Callable[[str], PlanReply]:
    def parse(text: str) -> PlanReply:
        try:
            reply = PlanReply.model_validate_json(_strip_fence(text))
        except ValidationError as exc:
            places = sorted({".".join(str(p) for p in e["loc"]) or "(top)" for e in exc.errors()})
            raise ValueError(
                "the reply is not a JSON object of the required shape (problems at: "
                + ", ".join(places[:_MAX_FAULTS])
                + ")"
            ) from None
        faults = structural_faults(reply, topic=topic, library=library)
        if faults:
            raise ValueError("; ".join(faults))
        return reply

    return parse


_FENCE = re.compile(r"\A\s*```[A-Za-z0-9_-]*[ \t]*\n?(?P<body>.*?)\n?[ \t]*```\s*\Z", re.DOTALL)


def _strip_fence(text: str) -> str:
    fenced = _FENCE.match(text)
    return fenced.group("body") if fenced else text


# ------------------------------------------------------------------- prerequisite rules
@dataclass(frozen=True)
class _Candidate:
    outline: Outline
    entries: dict[str, PlannedEntry]
    log: list[LogEntry]
    later: list[tuple[str, str]]  # (lesson, prerequisite) pairs out of order


def _settle(
    parts: Mapping[str, Sequence[PlannedEntry]],
    *,
    topic: str,
    library: Library,
    existing: Mapping[str, Sequence[str]],
) -> _Candidate:
    """Steps 1 to 3 of the module docstring on a plan, and its order problems (step 4)."""
    outline = Outline(topic=topic, parts={pid: [e.key for e in es] for pid, es in parts.items()})
    keys = outline.keys()
    slugs = library.slugs()
    raw = {e.key: e for es in parts.values() for e in es}
    log: list[LogEntry] = []
    prerequisites: dict[str, list[str]] = {}
    files = {k for k in keys if k in existing}
    for key in keys:
        if key in files:  # step 1: as written, never cleaned for this course
            prerequisites[key] = list(dict.fromkeys(existing[key]))
            continue
        kept, dropped = drop_unknown_prerequisites(
            key,
            list(dict.fromkeys(raw[key].prerequisites)),
            lesson_keys=keys,
            library_slugs=slugs,
        )
        prerequisites[key] = kept
        log.extend(dropped)
    cleaned, cycles = break_cycles(outline, prerequisites, fixed=files)
    log.extend(cycles)
    later = [
        (p.lesson, p.prerequisite)
        for p in order_problems(
            outline,
            cleaned,
            library_slugs=slugs,
            available_library=[LIBRARY_PREFIX + s for s in slugs],
        )
        if p.kind == "later"
    ]
    entries = {
        key: PlannedEntry(
            key=key,
            title=raw[key].title,
            concept_ids=raw[key].concept_ids,
            prerequisites=tuple(cleaned[key]),
            aim=raw[key].aim,
        )
        for key in keys
    }
    return _Candidate(outline, entries, log, later)


def _from_reply(reply: PlanReply) -> dict[str, list[PlannedEntry]]:
    parts: dict[str, list[PlannedEntry]] = {}
    for part in reply.parts:
        parts[part.part] = [
            PlannedEntry(
                key=lesson.key,
                title=spans.normalise_ws(lesson.title),
                concept_ids=tuple(dict.fromkeys(lesson.concept_ids)),
                prerequisites=tuple(lesson.prerequisites),
                aim=spans.normalise_ws(lesson.aim),
            )
            for lesson in part.lessons
        ]
    return parts


def _reordered(candidate: _Candidate) -> tuple[Outline, bool]:
    if not candidate.later:
        return candidate.outline, False
    prerequisites = {k: list(e.prerequisites) for k, e in candidate.entries.items()}
    return reorder(candidate.outline, prerequisites), True


def _part_of_file(info: LessonFileInfo, library: Library) -> str:
    concepts = library.by_slug()
    first = info.concept_ids[0] if info.concept_ids else None
    if first is None or first not in concepts:
        return DEFAULT_TOPIC_PART
    return KIND_PART[concepts[first].kind]


def fallback_outline(
    library: Library,
    *,
    topic: str,
    existing: Mapping[str, Sequence[str]] | None = None,
    files: Mapping[str, LessonFileInfo] | None = None,
) -> PlanOutcome:
    """The deterministic outline (module docstring). `existing` maps every lesson file's key to
    its prerequisites; `files` holds the topic's lesson files (keys not under `library/`)."""
    concepts = library.by_slug()
    parts: dict[str, list[PlannedEntry]] = {}
    for slug in library.order():
        concept = concepts[slug]
        parts.setdefault(KIND_PART[concept.kind], []).append(
            PlannedEntry(
                key=LIBRARY_PREFIX + slug,
                title=concept.label,
                concept_ids=(slug,),
                prerequisites=tuple(concept.prerequisites),
                aim="",
            )
        )
    for key in sorted(files or {}):
        if key.startswith(LIBRARY_PREFIX):
            continue
        info = (files or {})[key]
        parts.setdefault(_part_of_file(info, library), []).append(
            PlannedEntry(
                key=key,
                title=info.title,
                concept_ids=tuple(info.concept_ids),
                prerequisites=tuple((existing or {}).get(key, ())),
                aim="",
            )
        )
    ordered = {pid: parts[pid] for pid in PART_IDS if pid in parts}
    candidate = _settle(ordered, topic=topic, library=library, existing=existing or {})
    outline, moved = _reordered(candidate)
    return PlanOutcome(
        outline=outline,
        entries=candidate.entries,
        log=candidate.log,
        source="fallback",
        reordered=moved,
    )


def _order_feedback(later: Sequence[tuple[str, str]]) -> str:
    lines = [
        "",
        "Your previous plan was checked. These lessons come before a lesson they need; put",
        "every prerequisite earlier (an earlier part, or earlier in the same part):",
    ]
    lines.extend(f"- {lesson} needs {req}" for lesson, req in later[:_MAX_FAULTS])
    lines.append("Return the whole corrected plan as the JSON object only.")
    return "\n".join(lines)


def _unusable_feedback(bad: UnusableReply) -> str:
    if bad.status == "truncated":
        return "\n\nYour previous reply was cut off. Return a shorter plan as the JSON object only."
    if bad.status == "refused":
        return "\n\nPlan the course from the sheet. Return the JSON object only."
    return (
        "\n\nYour previous reply was rejected by the program that checks it: "
        f"{bad.detail[:2000]}\nReturn the whole corrected plan as the JSON object only."
    )


# ------------------------------------------------------------------------------ planner
class PlanCompleter(Protocol):
    async def complete_json(
        self, request: LLMRequest, parse: Callable[[str], PlanReply]
    ) -> Completion[PlanReply]: ...


class Planner:
    def __init__(
        self, client: PlanCompleter, prompt: Prompt, *, model: str, effort: Effort, max_tokens: int
    ) -> None:
        self._client = client
        self._prompt = prompt
        self._model = model
        self._effort: Effort = effort
        self._max_tokens = max_tokens
        self._schema = provider_schema(PlanReply)

    def _request(self, purpose: str, user: str, fixture_key: str) -> LLMRequest:
        return LLMRequest(
            purpose=purpose,
            prompt_version=self._prompt.version,
            model=self._model,
            system=self._prompt.text,
            user=user,
            schema=self._schema,
            max_tokens=self._max_tokens,
            effort=self._effort,
            fixture_key=fixture_key,
        )

    async def plan(self, sheet: PlanSheet) -> PlanOutcome:
        """The outline (module docstring). `fixture_key` is `plan:<topic>` (contract CC7)."""
        fixture_key = f"plan:{sheet.topic}"
        parse = make_parser(topic=sheet.topic, library=sheet.library)
        first_user = render_sheet(sheet)
        events: list[PlanEvent] = []
        first: _Candidate | None = None
        feedback: str
        try:
            done = await self._client.complete_json(
                self._request(PURPOSE_PLAN, first_user, fixture_key), parse
            )
        except UnusableReply as bad:
            events.append(PlanEvent(PURPOSE_PLAN, "unusable", bad.status))
            feedback = _unusable_feedback(bad)
        except TransportExhausted as exc:
            return self._fallback(sheet, [*events, PlanEvent(PURPOSE_PLAN, "transport", str(exc))])
        except BudgetExhausted as exc:
            return self._fallback(sheet, [*events, PlanEvent(PURPOSE_PLAN, "budget", str(exc))])
        else:
            first = _settle(
                _from_reply(done.value),
                topic=sheet.topic,
                library=sheet.library,
                existing=sheet.existing,
            )
            if not first.later:
                return PlanOutcome(first.outline, first.entries, first.log, "model")
            feedback = _order_feedback(first.later)

        try:
            done = await self._client.complete_json(
                self._request(PURPOSE_PLAN_RETRY, first_user + feedback, fixture_key), parse
            )
        except UnusableReply as bad:
            events.append(PlanEvent(PURPOSE_PLAN_RETRY, "unusable", bad.status))
            return self._settled_or_fallback(sheet, first, events)
        except TransportExhausted as exc:
            events.append(PlanEvent(PURPOSE_PLAN_RETRY, "transport", str(exc)))
            return self._settled_or_fallback(sheet, first, events)
        except BudgetExhausted as exc:
            events.append(PlanEvent(PURPOSE_PLAN_RETRY, "budget", str(exc)))
            return self._settled_or_fallback(sheet, first, events)
        second = _settle(
            _from_reply(done.value),
            topic=sheet.topic,
            library=sheet.library,
            existing=sheet.existing,
        )
        outline, moved = _reordered(second)
        return PlanOutcome(
            outline, second.entries, second.log, "model", moved, retried=True, events=events
        )

    def _settled_or_fallback(
        self, sheet: PlanSheet, first: _Candidate | None, events: list[PlanEvent]
    ) -> PlanOutcome:
        if first is None:
            return self._fallback(sheet, events)
        outline, moved = _reordered(first)
        return PlanOutcome(outline, first.entries, first.log, "model", moved, True, events)

    def _fallback(self, sheet: PlanSheet, events: list[PlanEvent]) -> PlanOutcome:
        outcome = fallback_outline(
            sheet.library, topic=sheet.topic, existing=sheet.existing, files=sheet.files
        )
        return PlanOutcome(
            outcome.outline,
            outcome.entries,
            outcome.log,
            "fallback",
            outcome.reordered,
            retried=any(e.call == PURPOSE_PLAN_RETRY for e in events),
            events=events,
        )
