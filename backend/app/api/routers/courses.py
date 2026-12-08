"""A4 courses: the outline and one lesson (learning step A4.6, plan section 8).

Both routes serve the topic's current format-2 course exactly as the course stage reloads it
from its rows (`app.pipeline.course_build.load_course_v2`, contract CC6): nothing is rebuilt
and the verification log is never served (contract section 4). The B0 concept course stays at
`GET /api/landscapes/{slug}/course`; a topic with only a B0 course has no course here.

A lesson key has one `/` (`library/<concept slug>` or `<topic slug>/<id>`, contract C10), so the
lesson route takes the key as its two path segments, `/lessons/{scope}/{lesson_id}`: the key
appears in the address as it is, with no encoded slash. Both segments are checked against the
key grammar; a well-formed key that is not one of this course's lessons is 404.

Layering: api.
"""

from __future__ import annotations

from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, Path
from sqlalchemy.orm import Session

from app.api.course_reads import RELOAD_ERRORS, lesson_layers
from app.api.deps import get_session
from app.api.errors import ApiError, ApiErrorCode, problems
from app.api.schemas import CourseOutlineDTO
from app.learn.blocks import LessonDocument
from app.learn.curriculum import SLUG as CONCEPT_SLUG
from app.learn.outline import LIBRARY_PREFIX
from app.pipeline.course_build import LoadedCourse, load_course_v2

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/courses", tags=["courses"])

SessionDep = Annotated[Session, Depends(get_session)]

# A topic slug (`app.core.topic.slugify`: lower-case letters and digits joined by hyphens).
TOPIC_SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
SLUG_MAX = 1000  # `TOPIC_MAX_LENGTH` is at most 1000, and a slug is never longer than its topic
# A topic lesson id (contract C10); a library concept slug is a subset of it.
LESSON_ID_PATTERN = r"^[a-z0-9][a-z0-9._-]{0,80}$"

TopicSlug = Annotated[
    str,
    Path(
        min_length=1,
        max_length=SLUG_MAX,
        pattern=TOPIC_SLUG_PATTERN,
        description="The topic's slug.",
    ),
]


def load(session: Session, slug: str) -> LoadedCourse:
    try:
        loaded = load_course_v2(session, slug)
    except RELOAD_ERRORS as exc:
        # Rows changed since the build: this course cannot be served as it was built.
        log.warning("course2_unavailable", slug=slug, error_type=type(exc).__name__)
        raise ApiError(ApiErrorCode.CURRICULUM_COURSE_UNAVAILABLE, 410) from None
    if loaded is None:
        raise ApiError(ApiErrorCode.CURRICULUM_COURSE_NOT_FOUND, 404)
    return loaded


@router.get(
    "/{slug}",
    response_model=CourseOutlineDTO,
    summary="A topic's course: outline, lesson summaries and coverage",
    responses=problems(404, 410, 422),
)
def get_course_outline(slug: TopicSlug, session: SessionDep) -> CourseOutlineDTO:
    loaded = load(session, slug)
    return CourseOutlineDTO(
        slug=slug,
        version=loaded.version,
        course=loaded.document,
        lesson_layers=lesson_layers(loaded),
    )


@router.get(
    "/{slug}/lessons/{scope}/{lesson_id}",
    response_model=LessonDocument,
    summary="One lesson of a topic's course (its key is `{scope}/{lesson_id}`)",
    responses=problems(404, 410, 422),
)
def get_lesson(
    slug: TopicSlug,
    scope: Annotated[
        str,
        Path(
            min_length=1,
            max_length=SLUG_MAX,
            pattern=TOPIC_SLUG_PATTERN,
            description="`library` for a shared library lesson, else the topic's slug.",
        ),
    ],
    lesson_id: Annotated[
        str,
        Path(
            min_length=1,
            max_length=81,
            pattern=LESSON_ID_PATTERN,
            description="A library concept's slug, or the topic lesson's id.",
        ),
    ],
    session: SessionDep,
) -> LessonDocument:
    # Contract C10: `library/<concept slug>` or `<this topic's slug>/<id>`.
    if scope + "/" == LIBRARY_PREFIX:
        key_ok = CONCEPT_SLUG.match(lesson_id) is not None
    else:
        key_ok = scope == slug
    if not key_ok:
        raise ApiError(ApiErrorCode.LESSON_NOT_FOUND, 404)  # cannot be a key of this course
    lesson = load(session, slug).lessons.get(f"{scope}/{lesson_id}")
    if lesson is None:
        raise ApiError(ApiErrorCode.LESSON_NOT_FOUND, 404)
    return lesson
