"""The committed OpenAPI schema (docs/api/openapi.json) matches the API (plan B12)."""

from __future__ import annotations

import json

from scripts.export_openapi import OUT, render, schema


def test_the_committed_schema_is_current() -> None:
    assert OUT.exists(), "docs/api/openapi.json is missing: run `make openapi`"
    assert OUT.read_text(encoding="utf-8") == render(schema()), (
        "the API changed: run `make openapi` and commit docs/api/openapi.json"
    )


def test_the_schema_is_independent_of_the_environment(monkeypatch: object) -> None:
    import pytest

    assert isinstance(monkeypatch, pytest.MonkeyPatch)
    monkeypatch.setenv("LANDSCAPE_GLOBAL_LIMIT_PER_HOUR", "7")
    monkeypatch.setenv("API_ACCEPT_NEW_JOBS", "false")
    assert render(schema()) == OUT.read_text(encoding="utf-8")


def test_every_api_path_is_in_the_schema() -> None:
    paths = set(json.loads(OUT.read_text(encoding="utf-8"))["paths"])
    assert {
        "/api/health",
        "/api/landscapes",
        "/api/landscapes/{slug}",
        "/api/landscapes/{slug}/graph",
        "/api/landscapes/{slug}/papers",
        "/api/jobs/{job_id}",
        "/api/papers/{arxiv_id}",
        "/api/topics",
        "/api/courses/{slug}",
        "/api/courses/{slug}/lessons/{scope}/{lesson_id}",
        "/api/concepts/{slug}",
        "/api/papers/{arxiv_id}/passages/{passage_id}",
    } <= paths
