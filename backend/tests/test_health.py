"""Tests for the health endpoint: liveness, readiness and the generation switch.

`generation` must always agree with what `POST /api/landscapes` does for a topic that has no
landscape, so the matrix test checks both on the same app.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app import __version__
from app.api import readiness
from app.config import Settings
from app.main import create_app
from app.storage.db import make_engine
from app.worker import runner

KEYS = {"status", "version", "environment", "db", "index", "embedder", "worker", "generation"}
GENERATION_KEYS = {"available", "reason", "title", "detail", "llm_replies"}


def settings_for(engine: Engine, tmp_path: Path, **overrides: Any) -> Settings:
    """Settings that ignore `.env`, so the defaults under test are the code's own."""
    values: dict[str, Any] = {
        "database_url": engine.url.render_as_string(hide_password=False),
        "data_dir": tmp_path / "data",
        **overrides,
    }
    return Settings(_env_file=None, **values)


def health(settings: Settings) -> dict[str, Any]:
    with TestClient(create_app(settings)) as api:
        response = api.get("/api/health")
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    return body


def test_health_returns_200(client: TestClient) -> None:
    """The endpoint is reachable and reports success whatever the local database holds."""
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_health_reports_version(client: TestClient) -> None:
    body = client.get("/api/health").json()
    assert body["version"] == __version__


def test_health_response_shape(db_engine: Engine, tmp_path: Path) -> None:
    body = health(settings_for(db_engine, tmp_path))
    assert set(body) == KEYS
    assert set(body["generation"]) == GENERATION_KEYS
    assert body["index"] == "unchecked"  # there is no separate vector index


# ----------------------------------------------------------------------- the generation switch
def test_the_defaults_are_development_mode(db_engine: Engine, tmp_path: Path) -> None:
    """Out of the box no new build is accepted and no worker runs in the API."""
    body = health(settings_for(db_engine, tmp_path))
    assert body["worker"] == "external"
    assert body["generation"] == {
        "available": False,
        "reason": "NEW_JOBS_DISABLED",
        "title": "New landscapes paused",
        "detail": (
            "New landscapes are not being built right now; existing ones can still be read."
        ),
        "llm_replies": "live",
    }


CASES = [
    # (overrides, run a fake worker, expected reason, expected worker state)
    ({}, False, "NEW_JOBS_DISABLED", "external"),
    ({"landscape_global_limit_per_hour": 3}, False, None, "external"),
    (
        {"landscape_global_limit_per_hour": 3, "api_accept_new_jobs": False},
        False,
        "NEW_JOBS_DISABLED",
        "external",
    ),
    ({"landscape_global_limit_per_hour": 3, "api_run_worker": True}, True, None, "running"),
    ({"api_run_worker": True}, True, "NEW_JOBS_DISABLED", "running"),
    # The worker refuses to start without USD_TO_INR, so its thread dies at once.
    (
        {"landscape_global_limit_per_hour": 3, "api_run_worker": True, "usd_to_inr": None},
        False,
        "WORKER_UNAVAILABLE",
        "stopped",
    ),
]


@pytest.mark.parametrize(("overrides", "idle_worker", "reason", "worker"), CASES)
def test_health_agrees_with_what_a_post_does(
    db_engine: Engine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    overrides: dict[str, Any],
    idle_worker: bool,
    reason: str | None,
    worker: str,
) -> None:
    if idle_worker:  # waits for its stop signal and never touches a job

        async def idle(settings: Settings, stop: asyncio.Event) -> None:
            await stop.wait()

        monkeypatch.setattr(runner, "run_worker", idle)
    settings = settings_for(db_engine, tmp_path, **{"usd_to_inr": 80.0, **overrides})
    with TestClient(create_app(settings)) as api:
        background = api.app.state.worker  # type: ignore[attr-defined]
        if worker == "stopped":
            background._thread.join(5)
        body = api.get("/api/health").json()
        posted = api.post("/api/landscapes", json={"topic": "RAG"})

    assert body["worker"] == worker
    assert body["generation"]["available"] is (reason is None)
    assert body["generation"]["reason"] == reason
    if reason is None:
        assert posted.status_code == 202
        assert body["generation"]["title"] is None and body["generation"]["detail"] is None
    else:
        assert posted.status_code == 503
        problem = posted.json()
        assert problem["code"] == reason
        assert (problem["title"], problem["detail"]) == (
            body["generation"]["title"],
            body["generation"]["detail"],
        )


def test_fixture_mode_is_reported(db_engine: Engine, tmp_path: Path) -> None:
    body = health(settings_for(db_engine, tmp_path, use_llm_fixtures=True))
    assert body["generation"]["llm_replies"] == "fixtures"


def test_no_secret_reaches_the_response(db_engine: Engine, tmp_path: Path) -> None:
    secret = "sk-ant-health-test-not-a-real-key"
    settings = settings_for(
        db_engine,
        tmp_path,
        anthropic_api_key=secret,
        landscape_global_limit_per_hour=3,
        usd_to_inr=80.0,
    )
    with TestClient(create_app(settings)) as api:
        raw = api.get("/api/health").text
    assert secret not in raw and "sk-ant" not in raw


# ------------------------------------------------------------------------------- the database
def test_a_migrated_database_is_ok(db_engine: Engine, tmp_path: Path) -> None:
    assert health(settings_for(db_engine, tmp_path))["db"] == "ok"


def test_a_database_behind_the_newest_migration_is_degraded(
    db_engine: Engine, tmp_path: Path
) -> None:
    with db_engine.begin() as conn:
        conn.execute(text("UPDATE alembic_version SET version_num = '0001'"))
    assert health(settings_for(db_engine, tmp_path))["db"] == "degraded"


def test_a_missing_sqlite_file_is_unavailable_and_not_created(tmp_path: Path) -> None:
    missing = tmp_path / "nowhere" / "absent.db"
    engine = make_engine(f"sqlite:///{missing}")
    try:
        assert readiness.database_status(engine) == "unavailable"
    finally:
        engine.dispose()
    assert not missing.exists()


def test_an_unmigrated_database_is_unavailable(tmp_path: Path) -> None:
    path = tmp_path / "empty.db"
    engine = make_engine(f"sqlite:///{path}")
    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE unrelated (x INTEGER)"))
        assert readiness.database_status(engine) == "unavailable"
    finally:
        engine.dispose()


def test_the_migration_head_is_the_newest_script() -> None:
    head = readiness.migration_head()
    scripts = Path(__file__).resolve().parents[1] / "app" / "storage" / "migrations" / "versions"
    assert head is not None and any(p.name.startswith(head) for p in scripts.glob("*.py"))


# ------------------------------------------------------------------------------- the embedder
def test_the_embedder_is_ok_only_when_its_files_are_cached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import huggingface_hub

    seen: list[str] = []

    def cached(repo_id: str, filename: str) -> str | None:
        seen.append(repo_id)
        return "/cache/config.json" if repo_id == "org/present" else None

    monkeypatch.setattr(huggingface_hub, "try_to_load_from_cache", cached)
    assert readiness.embedder_status("org/present") == "ok"
    assert readiness.embedder_status("org/absent") == "unavailable"
    assert seen == ["org/present", "org/absent"]


def test_an_invalid_model_name_is_unavailable_not_an_error() -> None:
    assert readiness.embedder_status("not a valid repo id!") == "unavailable"
