"""A paper, one of its insights and the evidence spans grounding it (plan 14.1, step B8).

A paper can have several insights (one per prompt version and model). The one shown is
`?insight_id=` when given (it must be this paper's), else the newest `ok` insight, else the
newest of any status, among the insights that are current. An insight is stale when the
paper's title or abstract changed after it was extracted (its `source_hash` no longer matches,
e.g. after an arXiv revision was re-ingested): its offsets no longer point into the shown
text, so a stale insight is never the default and, when asked for, comes with no evidence.
`insights` lists them all, so a client can switch. Graph edges and open
problems name the insight they come from (`evidence_insight_id`, `insight_id`).

`GET /api/papers/{arxiv_id}/passages/{passage_id}` (learning step A4.6) serves one passage of
the paper's full text only as far as a current A4 lesson shows it: its section path and the
quote spans current lessons show, never the rest of the passage (sources policy section 3,
`app.api.course_reads.passage_view`). A passage no current lesson quotes (one cited only by a
support record without a quote included), another paper's passage and an unknown one are the
same 404. Its route is declared before the paper's, whose
`{arxiv_id:path}` would otherwise take the whole address.

Layering: api.
"""

from __future__ import annotations

import re
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.api.course_reads import passage_view
from app.api.deps import get_session
from app.api.errors import ApiError, ApiErrorCode, problems
from app.api.schemas import (
    EvidenceDTO,
    InsightDTO,
    InsightRefDTO,
    PaperDetailDTO,
    PaperDTO,
    PassageQuotesDTO,
)
from app.storage.models import Insight, InsightStatus, Paper
from app.storage.repositories import InsightRepository, insight_source_hash

router = APIRouter(prefix="/api/papers", tags=["papers"])

SessionDep = Annotated[Session, Depends(get_session)]
# New-style (2401.00001) and old-style (hep-th/9901001) arXiv ids, without a version suffix.
ARXIV_ID = re.compile(r"(\d{4}\.\d{4,5}|[a-z][a-z\-]*(\.[A-Z]{2})?/\d{7})")


def _paper(row: Paper) -> PaperDTO:
    return PaperDTO(
        id=row.id,
        title=row.title,
        abstract=row.abstract,
        authors=[link.author.name for link in row.authors],
        published_at=row.published_at,
        year=row.published_at.year if row.published_at is not None else None,
        primary_category=row.primary_category,
        categories=list(row.categories),
        abs_url=row.abs_url,
        pdf_url=row.pdf_url,
        doi=row.doi,
    )


def _ref(row: Insight, current_hash: str) -> InsightRefDTO:
    return InsightRefDTO(
        id=row.id,
        status=row.status.value,
        model=row.model,
        prompt_version=row.prompt_version,
        created_at=row.created_at,
        stale=row.source_hash != current_hash,
    )


def _insight(row: Insight, current_hash: str) -> InsightDTO:
    return InsightDTO(
        **_ref(row, current_hash).model_dump(),
        problem=row.problem,
        method_name=row.method_name,
        method_summary=row.method_summary,
        contributions=list(row.contributions),
        techniques=list(row.techniques),
        tasks=list(row.tasks),
        datasets=list(row.datasets),
        metrics=list(row.metrics) if row.metrics is not None else None,
        limitations=list(row.limitations),
        builds_on=list(row.builds_on),
        paper_type=row.paper_type.value if row.paper_type is not None else None,
        novelty_claim=row.novelty_claim,
        confidence=row.confidence,
        verified=row.verified,
        dropped_fields=list(row.dropped_fields),
    )


def _choose(insights: list[Insight], insight_id: int | None, current_hash: str) -> Insight | None:
    if insight_id is not None:
        for row in insights:
            if row.id == insight_id:
                return row
        raise ApiError(ApiErrorCode.INSIGHT_NOT_FOUND, 404)
    current = [row for row in insights if row.source_hash == current_hash]  # newest first
    for row in current:
        if row.status is InsightStatus.OK:
            return row
    return current[0] if current else None


@router.get(
    "/{arxiv_id:path}/passages/{passage_id}",
    response_model=PassageQuotesDTO,
    summary="What current lessons quote of one passage of a paper's full text",
    responses=problems(404, 422),
)
def get_passage(
    arxiv_id: Annotated[
        str,
        Path(max_length=40, pattern=f"^(?:{ARXIV_ID.pattern})$", description="An arXiv id."),
    ],
    passage_id: Annotated[int, Path(ge=1, le=2**31 - 1)],
    session: SessionDep,
) -> PassageQuotesDTO:
    view = passage_view(session, arxiv_id, passage_id)
    if view is None:
        raise ApiError(ApiErrorCode.PASSAGE_NOT_FOUND, 404)
    return view


@router.get(
    "/{arxiv_id:path}",
    response_model=PaperDetailDTO,
    summary="A paper with its insight and evidence spans",
    responses=problems(404, 422),
)
def get_paper(
    arxiv_id: str,
    session: SessionDep,
    insight_id: Annotated[int | None, Query(ge=1, le=2**31 - 1)] = None,
) -> PaperDetailDTO:
    if len(arxiv_id) > 40 or not ARXIV_ID.fullmatch(arxiv_id):
        raise ApiError(ApiErrorCode.PAPER_NOT_FOUND, 404)
    row = session.get(Paper, arxiv_id)
    if row is None:
        raise ApiError(ApiErrorCode.PAPER_NOT_FOUND, 404)
    insights = InsightRepository(session).for_paper(arxiv_id)
    current_hash = insight_source_hash(row.title, row.abstract)
    chosen = _choose(insights, insight_id, current_hash)
    spans = (
        sorted(chosen.spans, key=lambda s: (s.field, s.char_start, s.id))
        if chosen is not None and chosen.source_hash == current_hash
        else []
    )
    return PaperDetailDTO(
        paper=_paper(row),
        insight=_insight(chosen, current_hash) if chosen is not None else None,
        evidence=[
            EvidenceDTO(
                id=s.id,
                field=s.field,
                quote=s.quote,
                source=s.source.value,
                char_start=s.char_start,
                char_end=s.char_end,
                match_score=s.match_score,
            )
            for s in spans
        ],
        insights=[_ref(r, current_hash) for r in insights],
    )
