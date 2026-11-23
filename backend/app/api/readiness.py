"""Readiness checks for `/api/health`, and the one rule for whether new landscapes can be built.

`generation_status` is the single definition of "can a request start a new (paid) job": both
`POST /api/landscapes` and `/api/health` call it, so the health report can never disagree with
what a POST would do. A worker in another process (`make worker`) cannot be seen from here, so
with no in-process worker the report says `external` and a queued job waits for one.

Every check is local and cheap: the database check asks Alembic for the current revision
(and never creates a missing SQLite file), and the embedder check looks for the model's files
in the local Hugging Face cache without loading or downloading anything.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal, Protocol

from sqlalchemy import Engine, inspect
from sqlalchemy.exc import SQLAlchemyError

from app.api.errors import ApiErrorCode, api_message
from app.config import Settings

SubsystemStatus = Literal["ok", "degraded", "unavailable", "unchecked"]
WorkerState = Literal["external", "running", "stopped"]
LlmReplies = Literal["live", "fixtures"]

_MIGRATIONS = Path(__file__).resolve().parent.parent / "storage" / "migrations"


class WorkerHandle(Protocol):
    def is_alive(self) -> bool: ...


@dataclass(frozen=True)
class GenerationStatus:
    """Whether a request that needs a new job would be accepted, and if not, why."""

    available: bool
    reason: ApiErrorCode | None = None

    @property
    def title(self) -> str | None:
        return api_message(self.reason)[0] if self.reason else None

    @property
    def detail(self) -> str | None:
        return api_message(self.reason)[1] if self.reason else None


def generation_status(settings: Settings, worker: WorkerHandle | None) -> GenerationStatus:
    """The rule `POST /api/landscapes` applies before creating a new job (rate limits aside)."""
    if not settings.api_accept_new_jobs or settings.landscape_global_limit_per_hour == 0:
        return GenerationStatus(False, ApiErrorCode.NEW_JOBS_DISABLED)
    if worker is not None and not worker.is_alive():
        return GenerationStatus(False, ApiErrorCode.WORKER_UNAVAILABLE)
    return GenerationStatus(True)


def worker_state(worker: WorkerHandle | None) -> WorkerState:
    if worker is None:
        return "external"
    return "running" if worker.is_alive() else "stopped"


def llm_replies(settings: Settings) -> LlmReplies:
    return "fixtures" if settings.use_llm_fixtures else "live"


@lru_cache(maxsize=1)
def migration_head() -> str | None:
    """The newest Alembic revision in this checkout (read from the migration scripts)."""
    from alembic.script import ScriptDirectory  # local: only health needs it

    return ScriptDirectory(str(_MIGRATIONS)).get_current_head()


def database_status(engine: Engine) -> SubsystemStatus:
    """`ok` at the migration head, `degraded` at another revision, else `unavailable`."""
    url = engine.url
    database = url.database
    on_disk = (
        url.get_backend_name() == "sqlite"
        and bool(database)
        and database != ":memory:"
        and not str(database).startswith("file:")
    )
    if on_disk and not Path(str(database)).is_file():
        return "unavailable"  # connecting would create an empty file
    from alembic.runtime.migration import MigrationContext  # local: only health needs it

    try:
        with engine.connect() as conn:
            if not inspect(conn).has_table("alembic_version"):
                return "unavailable"  # never migrated
            revision = MigrationContext.configure(conn).get_current_revision()
    except SQLAlchemyError:
        return "unavailable"
    return "ok" if revision is not None and revision == migration_head() else "degraded"


def embedder_status(model_name: str) -> SubsystemStatus:
    """`ok` when the model's files are in the local cache; nothing is loaded or downloaded."""
    try:
        from huggingface_hub import try_to_load_from_cache
    except ImportError:  # pragma: no cover - installed with sentence-transformers
        return "unchecked"
    try:
        found = try_to_load_from_cache(repo_id=model_name, filename="config.json")
    except Exception:  # an invalid repo id, an unreadable cache
        return "unavailable"
    return "ok" if isinstance(found, str) else "unavailable"
