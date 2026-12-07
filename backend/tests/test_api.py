"""Phase 7 step S6: the HTTP API (plan 14.1 and 14.2, steps B4 to B11).

Every test builds the app over its own migrated SQLite file (`create_app(settings)`), with
the worker off. Jobs are run by a `Worker` driven directly: on stub stages for job-status
tests, and on the real stages (fake arXiv, fake embedder, scripted model, from
`test_resume.py`) for the end-to-end tests that build real landscapes. Nothing reaches the
network.
"""

from __future__ import annotations

import asyncio
import sqlite3
import uuid
import warnings
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import structlog
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.api.deps import OVERALL, Limits, LimitScope, RateLimiter
from app.api.errors import RATE_LIMITED_OVERALL_DETAIL, ApiErrorCode, api_message
from app.config import Settings
from app.main import create_app
from app.pipeline.errors import MESSAGES, PipelineErrorCode
from app.pipeline.orchestrator import PipelineOrchestrator
from app.pipeline.stages import StageContext
from app.storage.db import make_session_factory
from app.storage.models import (
    Insight,
    InsightStatus,
    Job,
    JobStage,
    JobStatus,
    Landscape,
    Paper,
)
from app.storage.repositories import (
    ABANDONED,
    JobRepository,
    TopicRepository,
    bind_lease_owner,
)
from app.worker import runner
from app.worker.runner import RunResult, Worker, WorkerConfig
from tests import test_resume as real
from tests.test_orchestrator import KEYS_STAGES, Stub
from tests.test_orchestrator import deps as stub_deps

PROBLEM = "application/problem+json"


@pytest.fixture(autouse=True)
def fresh_structlog() -> None:
    structlog.reset_defaults()


def app_settings(engine: Engine, tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "database_url": engine.url.render_as_string(hide_password=False),
        "usd_to_inr": 80.0,
        "data_dir": tmp_path / "data",
        # The default (0) creates no job; these tests drive job creation with fake stages.
        "landscape_global_limit_per_hour": 20,
        **overrides,
    }
    return Settings(_env_file=None, **values)


@pytest.fixture
def api(db_engine: Engine, tmp_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app(app_settings(db_engine, tmp_path))) as client:
        yield client


def worker(engine: Engine, orchestrator: PipelineOrchestrator, owner: str = "w") -> Worker:
    config = WorkerConfig(poll_seconds=0.01, max_attempts=3, resume_jobs=True)
    return Worker(make_session_factory(engine), orchestrator, config, owner=owner)


def real_worker(engine: Engine, tmp_path: Path) -> Worker:
    return worker(engine, PipelineOrchestrator(real.deps(tmp_path, real.Scripted())))


def jobs_count(engine: Engine) -> int:
    with Session(engine) as session:
        return session.scalar(select(func.count()).select_from(Job)) or 0


def assert_problem(response: Any, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status, response.text
    assert response.headers["content-type"].startswith(PROBLEM)
    body: dict[str, Any] = response.json()
    assert body["code"] == code and body["status"] == status
    assert set(body) == {"type", "title", "status", "detail", "instance", "code"}
    assert body["type"].startswith("urn:research-cartographer:problem:")
    return body


async def build(api: TestClient, engine: Engine, tmp_path: Path, **body: Any) -> dict[str, Any]:
    """POST a topic and run its job to completion on the real stages."""
    created = api.post("/api/landscapes", json={"topic": "RAG", **body})
    assert created.status_code == 202, created.text
    run = await real_worker(engine, tmp_path).run_once()
    assert run is not None and run.result is RunResult.COMPLETED
    job = api.get(f"/api/jobs/{created.json()['job_id']}").json()
    assert job["status"] == "complete" and job["landscape_id"] is not None
    return job


# --------------------------------------------------------------- POST /api/landscapes
def test_a_new_topic_queues_one_job_with_its_request(api: TestClient, db_engine: Engine) -> None:
    response = api.post("/api/landscapes", json={"topic": "retrieval augmented generation"})

    assert response.status_code == 202
    body = response.json()
    assert body["slug"] == "rag" and body["joined"] is False
    assert body["status_url"] == f"/api/jobs/{body['job_id']}" == response.headers["Location"]
    with Session(db_engine) as session:
        job = session.get(Job, uuid.UUID(body["job_id"]))
        assert job is not None and job.status is JobStatus.QUEUED
        assert job.checkpoint["request"] == {
            "topic": "retrieval augmented generation",
            "force_refresh": False,
        }
        # Only the token's hash is stored; the token itself went to the creator alone.
        assert set(job.checkpoint) == {"request", "cancel"}
        assert body["cancel_token"] not in str(job.checkpoint)
        assert len(job.checkpoint["cancel"]["token_sha256"]) == 64


def test_the_same_topic_joins_the_job_in_flight(api: TestClient, db_engine: Engine) -> None:
    first = api.post("/api/landscapes", json={"topic": "RAG"}).json()
    again = api.post("/api/landscapes", json={"topic": "retrieval augmented generation"})
    forced = api.post("/api/landscapes", json={"topic": "rag", "force_refresh": True})

    for response in (again, forced):
        assert response.status_code == 202
        assert response.json()["job_id"] == first["job_id"] and response.json()["joined"]
    assert jobs_count(db_engine) == 1


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"topic": ""}, "INVALID_REQUEST"),
        ({}, "INVALID_REQUEST"),
        ({"topic": "rag", "extra": 1}, "INVALID_REQUEST"),
        ({"topic": 7}, "INVALID_REQUEST"),
        ({"topic": "!!!"}, "INVALID_TOPIC"),
        ({"topic": "   "}, "INVALID_TOPIC"),
        ({"topic": "x" * 201}, "INVALID_TOPIC"),
    ],
)
def test_an_unusable_topic_is_a_typed_422_and_creates_nothing(
    api: TestClient, db_engine: Engine, body: dict[str, Any], code: str
) -> None:
    problem = assert_problem(api.post("/api/landscapes", json=body), 422, code)
    assert "!!!" not in problem["detail"] and "xxxx" not in problem["detail"]  # no echo
    assert jobs_count(db_engine) == 0


def test_only_new_paid_jobs_count_against_the_rate_limit(db_engine: Engine, tmp_path: Path) -> None:
    settings = app_settings(db_engine, tmp_path, landscape_rate_limit_per_hour=2)
    with TestClient(create_app(settings)) as api:
        for topic in ("alpha", "beta"):
            assert api.post("/api/landscapes", json={"topic": topic}).status_code == 202
        for _ in range(3):  # joins are free
            assert api.post("/api/landscapes", json={"topic": "alpha"}).status_code == 202
        limited = api.post("/api/landscapes", json={"topic": "gamma"})

    problem = assert_problem(limited, 429, "RATE_LIMITED")
    assert int(limited.headers["Retry-After"]) > 0 and problem["instance"] == "/api/landscapes"
    # The per-address limit refused: its fixed sentence names the caller's address.
    assert problem["detail"] == api_message(ApiErrorCode.RATE_LIMITED)[1]
    assert "this address" in problem["detail"] and "gamma" not in problem["detail"]
    assert jobs_count(db_engine) == 2


def test_the_eleventh_new_landscape_in_an_hour_is_refused(api: TestClient) -> None:
    """The plan's test, with the default limit of 10."""
    statuses = [
        api.post("/api/landscapes", json={"topic": f"topic {n}"}).status_code for n in range(11)
    ]
    assert statuses == [202] * 10 + [429]


# ---------------------------------------------------------------------- /api/jobs/{id}
def test_a_queued_job_reports_its_state_and_asks_to_be_polled(api: TestClient) -> None:
    job_id = api.post("/api/landscapes", json={"topic": "RAG"}).json()["job_id"]
    response = api.get(f"/api/jobs/{job_id}")

    assert response.status_code == 200 and response.headers["Retry-After"] == "2"
    body = response.json()
    assert (body["status"], body["stage"], body["slug"], body["topic"]) == (
        "queued",
        "search",
        "rag",
        "RAG",
    )
    assert body["error"] is None and body["landscape_id"] is None


def test_an_unknown_or_malformed_job_id_is_typed(api: TestClient) -> None:
    assert_problem(api.get(f"/api/jobs/{uuid.uuid4()}"), 404, "JOB_NOT_FOUND")
    assert_problem(api.get("/api/jobs/not-a-uuid"), 422, "INVALID_REQUEST")
    assert_problem(api.delete(f"/api/jobs/{uuid.uuid4()}"), 404, "JOB_NOT_FOUND")


@pytest.mark.parametrize("stage", [JobStage.DEEP_EXTRACT, JobStage.COURSE])
def test_a_job_outside_the_landscape_pipeline_is_not_served(
    api: TestClient, db_engine: Engine, stage: JobStage
) -> None:
    """A course job (migration 0008) has a stage the API's contract does not list: it answers
    404 like an unknown job, never a 500 (serving course jobs is step A4.6's decision)."""
    with Session(db_engine) as session:
        topic, _ = TopicRepository(session).get_or_create("rag", "RAG")
        jobs = JobRepository(session)
        job = jobs.create(topic.id)
        jobs.start(job)
        jobs.advance_stage(job, stage)
        session.commit()
        job_id = job.id
    assert_problem(api.get(f"/api/jobs/{job_id}"), 404, "JOB_NOT_FOUND")
    assert_problem(api.delete(f"/api/jobs/{job_id}"), 404, "JOB_NOT_FOUND")


async def test_job_status_follows_the_stages(
    api: TestClient, db_engine: Engine, tmp_path: Path
) -> None:
    """The plan's test: GET /api/jobs/{id} reflects stage transitions, the orchestrator
    driven with stub stages."""
    job_id = api.post("/api/landscapes", json={"topic": "RAG"}).json()["job_id"]
    seen: list[tuple[str, str]] = []

    def look(ctx: StageContext) -> None:
        body = api.get(f"/api/jobs/{job_id}").json()
        seen.append((body["status"], body["stage"]))

    trace: list[tuple[str, tuple[str, ...]]] = []
    stages = [Stub(s, db_engine, trace, before=look) for s in KEYS_STAGES]
    run = await worker(db_engine, PipelineOrchestrator(stub_deps(tmp_path), stages)).run_once()

    assert run is not None and run.result is RunResult.COMPLETED
    # Each stub looks before it writes, so it sees the stage the previous stage left.
    assert seen == [
        ("running", "search"),
        ("running", "search"),
        ("running", "rank"),
        ("running", "extract"),
        ("running", "graph"),
    ]
    done = api.get(f"/api/jobs/{job_id}")
    assert "Retry-After" not in done.headers
    assert (done.json()["status"], done.json()["stage"]) == ("complete", "done")


def cancel(api: TestClient, job_id: str, token: str | None) -> Any:
    headers = {"X-Cancel-Token": token} if token is not None else {}
    return api.delete(f"/api/jobs/{job_id}", headers=headers)


def test_cancelling_a_queued_job_is_idempotent(api: TestClient, db_engine: Engine) -> None:
    created = api.post("/api/landscapes", json={"topic": "RAG"}).json()
    job_id, token = created["job_id"], created["cancel_token"]

    assert cancel(api, job_id, token).status_code == 204
    assert cancel(api, job_id, token).status_code == 204
    assert api.get(f"/api/jobs/{job_id}").json()["status"] == "cancelled"
    # The topic is free again: a new request queues a new job.
    again = api.post("/api/landscapes", json={"topic": "RAG"}).json()
    assert again["job_id"] != job_id and not again["joined"]


async def test_cancelling_a_running_job_stops_its_worker(
    api: TestClient, db_engine: Engine, tmp_path: Path
) -> None:
    created = api.post("/api/landscapes", json={"topic": "RAG"}).json()
    job_id = created["job_id"]

    async def cancel_then_wait(ctx: StageContext) -> None:
        assert cancel(api, job_id, created["cancel_token"]).status_code == 204
        await asyncio.Event().wait()

    trace: list[tuple[str, tuple[str, ...]]] = []
    stages = [
        Stub(s, db_engine, trace, before=cancel_then_wait if s is JobStage.RANK else None)
        for s in KEYS_STAGES
    ]
    w = worker(db_engine, PipelineOrchestrator(stub_deps(tmp_path), stages))
    run = await asyncio.wait_for(w.run_once(), 5)

    assert run is not None and run.result is RunResult.CANCELLED
    body = api.get(f"/api/jobs/{job_id}").json()
    assert body["status"] == "cancelled" and body["stage"] == "search"


def _finish(engine: Engine, job_id: str, status: JobStatus, **fields: Any) -> None:
    with Session(engine) as session:
        job = session.get(Job, uuid.UUID(job_id))
        assert job is not None
        job.status = status
        for name, value in fields.items():
            setattr(job, name, value)
        session.commit()


def test_a_finished_job_cannot_be_cancelled(api: TestClient, db_engine: Engine) -> None:
    created = api.post("/api/landscapes", json={"topic": "RAG"}).json()
    _finish(db_engine, created["job_id"], JobStatus.FAILED, error_type="NO_PAPERS_FOUND")

    response = cancel(api, created["job_id"], created["cancel_token"])
    assert_problem(response, 409, "JOB_NOT_ACTIVE")


def test_only_the_creating_request_can_cancel(api: TestClient) -> None:
    created = api.post("/api/landscapes", json={"topic": "RAG"}).json()
    joined = api.post("/api/landscapes", json={"topic": "RAG"}).json()
    assert created["cancel_token"] and joined["joined"] and joined["cancel_token"] is None

    for token in (None, "", "guess", created["cancel_token"] + "x"):
        assert_problem(cancel(api, created["job_id"], token), 403, "CANCEL_FORBIDDEN")
    assert api.get(f"/api/jobs/{created['job_id']}").json()["status"] == "queued"
    assert cancel(api, created["job_id"], created["cancel_token"]).status_code == 204


def test_a_cancel_racing_a_claim_still_cancels(
    api: TestClient, db_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    created = api.post("/api/landscapes", json={"topic": "RAG"}).json()
    real_cancel = JobRepository.cancel
    raced: list[bool] = []

    def claimed_meanwhile(self: JobRepository, job: Job) -> Job:
        if not raced:  # a worker claims the job between the API's read and its write
            raced.append(True)
            with Session(db_engine) as worker_session:
                bind_lease_owner(worker_session, "w")
                assert JobRepository(worker_session).claim_next("w") is not None
                worker_session.commit()
        return real_cancel(self, job)

    monkeypatch.setattr(JobRepository, "cancel", claimed_meanwhile)
    assert cancel(api, created["job_id"], created["cancel_token"]).status_code == 204
    assert raced and api.get(f"/api/jobs/{created['job_id']}").json()["status"] == "cancelled"


@pytest.mark.parametrize(
    ("error_type", "message", "code", "detail"),
    [
        # Written by the orchestrator: the code's sentence plus counted facts is shown.
        (
            "EXTRACTION_MOSTLY_FAILED",
            MESSAGES[PipelineErrorCode.EXTRACTION_MOSTLY_FAILED] + " 3 usable papers, 6 needed.",
            "EXTRACTION_MOSTLY_FAILED",
            MESSAGES[PipelineErrorCode.EXTRACTION_MOSTLY_FAILED] + " 3 usable papers, 6 needed.",
        ),
        # A code whose stored text is not its sentence: the sentence only.
        (
            "UPSTREAM_ARXIV_ERROR",
            "HTTP 500 from https://export.arxiv.org/api?q=secret",
            "UPSTREAM_ARXIV_ERROR",
            MESSAGES[PipelineErrorCode.UPSTREAM_ARXIV_ERROR],
        ),
        # A CLI job's exception class and raw text: never shown.
        (
            "RuntimeError",
            "boom at /home/user/secret.py",
            "INTERNAL_ERROR",
            MESSAGES[PipelineErrorCode.INTERNAL_ERROR],
        ),
        # Reaped by recovery.
        (
            ABANDONED,
            "lease expired 3.0 min ago without renewal",
            "JOB_ABANDONED",
            MESSAGES[PipelineErrorCode.JOB_ABANDONED],
        ),
    ],
)
def test_a_failed_job_reports_a_code_and_never_raw_text(
    api: TestClient,
    db_engine: Engine,
    error_type: str,
    message: str,
    code: str,
    detail: str,
) -> None:
    job_id = api.post("/api/landscapes", json={"topic": "RAG"}).json()["job_id"]
    _finish(db_engine, job_id, JobStatus.FAILED, error_type=error_type, error_message=message)

    error = api.get(f"/api/jobs/{job_id}").json()["error"]
    assert (error["code"], error["detail"]) == (code, detail)
    assert error["title"]


# -------------------------------------------------------------------------- end to end
async def test_build_then_cache_hit_then_force_refresh_makes_a_new_version(
    api: TestClient, db_engine: Engine, tmp_path: Path
) -> None:
    """The plan's tests: a cached topic answers 200 with no job; `force_refresh` queues a new
    job whose landscape becomes version 2, and version 1 stops being current."""
    first = await build(api, db_engine, tmp_path)

    cached = api.post("/api/landscapes", json={"topic": "retrieval augmented generation"})
    assert cached.status_code == 200
    assert cached.json() == {
        "slug": "rag",
        "landscape_id": first["landscape_id"],
        "version": 1,
        "cached": True,
    }
    assert jobs_count(db_engine) == 1

    second = await build(api, db_engine, tmp_path, force_refresh=True)
    assert second["landscape_id"] != first["landscape_id"]
    with Session(db_engine) as session:
        old = session.get(Landscape, first["landscape_id"])
        new = session.get(Landscape, second["landscape_id"])
        assert old is not None and new is not None
        assert (old.is_current, new.is_current, new.version) == (False, True, 2)
    current = api.get("/api/landscapes/rag").json()
    assert (current["landscape_id"], current["version"]) == (second["landscape_id"], 2)
    assert api.get("/api/landscapes/rag?version=1").json()["landscape_id"] == first["landscape_id"]


async def test_the_landscape_and_its_views(
    api: TestClient, db_engine: Engine, tmp_path: Path
) -> None:
    await build(api, db_engine, tmp_path)
    doc = api.get("/api/landscapes/rag").json()
    assert doc["slug"] == "rag" and doc["themes"] and doc["papers"] and doc["graph"]["nodes"]
    stored = (tmp_path / "data" / "out" / "rag.json").read_text()
    assert doc["overview_md"] in stored

    # /graph: papers always kept, concepts capped and filtered, no dangling edge.
    graph = api.get("/api/landscapes/rag/graph?max_nodes=1").json()
    nodes = {n["id"]: n for n in graph["nodes"]}
    assert sum(1 for n in nodes.values() if n["type"] == "concept") <= 1
    assert sum(1 for n in nodes.values() if n["type"] == "paper") == len(doc["papers"])
    assert all(e["source"] in nodes and e["target"] in nodes for e in graph["edges"])
    assert graph["meta"]["filter"]["max_nodes"] == 1
    kinds = api.get("/api/landscapes/rag/graph?kinds=dataset").json()
    assert {n["kind"] for n in kinds["nodes"] if n["type"] == "concept"} <= {"dataset"}
    assert_problem(api.get("/api/landscapes/rag/graph?kinds=bogus"), 422, "INVALID_REQUEST")

    # /papers: paging and filters.
    page = api.get("/api/landscapes/rag/papers?limit=3&offset=2").json()
    assert page["total"] == len(doc["papers"]) and page["items"] == doc["papers"][2:5]
    theme_id = doc["papers"][0]["theme_id"]
    themed = api.get(f"/api/landscapes/rag/papers?theme_id={theme_id}").json()
    assert themed["items"] and all(p["theme_id"] == theme_id for p in themed["items"])
    role = doc["papers"][0]["role"]
    by_role = api.get(f"/api/landscapes/rag/papers?role={role}").json()
    assert by_role["items"] and all(p["role"] == role for p in by_role["items"])
    assert_problem(api.get("/api/landscapes/rag/papers?role=bogus"), 422, "INVALID_REQUEST")
    assert_problem(api.get("/api/landscapes/rag/papers?limit=0"), 422, "INVALID_REQUEST")

    # /topics
    topics = api.get("/api/topics").json()
    assert [(t["slug"], t["topic"], t["version"]) for t in topics] == [("rag", "RAG", 1)]
    assert topics[0]["paper_count"] == len(doc["papers"])


async def test_a_paper_with_its_insight_and_evidence(
    api: TestClient, db_engine: Engine, tmp_path: Path
) -> None:
    await build(api, db_engine, tmp_path)
    paper_id = api.get("/api/landscapes/rag").json()["papers"][0]["paper_id"]
    body = api.get(f"/api/papers/{paper_id}").json()

    assert body["paper"]["id"] == paper_id and body["paper"]["authors"]
    insight = body["insight"]
    assert insight is not None and insight["status"] == "ok"
    assert [i["id"] for i in body["insights"]] == [insight["id"]]
    assert body["evidence"]
    abstract, title = body["paper"]["abstract"], body["paper"]["title"]
    for span in body["evidence"]:
        text = abstract if span["source"] == "abstract" else title
        assert text[span["char_start"] : span["char_end"]] == span["quote"]

    same = api.get(f"/api/papers/{paper_id}?insight_id={insight['id']}").json()
    assert same == body
    assert_problem(api.get(f"/api/papers/{paper_id}?insight_id=999999"), 404, "INSIGHT_NOT_FOUND")


def test_unknown_landscapes_and_papers_are_typed_404s(api: TestClient) -> None:
    assert_problem(api.get("/api/landscapes/nothing-here"), 404, "LANDSCAPE_NOT_FOUND")
    assert_problem(api.get("/api/landscapes/nothing/graph"), 404, "LANDSCAPE_NOT_FOUND")
    assert_problem(api.get("/api/landscapes/nothing/papers"), 404, "LANDSCAPE_NOT_FOUND")
    assert_problem(api.get("/api/papers/2401.99999"), 404, "PAPER_NOT_FOUND")
    assert_problem(api.get("/api/papers/hep-th/9901001"), 404, "PAPER_NOT_FOUND")
    assert_problem(api.get("/api/papers/..%2Fsecret"), 404, "PAPER_NOT_FOUND")
    assert_problem(api.get("/api/papers/2401.00001;drop"), 404, "PAPER_NOT_FOUND")
    assert_problem(api.get("/api/no-such-route"), 404, "NOT_FOUND")
    assert_problem(api.put("/api/topics"), 405, "METHOD_NOT_ALLOWED")
    assert api.get("/api/topics").json() == []


async def test_a_topic_with_a_queued_job_but_no_landscape_is_404(
    api: TestClient, db_engine: Engine, tmp_path: Path
) -> None:
    api.post("/api/landscapes", json={"topic": "RAG"})
    assert_problem(api.get("/api/landscapes/rag"), 404, "LANDSCAPE_NOT_FOUND")
    assert_problem(api.get("/api/landscapes/rag?version=0"), 422, "INVALID_REQUEST")


async def test_a_version_whose_build_record_is_gone_is_410(
    api: TestClient, db_engine: Engine, tmp_path: Path
) -> None:
    job = await build(api, db_engine, tmp_path)
    with Session(db_engine) as session:  # the job row goes; landscapes.job_id becomes NULL
        row = session.get(Job, uuid.UUID(job["job_id"]))
        assert row is not None
        session.delete(row)
        session.commit()
    assert_problem(api.get("/api/landscapes/rag"), 410, "LANDSCAPE_UNAVAILABLE")


# ------------------------------------------------------------------- failure handling
def test_an_unexpected_error_is_a_typed_500_without_its_text(
    db_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(self: TopicRepository, *args: Any, **kwargs: Any) -> None:
        raise RuntimeError("secret internals at /srv/app")

    monkeypatch.setattr(TopicRepository, "get_or_create", broken)
    app = create_app(app_settings(db_engine, tmp_path))
    with TestClient(app, raise_server_exceptions=False) as api:
        response = api.post("/api/landscapes", json={"topic": "RAG"})

    problem = assert_problem(response, 500, "INTERNAL_ERROR")
    assert "secret" not in response.text and "RuntimeError" not in response.text
    assert problem["detail"] == "The request failed because of an internal error."


def test_a_locked_database_is_a_503_to_retry(
    db_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def locked(self: JobRepository, *args: Any, **kwargs: Any) -> None:
        raise OperationalError("SELECT", None, sqlite3.OperationalError("database is locked"))

    monkeypatch.setattr(JobRepository, "get", locked)
    with TestClient(create_app(app_settings(db_engine, tmp_path))) as api:
        response = api.get(f"/api/jobs/{uuid.uuid4()}")

    assert_problem(response, 503, "SERVICE_UNAVAILABLE")
    assert response.headers["Retry-After"] == "2"


def test_the_openapi_schema_describes_every_endpoint_without_warnings(
    db_engine: Engine, tmp_path: Path
) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        schema = create_app(app_settings(db_engine, tmp_path)).openapi()
    paths = schema["paths"]
    assert {
        "/api/health",
        "/api/landscapes",
        "/api/landscapes/{slug}",
        "/api/landscapes/{slug}/graph",
        "/api/landscapes/{slug}/papers",
        "/api/jobs/{job_id}",
        "/api/papers/{arxiv_id}",
        "/api/topics",
    } <= set(paths)
    assert {"get", "delete"} <= set(paths["/api/jobs/{job_id}"])
    post = paths["/api/landscapes"]["post"]["responses"]
    assert {"200", "202", "422", "429"} <= set(post)
    assert "ProblemDetail" in schema["components"]["schemas"]
    assert "JobStatusDTO" in schema["components"]["schemas"]


def test_cors_allows_only_the_configured_origins(db_engine: Engine, tmp_path: Path) -> None:
    settings = app_settings(db_engine, tmp_path, allowed_origins="https://app.example")
    with TestClient(create_app(settings)) as api:
        ok = api.options(
            "/api/topics",
            headers={"Origin": "https://app.example", "Access-Control-Request-Method": "GET"},
        )
        other = api.get("/api/topics", headers={"Origin": "https://evil.example"})
    assert ok.headers["access-control-allow-origin"] == "https://app.example"
    assert "access-control-allow-origin" not in other.headers


# -------------------------------------------------------------------- the worker switch
def test_the_worker_runs_in_the_api_only_when_switched_on(
    db_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []

    async def fake_run_worker(settings: Settings, stop: asyncio.Event) -> None:
        events.append("started")
        await stop.wait()
        events.append("stopped")

    monkeypatch.setattr(runner, "run_worker", fake_run_worker)
    with TestClient(create_app(app_settings(db_engine, tmp_path))) as api:
        assert api.app.state.worker is None  # type: ignore[attr-defined]
    assert events == []

    on = app_settings(db_engine, tmp_path, api_run_worker=True)
    with TestClient(create_app(on)) as api:
        background = api.app.state.worker  # type: ignore[attr-defined]
        assert background is not None and background.is_alive()
        assert api.get("/api/health").status_code == 200
    assert events == ["started", "stopped"] and not background.is_alive()


def test_a_dead_worker_refuses_new_jobs_but_the_api_keeps_serving(
    db_engine: Engine, tmp_path: Path
) -> None:
    misconfigured = app_settings(db_engine, tmp_path, api_run_worker=True, usd_to_inr=None)
    with TestClient(create_app(misconfigured)) as api:
        background = api.app.state.worker  # type: ignore[attr-defined]
        background._thread.join(5)
        assert not background.is_alive() and background.error is not None
        refused = api.post("/api/landscapes", json={"topic": "RAG"})
        assert api.get("/api/topics").status_code == 200
    assert_problem(refused, 503, "WORKER_UNAVAILABLE")
    assert jobs_count(db_engine) == 0


def test_a_topic_row_created_by_the_api_is_the_one_the_search_uses(
    api: TestClient, db_engine: Engine
) -> None:
    api.post("/api/landscapes", json={"topic": "Retrieval Augmented Generation"})
    with Session(db_engine) as session:
        topic = TopicRepository(session).get_by_slug("rag")
        assert topic is not None and topic.raw_query == "Retrieval Augmented Generation"
        assert JobRepository(session).find_active_for_topic(topic.id) is not None


# ---------------------------------------------------------------- review follow-ups
def test_a_global_limit_caps_new_jobs_from_all_addresses(db_engine: Engine, tmp_path: Path) -> None:
    settings = app_settings(db_engine, tmp_path, landscape_global_limit_per_hour=2)
    with TestClient(create_app(settings)) as api:
        responses = [api.post("/api/landscapes", json={"topic": t}) for t in ("a1", "b2", "c3")]
    assert [r.status_code for r in responses] == [202, 202, 429]
    # The overall limit refused while the address had room: the sentence must not blame the
    # caller's address, and keeps the code, the status and Retry-After.
    limited = responses[-1]
    problem = assert_problem(limited, 429, "RATE_LIMITED")
    assert problem["detail"] == RATE_LIMITED_OVERALL_DETAIL
    assert "address" not in problem["detail"] and "c3" not in problem["detail"]
    assert int(limited.headers["Retry-After"]) > 0
    assert jobs_count(db_engine) == 2


def test_the_limits_count_each_address_and_all_addresses() -> None:
    now = [0.0]
    limits = Limits(
        per_address=RateLimiter(2, clock=lambda: now[0]),
        overall=RateLimiter(3, clock=lambda: now[0]),
    )
    first, second, third = (limits.try_acquire("x") for _ in range(3))
    assert first is None and second is None
    assert third is not None and third.scope is LimitScope.PER_ADDRESS  # x's own limit (2)
    assert 0 < third.wait <= 3600
    assert limits.try_acquire("y") is None
    refusal = limits.try_acquire("z")  # the overall limit (3) is reached
    assert refusal is not None and refusal.scope is LimitScope.OVERALL
    assert 0 < refusal.wait <= 3600
    assert "z" not in limits.per_address._hits  # refunded: z was never counted
    refusal = limits.try_acquire("x")  # both are full: the address's own limit is named
    assert refusal is not None and refusal.scope is LimitScope.PER_ADDRESS
    limits.refund("y")
    assert limits.try_acquire("z") is None
    now[0] = 3600.0  # the window slides
    assert limits.try_acquire("x") is None and len(limits.overall._hits[OVERALL]) == 1


def test_the_kill_switch_refuses_new_jobs_only(db_engine: Engine, tmp_path: Path) -> None:
    with TestClient(create_app(app_settings(db_engine, tmp_path))) as api:
        first = api.post("/api/landscapes", json={"topic": "RAG"}).json()
    paused = app_settings(db_engine, tmp_path, api_accept_new_jobs=False)
    with TestClient(create_app(paused)) as api:
        joined = api.post("/api/landscapes", json={"topic": "RAG"})
        refused = api.post("/api/landscapes", json={"topic": "something new"})
    assert joined.status_code == 202 and joined.json()["job_id"] == first["job_id"]
    assert_problem(refused, 503, "NEW_JOBS_DISABLED")
    assert jobs_count(db_engine) == 1


def test_a_request_joins_a_running_job_too(api: TestClient, db_engine: Engine) -> None:
    first = api.post("/api/landscapes", json={"topic": "RAG"}).json()
    with Session(db_engine) as worker_session:
        bind_lease_owner(worker_session, "w")
        assert JobRepository(worker_session).claim_next("w") is not None
        worker_session.commit()
    again = api.post("/api/landscapes", json={"topic": "RAG", "force_refresh": True}).json()
    assert again["job_id"] == first["job_id"] and again["joined"]
    assert api.get(f"/api/jobs/{first['job_id']}").json()["status"] == "running"


def test_losing_the_create_race_joins_and_refunds_the_limit(
    api: TestClient, db_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = api.post("/api/landscapes", json={"topic": "RAG"}).json()
    limits = api.app.state.limits  # type: ignore[attr-defined]
    before = (len(limits.per_address._hits["testclient"]), len(limits.overall._hits[OVERALL]))
    real_find = JobRepository.find_active_for_topic
    hidden: list[bool] = []

    def not_seen_once(self: JobRepository, topic_id: int) -> Any:
        if not hidden:  # the route's check misses the job another request just queued
            hidden.append(True)
            return None
        return real_find(self, topic_id)

    monkeypatch.setattr(JobRepository, "find_active_for_topic", not_seen_once)

    again = api.post("/api/landscapes", json={"topic": "RAG"})

    assert again.status_code == 202 and again.json()["job_id"] == first["job_id"]
    assert again.json()["joined"] and again.json()["cancel_token"] is None
    after = (len(limits.per_address._hits["testclient"]), len(limits.overall._hits[OVERALL]))
    assert after == before and jobs_count(db_engine) == 1


def test_two_requests_creating_one_new_topic_do_not_fail(
    api: TestClient, db_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    with Session(db_engine) as other:  # the other request committed the topic first
        TopicRepository(other).get_or_create("rag", "RAG")
        other.commit()
    real_get = TopicRepository.get_by_slug
    calls: list[str] = []

    def not_yet(self: TopicRepository, slug: str) -> Any:
        calls.append(slug)
        return None if len(calls) == 1 else real_get(self, slug)

    monkeypatch.setattr(TopicRepository, "get_by_slug", not_yet)
    response = api.post("/api/landscapes", json={"topic": "RAG"})
    assert response.status_code == 202 and response.json()["slug"] == "rag"


@pytest.mark.parametrize(
    "path",
    [
        "/api/landscapes/rag?version=99999999999999999999999",
        "/api/landscapes/rag/papers?offset=99999999999999999999",
        "/api/landscapes/rag/papers?theme_id=99999999999999999999",
        "/api/landscapes/rag/graph?max_nodes=99999999999999999999",
        "/api/papers/2401.00001?insight_id=99999999999999999999",
    ],
)
def test_huge_numbers_are_rejected_not_crashed_on(api: TestClient, path: str) -> None:
    assert_problem(api.get(path), 422, "INVALID_REQUEST")


def test_an_oversized_topic_body_is_rejected(api: TestClient) -> None:
    response = api.post("/api/landscapes", json={"topic": "x" * 5000})
    assert_problem(response, 422, "INVALID_REQUEST")


def test_times_are_utc(api: TestClient) -> None:
    job_id = api.post("/api/landscapes", json={"topic": "RAG"}).json()["job_id"]
    created = api.get(f"/api/jobs/{job_id}").json()["created_at"]
    assert created.endswith(("Z", "+00:00"))


async def test_a_landscape_that_cannot_be_reloaded_is_rebuilt_not_served_as_cached(
    api: TestClient, db_engine: Engine, tmp_path: Path
) -> None:
    job = await build(api, db_engine, tmp_path)
    with Session(db_engine) as session:
        row = session.get(Job, uuid.UUID(job["job_id"]))
        assert row is not None
        session.delete(row)
        session.commit()
    again = api.post("/api/landscapes", json={"topic": "RAG"})
    assert again.status_code == 202 and not again.json()["joined"]


async def test_a_stale_insight_is_never_shown_with_offsets(
    api: TestClient, db_engine: Engine, tmp_path: Path
) -> None:
    await build(api, db_engine, tmp_path)
    paper_id = api.get("/api/landscapes/rag").json()["papers"][0]["paper_id"]
    old = api.get(f"/api/papers/{paper_id}").json()["insight"]
    assert old["stale"] is False
    with Session(db_engine) as session:  # an arXiv revision re-ingested: new abstract
        paper = session.get(Paper, paper_id)
        assert paper is not None
        paper.abstract = "A revised abstract. " + paper.abstract
        session.commit()

    body = api.get(f"/api/papers/{paper_id}").json()
    assert body["insight"] is None and body["evidence"] == []
    assert [(i["id"], i["stale"]) for i in body["insights"]] == [(old["id"], True)]
    asked = api.get(f"/api/papers/{paper_id}?insight_id={old['id']}").json()
    assert asked["insight"]["stale"] is True and asked["evidence"] == []


async def test_the_default_insight_is_the_newest_current_ok_one(
    api: TestClient, db_engine: Engine, tmp_path: Path
) -> None:
    await build(api, db_engine, tmp_path)
    paper_id = api.get("/api/landscapes/rag").json()["papers"][0]["paper_id"]
    ok = api.get(f"/api/papers/{paper_id}").json()["insight"]
    with Session(db_engine) as session:
        stored = session.get(Insight, ok["id"])
        assert stored is not None
        session.add(
            Insight(
                paper_id=paper_id,
                prompt_version=stored.prompt_version,
                model="another-model",
                source_hash=stored.source_hash,
                status=InsightStatus.UNUSABLE,
                created_at=stored.created_at + timedelta(days=1),
            )
        )
        session.commit()

    body = api.get(f"/api/papers/{paper_id}").json()
    assert body["insight"]["id"] == ok["id"]
    assert [i["status"] for i in body["insights"]] == ["unusable", "ok"]


async def test_by_default_no_new_paid_job_is_created_but_everything_else_works(
    db_engine: Engine, tmp_path: Path
) -> None:
    """The default global limit is 0: new paid jobs are refused, while a cached landscape,
    a job already in flight and every read endpoint keep working."""
    assert Settings(_env_file=None).landscape_global_limit_per_hour == 0
    assert Settings(_env_file=None).api_run_worker is False
    with TestClient(create_app(app_settings(db_engine, tmp_path))) as builder:
        await build(builder, db_engine, tmp_path)  # one landscape, fake stages, no spend
        other = builder.post("/api/landscapes", json={"topic": "other topic"}).json()

    defaults = app_settings(db_engine, tmp_path, landscape_global_limit_per_hour=0)
    with TestClient(create_app(defaults)) as api:
        refused = api.post("/api/landscapes", json={"topic": "a brand new topic"})
        forced = api.post("/api/landscapes", json={"topic": "RAG", "force_refresh": True})
        cached = api.post("/api/landscapes", json={"topic": "RAG"})
        joined = api.post("/api/landscapes", json={"topic": "other topic"})
        doc = api.get("/api/landscapes/rag")
        paper_id = doc.json()["papers"][0]["paper_id"]
        reads = [
            api.get("/api/landscapes/rag/graph"),
            api.get("/api/landscapes/rag/papers"),
            api.get(f"/api/papers/{paper_id}"),
            api.get("/api/topics"),
            api.get(f"/api/jobs/{other['job_id']}"),
            api.get("/api/health"),
        ]

    assert_problem(refused, 503, "NEW_JOBS_DISABLED")
    assert_problem(forced, 503, "NEW_JOBS_DISABLED")
    assert cached.status_code == 200 and cached.json()["cached"] is True
    assert joined.status_code == 202 and joined.json()["job_id"] == other["job_id"]
    assert doc.status_code == 200 and all(r.status_code == 200 for r in reads)
    assert jobs_count(db_engine) == 2  # the build and the other topic: nothing new
