"""FastAPI application entry point.

This is the assembly point: it loads settings, configures logging, creates the
app, applies middleware, and registers routers. No other module performs this
kind of top-level wiring.

Run with:  uvicorn app.main:app --reload
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.routers import health
from app.config import Settings, get_settings
from app.logging_conf import configure_logging, get_logger

log = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Run startup and shutdown work.

    Later phases load the embedding model and open the database here.
    """
    settings = get_settings()
    log.info(
        "application_startup",
        version=__version__,
        environment=settings.environment,
        log_level=settings.log_level,
    )
    yield
    log.info("application_shutdown", version=__version__)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build and configure the FastAPI application.

    Args:
        settings: Optional override, primarily for tests. Defaults to the
            cached process-wide Settings.
    """
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="research-cartographer",
        description=(
            "Turn an ML topic into a cited research landscape: themes, key papers, "
            "and how they connect."
        ),
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )

    # The frontend (Phase 8) is served from a different origin, so the browser
    # requires this API to explicitly allow it.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )

    app.include_router(health.router)

    return app


app = create_app()
