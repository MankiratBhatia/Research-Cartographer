"""The course document, its canonical form and the per-lesson state (`contract_v1` 3.2, 5.8, 5.9).

- **Lesson** (`assemble_lesson`): the verified blocks, the footer, `support_state`,
  `needs_review` and its reasons. An unwritten lesson (`unwritten_lesson`, CS18) has one block,
  kind and label `gap`, layer `core`, with the contract's fixed sentence, `needs_review` false
  and no reasons.
- **Teaching sentences** are the sentences of blocks labelled `teaching` (code lines are not
  sentences). Contract section 12, C1: `support_state` and `referenced_share` count only the
  Teaching sentences sent to the support check, so a `check` block's question and a
  `misconception` block's wrong belief are left out of both (they still count for
  `no_core_teaching` and the footer's Teaching counts). `referenced_share` = referenced ÷
  (referenced + standard) over the checked ones, rounded to 4 places, null when none was
  checked. `support_state`: `none` with no such sentence, `checked` when all were checked,
  `not_checked` when none was, else `partly_checked`.
- **`needs_review`** reasons, in this order: `standard_share` (standard ÷ checked above 0.30),
  `no_core_teaching` (no Teaching sentence in the `core` layer), `many_dropped` (log entries of
  the lesson with outcome `dropped` or `moved`, any sentence rule, above 20% of its written
  units: written sentences plus code lines; a `kept` entry is never counted, contract 12, C2).
- **Footer:** `papers` (distinct papers of shown Research blocks), `quotes` (shown Research
  blocks), `computed_examples` (shown `example` and `computed` blocks), the Teaching counts,
  `about_unverified` (sentences of `about` blocks), `referenced_share`, `review_state`.
- **Course** (`assemble_course`): the outline with its Part Gaps, the lesson summaries by key,
  the coverage (counts, the writers of written lessons, the checker, whether a writer and the
  checker are the same model), and `version_hash`.
- **Canonical form** (`canonical_bytes`): `{"course": C, "lessons": L}` with every key of
  `VOLATILE` removed wherever it occurs, serialised by `json.dumps(sort_keys=True,
  separators=(",", ":"), ensure_ascii=False, allow_nan=False)` as UTF-8; `version_hash` is its
  sha256.

# contract: 3.2's footer `quotes` counts shown Research quotes (reference quotes of referenced
# Teaching sentences are not counted there), and `computed_examples` counts shown `example`
# and `computed` blocks.
# contract: 5.9's "database row ids" are the keys `course_id`, `lesson_id`, `claim_id` and
# `support_id`; the document built here holds none, and a block's own `id` is content.
# contract: `many_dropped` counts each written unit at most once (`dropped_units`); entries that
# name no written unit (`unknown_prerequisite`, `prerequisite_cycle`, a query, an input string)
# are not counted (contract 12, C3 and C9).

Dependency rule: `app.learn.*` and the standard library.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from app.learn.blocks import (
    CONTRACT_VERSION,
    UNWRITTEN,
    CourseDocument,
    Coverage,
    DraftCode,
    Footer,
    LessonDocument,
    LessonSummary,
    NeedsReviewReason,
    OutlinePart,
    ShownBlock,
    ShownCheck,
    ShownGap,
    ShownMisconception,
    SupportState,
    draft_sentences,
    written_units,
)
from app.learn.verify import VerifiedLesson

ASSEMBLE_VERSION = "assemble_v1"
STANDARD_CAP = 0.30
MANY_DROPPED = 0.20
VOLATILE = frozenset(
    {
        "version_hash",
        "built_at",
        "job_id",
        "seconds",
        "timings",
        "review",
        "review_state",
        "course_id",
        "lesson_id",
        "claim_id",
        "support_id",
    }
)


def _not_sent(block: ShownBlock) -> int:
    """How many leading sentences of a shown block are never sent to the support check: a
    kept question of a `check` block or wrong belief of a `misconception` block (3.1)."""
    if isinstance(block, ShownCheck):
        return int(block.question is not None)
    if isinstance(block, ShownMisconception):
        return int(block.belief is not None)
    return 0


def _teaching(blocks: Sequence[ShownBlock]) -> list[tuple[str, bool, str, bool]]:
    """(layer, checked, support, sent to the support check) of every Teaching sentence."""
    out: list[tuple[str, bool, str, bool]] = []
    for block in blocks:
        if block.label != "teaching":
            continue
        support = getattr(block, "sentence_support", [])
        skip = _not_sent(block)
        for i, item in enumerate(support):
            out.append((block.layer, item.support_checked, item.support, i >= skip))
    return out


def lesson_state(
    blocks: Sequence[ShownBlock], *, units: int, dropped: int
) -> tuple[SupportState, float | None, list[NeedsReviewReason]]:
    every = _teaching(blocks)
    teaching = [t for t in every if t[3]]  # contract 12, C1
    checked = [t for t in teaching if t[1]]
    referenced = sum(1 for t in checked if t[2] == "referenced")
    standard = len(checked) - referenced
    state: SupportState
    if not teaching:
        state = "none"
    elif len(checked) == len(teaching):
        state = "checked"
    elif not checked:
        state = "not_checked"
    else:
        state = "partly_checked"
    share = round(referenced / len(checked), 4) if checked else None
    reasons: list[NeedsReviewReason] = []
    if checked and standard / len(checked) > STANDARD_CAP:
        reasons.append("standard_share")
    if not any(t[0] == "core" for t in every):
        reasons.append("no_core_teaching")
    if units and dropped / units > MANY_DROPPED:
        reasons.append("many_dropped")
    return state, share, reasons


def footer(
    blocks: Sequence[ShownBlock], *, referenced_share: float | None, reviewed: bool
) -> Footer:
    teaching = _teaching(blocks)
    research = [b for b in blocks if b.kind == "research"]
    return Footer(
        papers=len({getattr(b, "paper_id", "") for b in research}),
        quotes=len(research),
        computed_examples=sum(1 for b in blocks if b.kind in ("example", "computed")),
        teaching_referenced=sum(1 for t in teaching if t[2] == "referenced"),
        teaching_standard=sum(1 for t in teaching if t[2] == "standard"),
        about_unverified=sum(len(b.sentences) for b in blocks if b.label == "about"),
        referenced_share=referenced_share,
        review_state="reviewed" if reviewed else "not_reviewed",
    )


def dropped_units(lesson: VerifiedLesson) -> int:
    """Written units (sentences and code lines) that were dropped or moved, each counted once.

    A log entry is matched to the unit it names (its block and original text); an entry on a
    Research block made by a move counts against the moved sentence's own block, so a sentence
    moved and then dropped (by a cap or the checker) is one unit. Entries that name no written
    unit (an unknown prerequisite, a computed block's query, an input string, a writer's
    figure) are not units.
    """
    written: Counter[tuple[str, str]] = Counter()
    for block in lesson.draft.blocks:
        for text in draft_sentences(block):
            written[(block.id, text)] += 1
        if isinstance(block, DraftCode):
            for line in block.lines:
                written[(block.id, line)] += 1
    moved_from = {e.moved_to: e.block_id for e in lesson.log if e.moved_to}
    hits: Counter[tuple[str, str]] = Counter()
    for entry in lesson.log:
        if entry.outcome in ("dropped", "moved"):
            hits[(moved_from.get(entry.block_id, entry.block_id), entry.original)] += 1
    return sum(min(n, written[key]) for key, n in hits.items())


def assemble_lesson(
    lesson: VerifiedLesson,
    *,
    version: int,
    shared: bool,
    review: int | None = None,
) -> LessonDocument:
    """The lesson document of a verified lesson (`review`: the id of an approved review of
    exactly this version, or None)."""
    blocks = lesson.blocks()
    state, share, reasons = lesson_state(
        blocks, units=written_units(lesson.draft), dropped=dropped_units(lesson)
    )
    draft = lesson.draft
    return LessonDocument(
        key=draft.key,
        version=version,
        title=draft.title,
        concept_ids=list(draft.concept_ids),
        prerequisites=list(draft.prerequisites),
        shared=shared,
        writer=draft.writer,
        written=True,
        needs_review=bool(reasons),
        needs_review_reasons=reasons,
        support_state=state,
        review=review,
        blocks=blocks,
        footer=footer(blocks, referenced_share=share, reviewed=review is not None),
    )


def unwritten_lesson(
    *,
    key: str,
    title: str,
    version: int,
    writer: str,
    shared: bool,
    concept_ids: Sequence[str] = (),
    prerequisites: Sequence[str] = (),
) -> LessonDocument:
    """CS18: the fixed sentence is the lesson's only block; nothing else is shown."""
    blocks: list[ShownBlock] = [
        ShownGap(id="unwritten", layer="core", label="gap", sentences=[UNWRITTEN])
    ]
    return LessonDocument(
        key=key,
        version=version,
        title=title,
        concept_ids=list(concept_ids),
        prerequisites=list(prerequisites),
        shared=shared,
        writer=writer,
        written=False,
        needs_review=False,
        needs_review_reasons=[],
        support_state="none",
        review=None,
        blocks=blocks,
        footer=footer(blocks, referenced_share=None, reviewed=False),
    )


def assemble_course(
    topic: str,
    outline: Sequence[OutlinePart],
    lessons: Mapping[str, LessonDocument],
    *,
    checker: str | None,
) -> CourseDocument:
    """The course document with its `version_hash` (module docstring)."""
    keys = [k for part in outline for k in part.lessons]
    missing = [k for k in keys if k not in lessons]
    if missing:
        raise ValueError(f"no lesson document for {missing[:3]}")
    summaries: dict[str, LessonSummary] = {k: lessons[k].summary() for k in keys}
    written = [s for s in summaries.values() if s.written]
    writers = sorted({s.writer for s in written})
    course = CourseDocument(
        topic=topic,
        contract_version=CONTRACT_VERSION,
        outline=list(outline),
        lessons=summaries,
        coverage=Coverage(
            lessons=len(keys),
            written=len(written),
            unwritten=len(keys) - len(written),
            shared=sum(1 for s in summaries.values() if s.shared),
            part_gaps=sum(1 for p in outline if p.gap is not None),
            needs_review=sum(1 for s in summaries.values() if s.needs_review),
            writers=writers,
            checker=checker,
            writer_checker_same=checker is not None and checker in writers,
        ),
    )
    digest = version_hash(course, {k: lessons[k] for k in keys})
    return course.model_copy(update={"version_hash": digest})


def _strip(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strip(v) for k, v in value.items() if k not in VOLATILE}
    if isinstance(value, list):
        return [_strip(v) for v in value]
    return value


def canonical_object(course: CourseDocument, lessons: Mapping[str, LessonDocument]) -> Any:
    return _strip(
        {
            "course": course.model_dump(mode="json"),
            "lessons": {k: doc.model_dump(mode="json") for k, doc in lessons.items()},
        }
    )


def canonical_bytes(course: CourseDocument, lessons: Mapping[str, LessonDocument]) -> bytes:
    return json.dumps(
        canonical_object(course, lessons),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def version_hash(course: CourseDocument, lessons: Mapping[str, LessonDocument]) -> str:
    return hashlib.sha256(canonical_bytes(course, lessons)).hexdigest()


def lesson_bytes(lesson: LessonDocument) -> bytes:
    """One lesson document in canonical form (volatile fields removed): `lessons.sha256`."""
    return json.dumps(
        _strip(lesson.model_dump(mode="json")),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def lesson_hash(lesson: LessonDocument) -> str:
    return hashlib.sha256(lesson_bytes(lesson)).hexdigest()
