"""Shared pytest fixtures.

pytest discovers this file automatically; fixtures defined here are available to
every test module without importing them.
"""

from __future__ import annotations

import socket
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import create_app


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

    def _blocked(*args: object, **kwargs: object) -> None:
        raise RuntimeError("network access is forbidden in offline tests (mark with @live)")

    monkeypatch.setattr(socket.socket, "connect", _blocked)
