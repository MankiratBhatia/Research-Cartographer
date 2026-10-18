"""Shared pytest fixtures.

pytest discovers this file automatically; fixtures defined here are available to
every test module without importing them.
"""

from __future__ import annotations

import socket
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.config import get_settings
from app.main import create_app
from app.storage.db import make_engine


@pytest.fixture(autouse=True)
def clear_settings_cache() -> Iterator[None]:
    """Reset the cached Settings before and after every test.

    Autouse so no test can be polluted by environment overrides made by another.
    """
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def app() -> FastAPI:
    """A freshly built application instance."""
    return create_app()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    """An HTTP client that calls the app in-process (no server, no network)."""
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def forbid_network(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail loudly if a non-`live` test tries to open a real network connection."""
    if request.node.get_closest_marker("live"):
        return

    real_connect = socket.socket.connect

    def _guarded(self: socket.socket, address: object, *args: object, **kwargs: object) -> None:
        # Loopback is allowed: on Windows asyncio builds its event loop on a
        # loopback socketpair, so blocking it would break every async test.
        host = address[0] if isinstance(address, tuple) and address else None
        if host in ("127.0.0.1", "::1", "localhost"):
            return real_connect(self, address, *args, **kwargs)  # type: ignore[arg-type]
        raise RuntimeError("network access is forbidden in offline tests (mark with @live)")

    monkeypatch.setattr(socket.socket, "connect", _guarded)


# ------------------------------------------------------------------ storage fixtures
@pytest.fixture
def db_engine(tmp_path: Path) -> Iterator[Engine]:
    """A fresh SQLite file built by the real Alembic migration (not `create_all`)."""
    url = f"sqlite:///{tmp_path / 'repo.db'}"
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    engine = make_engine(url)
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(db_engine: Engine) -> Iterator[Session]:
    with Session(db_engine) as session:
        yield session
