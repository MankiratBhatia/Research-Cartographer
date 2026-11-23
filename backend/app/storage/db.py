"""Engine and session plumbing.

Dependency rule: may import only `app.config`.
"""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.config import REPO_ROOT, get_settings


def resolve_database_url(url: str) -> str:
    """Anchor a relative SQLite path at the repo root, so the CWD never picks the file.

    `sqlite:///./data/app.db` means the same file whether run from the repo root,
    `backend/` or a test. In-memory and absolute paths, and non-SQLite URLs, pass through.
    """
    parsed = make_url(url)
    if parsed.get_backend_name() != "sqlite" or not parsed.database:
        return url
    if parsed.database == ":memory:" or parsed.database.startswith("file:"):
        return url
    path = Path(parsed.database)
    if not path.is_absolute():
        path = REPO_ROOT / path
    return parsed.set(database=str(path)).render_as_string(hide_password=False)


def _enable_sqlite_foreign_keys(dbapi_connection: Any, _record: Any) -> None:
    # SQLite ignores FOREIGN KEY clauses unless this is switched on per connection.
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def make_engine(url: str | None = None) -> Engine:
    """Build an engine for `url` (default: `Settings.database_url`)."""
    resolved = resolve_database_url(url or get_settings().database_url)
    parsed = make_url(resolved)
    database = parsed.database
    if parsed.get_backend_name() == "sqlite" and database and database != ":memory:":
        Path(database).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(resolved)
    if engine.dialect.name == "sqlite":
        # The journal stays SQLite's default (rollback, not WAL): the evaluation harness copies
        # database files byte for byte, and under WAL recent commits live in a side file that
        # such a copy misses. The API and the worker share the file through the driver's busy
        # timeout (5 s by default), which suits their short write transactions.
        event.listen(engine, "connect", _enable_sqlite_foreign_keys)
    return engine


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


@lru_cache(maxsize=4)
def _shared_engine(url: str) -> Engine:
    return make_engine(url)


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one session per request, committed by the caller."""
    engine = _shared_engine(resolve_database_url(get_settings().database_url))
    with make_session_factory(engine)() as session:
        yield session
