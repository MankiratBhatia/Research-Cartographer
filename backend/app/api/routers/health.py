"""Health check endpoint.

Reports liveness plus subsystem readiness. In Phase 0 the db/index/embedder
fields are constant placeholders — they are declared now so the response
contract does not change when those subsystems are introduced.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app import __version__
from app.config import get_settings

router = APIRouter(prefix="/api", tags=["health"])

# Readiness states a subsystem can report. "unchecked" means the subsystem does
# not exist yet in this phase.
SubsystemStatus = Literal["ok", "degraded", "unavailable", "unchecked"]


class HealthResponse(BaseModel):
    """Response body for GET /api/health."""

    status: Literal["ok"] = Field(description="Overall liveness of the API process.")
    version: str = Field(description="Application version.")
    environment: str = Field(description="Deployment environment name.")
    db: SubsystemStatus = Field(description="Database readiness (Phase 2).")
    index: SubsystemStatus = Field(description="Vector index readiness (Phase 3).")
    embedder: SubsystemStatus = Field(description="Embedding model readiness (Phase 3).")


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Liveness and subsystem readiness",
)
def health() -> HealthResponse:
    """Return process liveness and subsystem readiness."""
    settings = get_settings()
    return HealthResponse(
        status="ok",
        version=__version__,
        environment=settings.environment,
        db="unchecked",
        index="unchecked",
        embedder="unchecked",
    )
