"""Health check endpoint.

Reports liveness, subsystem readiness and whether new landscapes can be built right now
(`generation`), so a client can say "generation is temporarily unavailable" before a user
submits a topic. Every check is local: nothing here calls arXiv or a model provider, loads the
embedder or reveals a secret. The response always has status 200 while the process is alive;
readiness lives in the fields.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app import __version__
from app.api.readiness import (
    LlmReplies,
    SubsystemStatus,
    WorkerState,
    database_status,
    embedder_status,
    generation_status,
    llm_replies,
    worker_state,
)
from app.config import Settings

router = APIRouter(prefix="/api", tags=["health"])


class GenerationInfo(BaseModel):
    """Whether `POST /api/landscapes` would start a new build now (rate limits aside)."""

    available: bool = Field(
        description="True when a request for a topic with no current landscape would be "
        "queued. Cached landscapes and running jobs are served either way."
    )
    reason: str | None = Field(
        default=None,
        description="When unavailable, the error `code` a POST would return "
        "(`NEW_JOBS_DISABLED` or `WORKER_UNAVAILABLE`).",
    )
    title: str | None = Field(default=None, description="A fixed short summary of `reason`.")
    detail: str | None = Field(default=None, description="A fixed sentence for a person.")
    llm_replies: LlmReplies = Field(
        description="`fixtures` when model replies are replayed from recorded files "
        "(`USE_LLM_FIXTURES`), so a build sends no request and its text is not live output; "
        "`live` otherwise."
    )


class HealthResponse(BaseModel):
    """Response body for GET /api/health."""

    status: Literal["ok"] = Field(description="Overall liveness of the API process.")
    version: str = Field(description="Application version.")
    environment: str = Field(description="Deployment environment name.")
    db: SubsystemStatus = Field(
        description="`ok` at the newest migration, `degraded` at another one, `unavailable` "
        "when the database cannot be read (or a SQLite file does not exist)."
    )
    index: SubsystemStatus = Field(
        description="Always `unchecked`: there is no separate vector index (similarity runs "
        "over stored embeddings)."
    )
    embedder: SubsystemStatus = Field(
        description="`ok` when the embedding model's files are in the local cache, "
        "`unavailable` when a build would have to download them. Never loaded by this check."
    )
    worker: WorkerState = Field(
        description="`running` or `stopped`: the worker inside this process "
        "(`API_RUN_WORKER`). `external`: this process runs none, and one started separately "
        "(`make worker`) cannot be seen from here."
    )
    generation: GenerationInfo


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Liveness, readiness and whether new landscapes can be built",
)
def health(request: Request) -> HealthResponse:
    """Return process liveness, subsystem readiness and the generation switch's state."""
    settings: Settings = request.app.state.settings
    worker = request.app.state.worker
    generation = generation_status(settings, worker)
    return HealthResponse(
        status="ok",
        version=__version__,
        environment=settings.environment,
        db=database_status(request.app.state.engine),
        index="unchecked",
        embedder=embedder_status(settings.embedding_model),
        worker=worker_state(worker),
        generation=GenerationInfo(
            available=generation.available,
            reason=generation.reason.value if generation.reason else None,
            title=generation.title,
            detail=generation.detail,
            llm_replies=llm_replies(settings),
        ),
    )
