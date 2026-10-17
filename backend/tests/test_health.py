"""Tests for the health endpoint."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app import __version__


def test_health_returns_200(client: TestClient) -> None:
    """The endpoint is reachable and reports success."""
    response = client.get("/api/health")
    assert response.status_code == 200


def test_health_reports_version(client: TestClient) -> None:
    """The reported version matches the package version."""
    body = client.get("/api/health").json()
    assert body["version"] == __version__


def test_health_response_shape(client: TestClient) -> None:
    """The response contains every field of the documented contract."""
    body = client.get("/api/health").json()
    assert set(body) == {"status", "version", "environment", "db", "index", "embedder"}
    assert body["status"] == "ok"


def test_health_subsystems_unchecked_in_phase_0(client: TestClient) -> None:
    """Subsystems that do not exist yet report 'unchecked', not a false 'ok'."""
    body = client.get("/api/health").json()
    assert body["db"] == "unchecked"
    assert body["index"] == "unchecked"
    assert body["embedder"] == "unchecked"


def test_openapi_schema_generates(client: TestClient) -> None:
    """The OpenAPI schema builds and includes the health path.

    Phase 8 generates frontend TypeScript types from this schema, so it must be
    valid from day one.
    """
    response = client.get("/openapi.json")
    assert response.status_code == 200
    assert "/api/health" in response.json()["paths"]
