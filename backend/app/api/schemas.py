"""Response and request models of the HTTP API (plan sections 6.3 and 14.1).

The landscape document and the graph are served in their own contract models
(`app.landscape.dto`, `app.graph.dto`); this module holds the rest. Every model here is what
the OpenAPI schema (and so the generated frontend types) describes.

Layering: api; Pydantic and the two contract DTO modules only.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.landscape.dto import LandscapePaperDTO


def _as_utc(value: datetime) -> datetime:
    """SQLite returns naive datetimes; every stored time is UTC, so say so."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


UTCDateTime = Annotated[datetime, AfterValidator(_as_utc)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ------------------------------------------------------------------------- landscapes
class CreateLandscapeRequest(_Model):
    # The configured TOPIC_MAX_LENGTH (at most 1000) is checked by the route; this bound
    # only stops an oversized body from being parsed as a topic at all.
    topic: str = Field(
        min_length=1, max_length=1000, description="The research topic, in plain words."
    )
    force_refresh: bool = Field(
        default=False,
        description="Build a new version even if a current landscape exists (a paid job).",
    )


class LandscapeCached(_Model):
    """200: the topic already has a current landscape; no job was created."""

    slug: str
    landscape_id: int
    version: int
    cached: Literal[True] = True


class JobAccepted(_Model):
    """202: a job builds the landscape; poll `status_url`."""

    job_id: UUID
    slug: str
    joined: bool = Field(description="True when the request joined a job already in flight.")
    status_url: str
    cancel_token: str | None = Field(
        default=None,
        description=(
            "Only for the request that created the job: send it as `X-Cancel-Token` to "
            "`DELETE /api/jobs/{job_id}`. A request that joined a job gets none."
        ),
    )


class PapersPage(_Model):
    total: int = Field(description="Papers matching the filters, before paging.")
    limit: int
    offset: int
    items: list[LandscapePaperDTO]


class TopicSummary(_Model):
    slug: str
    topic: str
    landscape_id: int
    version: int
    generated_at: UTCDateTime
    paper_count: int


# ------------------------------------------------------------------------------- jobs
JobStatusValue = Literal["queued", "running", "complete", "failed", "cancelled"]
StageValue = Literal["search", "rank", "extract", "graph", "map", "done"]


class JobErrorDTO(_Model):
    code: str = Field(description="A pipeline failure code (see the error catalogue).")
    title: str
    detail: str = Field(description="A fixed sentence for the code; never exception text.")


class JobStatusDTO(_Model):
    job_id: UUID
    slug: str
    topic: str
    status: JobStatusValue
    stage: StageValue
    progress: float = Field(ge=0.0, le=1.0, description="Progress within the current stage.")
    stage_detail: dict[str, int | float | bool] = Field(
        description="Counts the current stage reports (papers found, papers done, ...)."
    )
    error: JobErrorDTO | None
    landscape_id: int | None = Field(description="Set once the job is complete.")
    created_at: UTCDateTime
    started_at: UTCDateTime | None
    finished_at: UTCDateTime | None


# ----------------------------------------------------------------------------- papers
class PaperDTO(_Model):
    id: str
    title: str
    abstract: str
    authors: list[str]
    published_at: UTCDateTime | None
    year: int | None
    primary_category: str | None
    categories: list[str]
    abs_url: str | None
    pdf_url: str | None
    doi: str | None


class InsightRefDTO(_Model):
    id: int
    status: str
    model: str
    prompt_version: str
    created_at: UTCDateTime
    stale: bool = Field(
        description=(
            "The paper's title or abstract changed since this insight was extracted: its "
            "evidence offsets no longer point into the current text, so none are returned."
        )
    )


class InsightDTO(InsightRefDTO):
    problem: str | None
    method_name: str | None
    method_summary: str | None
    contributions: list[str]
    techniques: list[str]
    tasks: list[str]
    datasets: list[str]
    metrics: list[dict[str, Any]] | None
    limitations: list[str]
    builds_on: list[str]
    paper_type: str | None
    novelty_claim: str | None
    confidence: float
    verified: bool
    dropped_fields: list[str]


class EvidenceDTO(_Model):
    id: int
    field: str = Field(description="The insight field the quote grounds, e.g. contributions[0].")
    quote: str
    source: str = Field(description="Where the quote was found (title or abstract).")
    char_start: int
    char_end: int
    match_score: float


class PaperDetailDTO(_Model):
    paper: PaperDTO
    insight: InsightDTO | None = Field(
        description=(
            "The requested insight, else the newest current `ok` one, else the newest "
            "current one; None when every stored insight is stale."
        )
    )
    evidence: list[EvidenceDTO] = Field(
        description="The spans grounding `insight`, offsets into the current text; empty "
        "for a stale insight."
    )
    insights: list[InsightRefDTO] = Field(description="Every insight stored for the paper.")
