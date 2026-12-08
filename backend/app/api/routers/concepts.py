"""The concept library: one entry (learning step A4.6, plan section 8).

Served from the `curriculum_concepts` rows (`make curriculum-sync`) and the current A4 courses
as reloaded (`app.api.course_reads.concept_view`). Nothing is written.

Layering: api.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path
from sqlalchemy.orm import Session

from app.api.course_reads import concept_view
from app.api.deps import get_session
from app.api.errors import ApiError, ApiErrorCode, problems
from app.api.schemas import ConceptDTO

router = APIRouter(prefix="/api/concepts", tags=["courses"])

SessionDep = Annotated[Session, Depends(get_session)]
# A library concept slug (`app.learn.curriculum.SLUG`, pinned equal by a test).
CONCEPT_SLUG_PATTERN = r"^[a-z0-9][a-z0-9-]{0,80}$"


@router.get(
    "/{slug}",
    response_model=ConceptDTO,
    summary="A library concept: prerequisites, its lesson and the courses that use it",
    responses=problems(404, 422),
)
def get_concept(
    slug: Annotated[
        str,
        Path(min_length=1, max_length=81, pattern=CONCEPT_SLUG_PATTERN),
    ],
    session: SessionDep,
) -> ConceptDTO:
    concept = concept_view(session, slug)
    if concept is None:
        raise ApiError(ApiErrorCode.CONCEPT_NOT_FOUND, 404)
    return concept
