"""Read views of the stored A4 courses for the course, concept and passage endpoints (A4.6).

Every view starts from the course stage's own reload (`app.pipeline.course_build`:
`load_course_v2`, `load_course_rows`, contract CC6), so what is served is exactly the reloaded
document, never a rebuild. Nothing here writes, and nothing reads a lesson's
`verification_log` (`LoadedCourse.logs` is never touched: contract section 4, never served).

- **Current courses**: the current format-2 course of every topic (B0's format-1 courses are
  never read here). A course whose rows no longer reload is skipped (logged by id and error
  type only): it is not served, so nothing it shows counts as shown.
- **Passages** (sources policy section 3, quotes only): a passage is served only when a lesson
  of a current course shows at least one quote span from it (a passage cited by a support
  record with no `reference_quote` is not served), and then only its section path and the
  quote spans those lessons show: a Research block's quote (a full-text quote of this paper) and a
  Teaching sentence's support `reference_quote` with its offsets. A span is served only when
  it still matches the stored passage text (`app.learn.spans.quote_matches`, contract 5.2);
  the passage text itself is never returned.

Layering: api; reads through the pipeline's reload and the storage repositories.
"""

from __future__ import annotations

import structlog
from sqlalchemy.orm import Session

from app.api.schemas import (
    ConceptCourseUseDTO,
    ConceptDTO,
    PassageLessonRefDTO,
    PassageQuoteDTO,
    PassageQuotesDTO,
)
from app.learn.blocks import Layer, LessonDocument, ShownResearch
from app.learn.outline import LIBRARY_PREFIX
from app.learn.spans import quote_matches
from app.pipeline.course_build import CourseReloadMismatch, LoadedCourse, load_course_rows
from app.storage.models import COURSE_FORMAT_A4, Passage, Topic
from app.storage.repositories import CourseRepository, CurriculumRepository

log = structlog.get_logger(__name__)

LAYER_ORDER: tuple[Layer, ...] = ("core", "deeper", "under_the_hood")
# What a reload can raise when rows changed shape since the build (as `landscapes.load`).
RELOAD_ERRORS = (CourseReloadMismatch, KeyError, ValueError, TypeError)


def lesson_layers(loaded: LoadedCourse) -> dict[str, list[Layer]]:
    """Per lesson key, the layers its shown blocks use, in `LAYER_ORDER`."""
    out: dict[str, list[Layer]] = {}
    for key, doc in loaded.lessons.items():
        used = {block.layer for block in doc.blocks}
        out[key] = [layer for layer in LAYER_ORDER if layer in used]
    return out


def current_courses(session: Session) -> list[tuple[str, LoadedCourse]]:
    """(topic slug, reloaded course) for every topic's current format-2 course, by slug."""
    out: list[tuple[str, LoadedCourse]] = []
    for row in CourseRepository(session).all_current(format=COURSE_FORMAT_A4):
        topic = session.get(Topic, row.topic_id)
        if topic is None:  # a foreign key; never expected
            continue
        try:
            out.append((topic.slug, load_course_rows(session, row)))
        except RELOAD_ERRORS as exc:
            log.warning("course2_unavailable", course_id=row.id, error_type=type(exc).__name__)
    out.sort(key=lambda pair: pair[0])
    return out


def _teaches(doc: LessonDocument, slug: str) -> bool:
    return doc.key == LIBRARY_PREFIX + slug or slug in doc.concept_ids


def concept_view(session: Session, slug: str) -> ConceptDTO | None:
    """The library concept `slug` with its direct prerequisites and the current courses whose
    lessons teach it; None when the library has no such concept."""
    repo = CurriculumRepository(session)
    concept = repo.by_slug(slug)
    if concept is None:
        return None
    library_key = LIBRARY_PREFIX + slug
    shown_library_lesson = False
    uses: list[ConceptCourseUseDTO] = []
    for topic, loaded in current_courses(session):
        keys = [k for k, doc in loaded.lessons.items() if _teaches(doc, slug)]
        if keys:
            uses.append(ConceptCourseUseDTO(topic=topic, lessons=keys))
        shown_library_lesson = shown_library_lesson or library_key in loaded.lessons
    return ConceptDTO(
        slug=concept.slug,
        label=concept.label,
        aliases=list(concept.aliases),
        kind=concept.kind.value,
        level=concept.level,
        prerequisites=[c.slug for c in repo.prerequisites(concept.id)],
        lesson=library_key if shown_library_lesson else None,
        courses=uses,
    )


def passage_view(session: Session, paper_id: str, passage_id: int) -> PassageQuotesDTO | None:
    """What current lessons show of passage `passage_id` of paper `paper_id` (module
    docstring); None when the passage is not that paper's or no current lesson cites it."""
    passage = session.get(Passage, passage_id)
    if passage is None or passage.source.paper_id != paper_id:
        return None
    spans: dict[tuple[str, int, int, str], list[PassageLessonRefDTO]] = {}
    cited: list[PassageLessonRefDTO] = []  # blocks with a shown span, in reading order

    def shown(kind: str, quote: str, start: int, end: int, ref: PassageLessonRefDTO) -> None:
        if not quote_matches(quote, passage.text, start, end):
            log.warning("passage_quote_mismatch", passage_id=passage_id, lesson=ref.key, kind=kind)
            return
        refs = spans.setdefault((kind, start, end, quote), [])
        if ref not in refs:
            refs.append(ref)
        if ref not in cited:
            cited.append(ref)

    for topic, loaded in current_courses(session):
        for doc in loaded.lessons.values():
            for block in doc.blocks:
                ref = PassageLessonRefDTO(
                    topic=topic, key=doc.key, version=doc.version, block_id=block.id
                )
                if isinstance(block, ShownResearch):
                    if (
                        block.passage_id == passage_id
                        and not block.abstract
                        and block.paper_id == paper_id
                        and block.source_id == passage.source_id
                    ):
                        shown("research", block.quote, block.char_start, block.char_end, ref)
                    continue
                records = [
                    rec
                    for support in getattr(block, "sentence_support", [])
                    for rec in support.support_records
                    if rec.passage_id == passage_id
                ]
                if not records:
                    continue
                for rec in records:
                    start, end = rec.char_start, rec.char_end
                    if rec.reference_quote and start is not None and end is not None:
                        shown("reference", rec.reference_quote, start, end, ref)
    if not spans:  # cited without a quote, or no quote still matches: nothing is shown
        return None
    quotes = [
        PassageQuoteDTO(
            kind="research" if kind == "research" else "reference",
            quote=quote,
            char_start=start,
            char_end=end,
            shown_in=refs,
        )
        for (kind, start, end, quote), refs in sorted(
            spans.items(), key=lambda item: (item[0][1], item[0][2], item[0][0])
        )
    ]
    return PassageQuotesDTO(
        paper_id=paper_id,
        passage_id=passage_id,
        section_path=passage.section_path,
        quotes=quotes,
        cited_by=cited,
    )
