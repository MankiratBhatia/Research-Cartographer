"""Recently built landscapes, for the home page (plan 14.1, step B9).

Layering: api.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_session
from app.api.errors import problems
from app.api.schemas import TopicSummary
from app.storage.repositories import LandscapeRepository

router = APIRouter(prefix="/api/topics", tags=["topics"])


@router.get(
    "",
    response_model=list[TopicSummary],
    summary="Recently built landscapes, newest first",
    responses=problems(422),
)
def list_topics(
    session: Annotated[Session, Depends(get_session)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[TopicSummary]:
    return [
        TopicSummary(
            slug=topic.slug,
            topic=topic.raw_query,
            landscape_id=row.id,
            version=row.version,
            generated_at=row.generated_at,
            paper_count=count,
        )
        for row, topic, count in LandscapeRepository(session).recent_current(limit)
    ]
