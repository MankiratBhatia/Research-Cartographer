"""Assemble a topic's course from its primer and the sentences of its stored abstracts.

Pure and deterministic: the same inputs always give the same `CourseDTO`, and no model is
involved. For each lesson and level:

1. Candidates are the in-scope sentences that contain one of the lesson's search terms
   (whole words, case-insensitive, a plural `s`/`es` allowed), between `MIN_CHARS` and
   `MAX_CHARS` long, whose role is one the level accepts (`DEFAULT_ROLES`, or the primer's
   `roles` for that lesson).
2. They are ranked by BM25 over all in-scope sentences (the terms are the query), plus
   `TERM_BONUS` per distinct term matched; ties break on paper id, then sentence index.
3. At most `PER_LEVEL` are kept, one per paper per level, and no sentence twice in a lesson
   (levels are filled in order, so a definition shown to beginners is not repeated).
4. A level that was searched but kept fewer than `MIN_LEVEL` sentences is a gap.

Map concepts (the landscape's theme concepts) whose label is not already a lesson term get
an evidence list of their own when at least `CONCEPT_MIN_SENTENCES` sentences from
`CONCEPT_MIN_PAPERS` papers mention them; the `CONCEPT_MAX` best supported are shown.

Dependency rule: may import `app.learn.*`, `app.ml.bm25` and `app.storage.models`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from app.learn.dto import (
    BlockDTO,
    CheckDTO,
    ConceptEvidenceDTO,
    CourseCoverageDTO,
    CourseDTO,
    DiagramDTO,
    DiagramNodeDTO,
    GapDTO,
    LessonDTO,
    LevelDTO,
    PrimerInfoDTO,
    SentenceEvidenceDTO,
    TryItDTO,
)
from app.learn.primer import LEVELS, Diagram, Lesson, Primer
from app.ml.bm25 import BM25
from app.storage.models import SentenceRole

# Names the rules below and the BM25 tokenizer they use (`app.ml.bm25`, shared with
# ranking): a change to either needs a new value, so stored courses are rebuilt.
SELECTION_VERSION = "select_v1"
DEFAULT_ROLES: dict[str, tuple[SentenceRole, ...]] = {
    "beginner": (SentenceRole.DEFINITION, SentenceRole.MOTIVATION),
    "intermediate": (SentenceRole.MECHANISM, SentenceRole.DEFINITION),
    "technical": (SentenceRole.RESULT, SentenceRole.LIMITATION),
}
PER_LEVEL = 4
MIN_LEVEL = 2
MIN_CHARS = 40
MAX_CHARS = 450
TERM_BONUS = 0.5
CONCEPT_MIN_SENTENCES = 3
CONCEPT_MIN_PAPERS = 2
CONCEPT_PER = 4
CONCEPT_MAX = 24


@dataclass(frozen=True)
class SentenceRecord:
    paper_id: str
    idx: int
    text: str
    char_start: int
    char_end: int
    role: SentenceRole


@dataclass(frozen=True)
class PaperInfo:
    title: str
    year: int | None


@dataclass(frozen=True)
class MapConcept:
    concept_id: int
    label: str
    kind: str
    terms: tuple[str, ...]


@dataclass(frozen=True)
class Scope:
    topics: tuple[str, ...]
    missing_topics: tuple[str, ...]
    papers_in_scope: int
    papers_with_abstract: int


def notice(*, abstracts: int, reviewed: bool, ai_drafted: bool) -> str:
    author = "drafted with an AI assistant" if ai_drafted else "written by hand"
    review = "reviewed by the project owner" if reviewed else "not reviewed yet"
    return (
        f"Evidence sentences are quoted verbatim from {abstracts} stored abstracts and chosen "
        "by fixed rules; no model wrote, shortened or paraphrased them. Background, examples "
        f"and check questions come from a curated primer {author}, {review}; they are not "
        "research evidence."
    )


def _term_pattern(term: str) -> re.Pattern[str]:
    return re.compile(r"(?<![\w-])" + re.escape(term) + r"(?:s|es)?(?![\w-])", re.IGNORECASE)


class _Index:
    """The in-scope sentences with their BM25 index, built once per course."""

    def __init__(self, sentences: Sequence[SentenceRecord]) -> None:
        self.sentences = sorted(sentences, key=lambda s: (s.paper_id, s.idx))
        self.bm25 = BM25([s.text for s in self.sentences])

    def ranked(
        self, terms: Sequence[str], roles: frozenset[SentenceRole] | None
    ) -> list[tuple[SentenceRecord, tuple[str, ...]]]:
        """Matching sentences, best first, each with the terms it contains."""
        patterns = [(t, _term_pattern(t)) for t in terms]
        scores = self.bm25.scores(list(terms))
        found: list[tuple[float, SentenceRecord, tuple[str, ...]]] = []
        for i, s in enumerate(self.sentences):
            if not MIN_CHARS <= len(s.text) <= MAX_CHARS:
                continue
            if roles is not None and s.role not in roles:
                continue
            matched = tuple(t for t, p in patterns if p.search(s.text))
            if not matched:
                continue
            found.append((float(scores[i]) + TERM_BONUS * len(matched), s, matched))
        found.sort(key=lambda x: (-x[0], x[1].paper_id, x[1].idx))
        return [(s, m) for _, s, m in found]


def _evidence(
    s: SentenceRecord,
    terms: tuple[str, ...],
    papers: Mapping[str, PaperInfo],
    on_map: frozenset[str],
) -> SentenceEvidenceDTO:
    info = papers[s.paper_id]
    return SentenceEvidenceDTO(
        paper_id=s.paper_id,
        title=info.title,
        year=info.year,
        on_map=s.paper_id in on_map,
        text=s.text,
        char_start=s.char_start,
        char_end=s.char_end,
        role=s.role.value,
        terms=list(terms),
    )


def _roles(lesson: Lesson, level: str) -> frozenset[SentenceRole]:
    chosen = lesson.roles.get(level)
    return frozenset(chosen if chosen is not None else DEFAULT_ROLES[level])


def _diagram(diagram: Diagram | None) -> DiagramDTO | None:
    if diagram is None:
        return None
    return DiagramDTO(
        description=diagram.description,
        columns=[
            [DiagramNodeDTO(title=n.title, sub=n.sub, tone=n.tone) for n in column]
            for column in diagram.columns
        ],
    )


def _lesson(
    lesson: Lesson,
    index: _Index,
    papers: Mapping[str, PaperInfo],
    on_map: frozenset[str],
    gaps: list[GapDTO],
    try_it: TryItDTO | None,
) -> LessonDTO:
    searched = bool(lesson.terms)
    used: set[tuple[str, int]] = set()
    levels: list[LevelDTO] = []
    for level in LEVELS:
        kept: list[SentenceEvidenceDTO] = []
        if searched:
            seen_papers: set[str] = set()
            for s, matched in index.ranked(lesson.terms, _roles(lesson, level)):
                key = (s.paper_id, s.idx)
                if key in used or s.paper_id in seen_papers:
                    continue
                kept.append(_evidence(s, matched, papers, on_map))
                used.add(key)
                seen_papers.add(s.paper_id)
                if len(kept) == PER_LEVEL:
                    break
        gap = searched and len(kept) < MIN_LEVEL
        if gap:
            gaps.append(GapDTO(lesson=lesson.id, level=level))
        background = [BlockDTO(kind=b.kind, text=b.text) for b in lesson.background.get(level, [])]
        levels.append(
            LevelDTO(
                level=level,
                explain=list(lesson.explain.get(level, [])),
                background=background,
                evidence=kept,
                gap=gap,
            )
        )
    check = (
        CheckDTO(
            question=lesson.check.question,
            options=list(lesson.check.options),
            answer=lesson.check.answer,
            why=lesson.check.why,
        )
        if lesson.check is not None
        else None
    )
    return LessonDTO(
        id=lesson.id,
        title=lesson.title,
        short=lesson.short,
        needs=list(lesson.needs),
        stages=list(lesson.stages),
        searched=searched,
        levels=levels,
        gap_note=lesson.gap_note,
        check=check,
        idea=lesson.idea,
        diagram=_diagram(lesson.diagram),
        models=list(lesson.models),
        try_it=try_it,
    )


def _concepts(
    concepts: Sequence[MapConcept],
    lesson_terms: frozenset[str],
    index: _Index,
    papers: Mapping[str, PaperInfo],
    on_map: frozenset[str],
) -> tuple[int, list[ConceptEvidenceDTO], list[str]]:
    """(concepts considered, concepts shown, labels of those left out for thin evidence)."""
    considered = 0
    thin: list[str] = []
    found: list[tuple[int, int, ConceptEvidenceDTO]] = []
    usable = frozenset(r for r in SentenceRole if r is not SentenceRole.OTHER)
    for concept in sorted(concepts, key=lambda c: c.concept_id):
        terms = tuple(dict.fromkeys(t.lower() for t in concept.terms if t.strip()))
        if not terms or any(t in lesson_terms for t in terms):
            continue
        considered += 1
        ranked = index.ranked(terms, usable)
        paper_count = len({s.paper_id for s, _ in ranked})
        if len(ranked) < CONCEPT_MIN_SENTENCES or paper_count < CONCEPT_MIN_PAPERS:
            thin.append(concept.label)
            continue
        kept: list[SentenceEvidenceDTO] = []
        seen: set[str] = set()
        for s, matched in ranked:
            if s.paper_id in seen:
                continue
            kept.append(_evidence(s, matched, papers, on_map))
            seen.add(s.paper_id)
            if len(kept) == CONCEPT_PER:
                break
        dto = ConceptEvidenceDTO(
            concept_id=concept.concept_id,
            label=concept.label,
            kind=concept.kind,
            papers=paper_count,
            evidence=kept,
        )
        found.append((paper_count, len(ranked), dto))
    found.sort(key=lambda x: (-x[0], -x[1], x[2].concept_id))
    return considered, [dto for _, _, dto in found[:CONCEPT_MAX]], thin


def build_course(
    primer: Primer,
    *,
    topic: str,
    version: int,
    built_at: datetime,
    landscape_version: int | None,
    index_version: str,
    sentences: Sequence[SentenceRecord],
    papers: Mapping[str, PaperInfo],
    on_map: frozenset[str],
    map_concepts: Sequence[MapConcept],
    scope: Scope,
    try_its: Mapping[str, TryItDTO] | None = None,
) -> CourseDTO:
    """The course document. Every sentence's paper must be in `papers`; `try_its` holds the
    try-it results (`app.learn.tryit`) of the lessons that have `try_queries`, by lesson id."""
    missing = sorted({s.paper_id for s in sentences} - set(papers))
    if missing:
        raise ValueError(f"sentences of unknown papers: {missing[:5]}")
    try_its = try_its or {}
    wanted = {lesson.id for lesson in primer.model.lessons if lesson.try_queries}
    if set(try_its) != wanted:
        raise ValueError(
            f"try-it results for {sorted(try_its)}, but lessons with queries are {sorted(wanted)}"
        )
    index = _Index(sentences)
    gaps: list[GapDTO] = []
    lessons = [
        _lesson(lesson, index, papers, on_map, gaps, try_its.get(lesson.id))
        for lesson in primer.model.lessons
    ]
    lesson_terms = frozenset(t for lesson in primer.model.lessons for t in lesson.terms)
    considered, concepts, thin = _concepts(map_concepts, lesson_terms, index, papers, on_map)
    model = primer.model
    return CourseDTO(
        slug=model.slug,
        topic=topic,
        title=model.title,
        version=version,
        built_at=built_at,
        landscape_version=landscape_version,
        primer=PrimerInfoDTO(
            version=model.version,
            sha256=primer.sha256,
            reviewed=model.reviewed,
            ai_drafted=model.ai_drafted,
        ),
        index_version=index_version,
        notice=notice(
            abstracts=scope.papers_with_abstract,
            reviewed=model.reviewed,
            ai_drafted=model.ai_drafted,
        ),
        lessons=lessons,
        concepts=concepts,
        coverage=CourseCoverageDTO(
            scope_topics=list(scope.topics),
            missing_topics=list(scope.missing_topics),
            papers_in_scope=scope.papers_in_scope,
            papers_with_abstract=scope.papers_with_abstract,
            sentences=len(sentences),
            gaps=gaps,
            concepts_considered=considered,
            concepts_shown=len(concepts),
            concepts_without_evidence=thin,
        ),
    )
