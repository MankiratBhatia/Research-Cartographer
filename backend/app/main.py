"""FastAPI application entry point.

This is the assembly point: it loads settings, configures logging, creates the
app, applies middleware, and registers routers. No other module performs this
kind of top-level wiring (the worker's own process entry point, `app.worker.runner
.run_worker`, wires the worker when it runs on its own, `make worker`).

Run with:  uvicorn app.main:app --reload
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.deps import Limits, RateLimiter
from app.api.errors import install_error_handlers
from app.api.routers import concepts, courses, health, jobs, landscapes, papers, topics
from app.config import Settings, get_settings
from app.logging_conf import configure_logging, get_logger
from app.storage.db import make_engine, make_session_factory
from app.worker.runner import BackgroundWorker

log = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Start the worker (when `API_RUN_WORKER`), and stop it and the engine on shutdown."""
    settings: Settings = app.state.settings
    log.info(
        "application_startup",
        version=__version__,
        environment=settings.environment,
        log_level=settings.log_level,
        run_worker=settings.api_run_worker,
    )
    worker = BackgroundWorker(settings) if settings.api_run_worker else None
    if worker is not None:
        worker.start()
    app.state.worker = worker
    try:
        yield
    finally:
        if worker is not None:
            worker.stop()
        app.state.engine.dispose()
        log.info("application_shutdown", version=__version__)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build and configure the FastAPI application.

    Args:
        settings: Optional override, primarily for tests. Defaults to the
            cached process-wide Settings. The database, the rate limit and the
            worker switch are all taken from it.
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
    engine = make_engine(settings.database_url)
    app.state.settings = settings
    app.state.engine = engine
    app.state.sessions = make_session_factory(engine)
    app.state.limits = Limits(
        per_address=RateLimiter(settings.landscape_rate_limit_per_hour),
        # A limit of 0 never reaches the limiter: the route refuses new jobs first.
        overall=RateLimiter(max(1, settings.landscape_global_limit_per_hour)),
    )
    app.state.worker = None

    # The frontend (Phase 8) is served from a different origin, so the browser
    # requires this API to explicitly allow it.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=["Retry-After", "Location"],
    )
    install_error_handlers(app)

    app.include_router(health.router)
    app.include_router(landscapes.router)
    app.include_router(jobs.router)
    app.include_router(papers.router)
    app.include_router(topics.router)
    app.include_router(courses.router)
    app.include_router(concepts.router)

    return app


app = create_app()
