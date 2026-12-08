"""Learning step A4.6: the read-only course endpoints and the job handovers.

The courses are built by the real course stage (`app.pipeline.course_build.build_course`) on the
A4.4 synthetic world (`tests/test_course_build.py`: topic `rag`, papers P1 to P4, the survey P3
on the reference allow-list) in a migrated temporary database; the model path uses the refusing
stand-in or a scripted provider (`fixture/<model>`). The app is `create_app(settings)` over the
same database with the worker off. No network, no model request, never `data/app.db`.
"""

from __future__ import annotations

import ast
import json
import re
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, update
from sqlalchemy.orm import Session

from app.api.errors import ApiErrorCode, api_message
from app.api.routers import concepts as concepts_router
from app.api.routers import courses as courses_router
from app.config import Settings
from app.core.topic import slugify
from app.learn import curriculum
from app.learn.blocks import ShownResearch
from app.llm.providers.offline import OfflineProvider
from app.main import create_app
from app.pipeline import course_build
from app.pipeline.course_build import LoadedCourse, load_course_v2
from app.pipeline.curriculum_sync import sync_curriculum
from app.storage.models import Course, Job, JobStage, JobStatus, Topic
from app.storage.repositories import ActiveJobExists, JobRepository
from tests import learn_a4_world as world
from tests.learn_a4_model import Scripted
from tests.test_course_build import NOW, seed, settings_for, write_files
from tests.test_course_build import run as build_dev
from tests.test_course_build_model import REFERENCE, by_purpose, check_answer
from tests.test_course_build_model import run as build_with_model
from tests.test_deep_extract import _answer as deep_answer
from tests.test_deep_extract import run_stage as deep_extract_stage

PROBLEM = "application/problem+json"
APP = Path(__file__).resolve().parents[1] / "app"


# --------------------------------------------------------------------------------- world
@pytest.fixture
def data(tmp_path: Path) -> Path:
    folder = tmp_path / "data"
    write_files(folder)
    return folder


@pytest.fixture
def stored(db_session: Session, data: Path) -> Session:
    seed(db_session)
    return db_session


def app_settings(engine: Engine, data: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "database_url": engine.url.render_as_string(hide_password=False),
        "data_dir": data,
        "usd_to_inr": 80.0,
        **overrides,
    }
    return Settings(**values)


@pytest.fixture
def api(db_engine: Engine, data: Path) -> Iterator[TestClient]:
    with TestClient(create_app(app_settings(db_engine, data))) as client:
        yield client


@pytest.fixture
def built(stored: Session, db_engine: Engine, data: Path) -> course_build.CourseBuildReport:
    """The development-session course of `rag` (no job, no request)."""
    return build_dev(stored, db_engine, data)


@pytest.fixture
def synced(stored: Session, db_engine: Engine, data: Path) -> Session:
    """The world with its concept library written to `curriculum_concepts`."""
    sync_curriculum(stored, settings=settings_for(db_engine, data))
    stored.commit()
    return stored


def loaded(session: Session) -> LoadedCourse:
    session.expire_all()
    course = load_course_v2(session, "rag")
    assert course is not None
    return course


def assert_problem(response: Any, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status, response.text
    assert response.headers["content-type"].startswith(PROBLEM)
    body: dict[str, Any] = response.json()
    assert body["code"] == code and body["status"] == status
    assert set(body) == {"type", "title", "status", "detail", "instance", "code"}
    return body


def jobs_count(session: Session) -> int:
    session.expire_all()
    return session.scalar(select(func.count()).select_from(Job)) or 0


# ------------------------------------------------------------------ GET /api/courses/{slug}
def test_the_outline_is_the_reloaded_course(
    built: course_build.CourseBuildReport, stored: Session, api: TestClient
) -> None:
    response = api.get("/api/courses/rag")

    assert response.status_code == 200, response.text
    body = response.json()
    course = loaded(stored)
    assert body["slug"] == "rag" and body["version"] == course.version == built.version
    assert body["course"] == course.document.model_dump(mode="json")
    assert body["course"]["version_hash"] == built.document.version_hash
    assert [p["part"] for p in body["course"]["outline"]][:1] == ["p01"]
    summary = body["course"]["lessons"]["rag/intro"]
    assert {"key", "title", "prerequisites", "writer", "support_state", "review"} <= set(summary)
    assert body["course"]["coverage"]["writers"] == ["development session"]
    # Layers come from the reloaded lessons' blocks, in the fixed order.
    assert set(body["lesson_layers"]) == set(course.lessons)
    for key, doc in course.lessons.items():
        used = {b.layer for b in doc.blocks}
        order = ["core", "deeper", "under_the_hood"]
        assert body["lesson_layers"][key] == [layer for layer in order if layer in used]
    assert body["lesson_layers"]["rag/intro"] == ["core", "deeper"]


def test_every_lesson_is_its_reloaded_document(
    built: course_build.CourseBuildReport, stored: Session, api: TestClient
) -> None:
    course = loaded(stored)
    assert list(course.lessons) == list(built.lessons)
    for key, doc in course.lessons.items():
        response = api.get(f"/api/courses/rag/lessons/{key}")  # the key's `/` is a segment
        assert response.status_code == 200, (key, response.text)
        assert response.json() == doc.model_dump(mode="json")


def test_a_review_is_filled_in_from_its_row(
    built: course_build.CourseBuildReport, stored: Session, api: TestClient
) -> None:
    """Reviews are served as the contract states: volatile, from `lesson_reviews` (5.9)."""
    from app.storage.models import Lesson, ReviewVerdict
    from app.storage.repositories import LessonRepository

    row = stored.scalar(select(Lesson).where(Lesson.key == "rag/intro"))
    assert row is not None
    review = LessonRepository(stored).add_review(
        row, reviewer="owner", reviewed_at=NOW, verdict=ReviewVerdict.APPROVED
    )
    stored.commit()

    lesson = api.get("/api/courses/rag/lessons/rag/intro").json()
    outline = api.get("/api/courses/rag").json()

    assert lesson["review"] == review.id and lesson["footer"]["review_state"] == "reviewed"
    assert outline["course"]["lessons"]["rag/intro"]["review"] == review.id
    assert outline["course"]["version_hash"] == built.document.version_hash


def test_the_verification_log_is_never_served(
    built: course_build.CourseBuildReport, synced: Session, api: TestClient
) -> None:
    shown = json.dumps(built.document.model_dump(mode="json")) + "".join(
        json.dumps(d.model_dump(mode="json")) for d in built.lessons.values()
    )
    dropped = [
        e.original
        for e in built.verification_log
        if e.outcome == "dropped" and e.original and e.original not in shown
    ]
    assert dropped, "the world must drop at least one sentence for this test to mean anything"

    bodies = [api.get("/api/courses/rag").text]
    bodies += [api.get(f"/api/courses/rag/lessons/{k}").text for k in built.lessons]
    bodies += [api.get(f"/api/concepts/{s}").text for s in ("vectors", "bm25", "chunking")]
    bodies += [
        api.get(f"/api/papers/{paper}/passages/{pid}").text
        for pid, (paper, _, _) in world.PASSAGE_TEXTS.items()
    ]
    for text in bodies:
        for original in dropped:
            assert original not in text
        for field in ("verification_log", "reference_candidates", "candidates", "moved_to"):
            assert f'"{field}"' not in text


def test_a_topic_without_an_a4_course_is_a_typed_404(stored: Session, api: TestClient) -> None:
    assert_problem(api.get("/api/courses/rag"), 404, "CURRICULUM_COURSE_NOT_FOUND")
    assert_problem(api.get("/api/courses/nothing-here"), 404, "CURRICULUM_COURSE_NOT_FOUND")
    assert_problem(
        api.get("/api/courses/rag/lessons/rag/intro"), 404, "CURRICULUM_COURSE_NOT_FOUND"
    )


def test_a_retired_course_is_not_served(
    built: course_build.CourseBuildReport, stored: Session, api: TestClient
) -> None:
    stored.execute(update(Course).values(is_current=False))
    stored.commit()
    assert_problem(api.get("/api/courses/rag"), 404, "CURRICULUM_COURSE_NOT_FOUND")
    assert_problem(api.get(f"/api/papers/{world.P1}/passages/101"), 404, "PASSAGE_NOT_FOUND")


def test_a_course_whose_rows_no_longer_reload_is_410(
    built: course_build.CourseBuildReport, stored: Session, api: TestClient
) -> None:
    row = stored.scalar(select(Course))
    assert row is not None
    document = dict(row.document)
    document["version_hash"] = "0" * 64
    stored.execute(update(Course).values(document=document))
    stored.commit()

    body = assert_problem(api.get("/api/courses/rag"), 410, "CURRICULUM_COURSE_UNAVAILABLE")
    assert body["detail"] == api_message(ApiErrorCode.CURRICULUM_COURSE_UNAVAILABLE)[1]
    assert_problem(
        api.get("/api/courses/rag/lessons/rag/intro"), 410, "CURRICULUM_COURSE_UNAVAILABLE"
    )
    # A course that is not served shows nothing: its quotes are not served either.
    assert_problem(api.get(f"/api/papers/{world.P1}/passages/101"), 404, "PASSAGE_NOT_FOUND")


@pytest.mark.parametrize(
    ("path", "status", "code"),
    [
        ("/api/courses/RAG", 422, "INVALID_REQUEST"),
        ("/api/courses/-rag", 422, "INVALID_REQUEST"),
        ("/api/courses/rag--x", 422, "INVALID_REQUEST"),
        ("/api/courses/rag_x", 422, "INVALID_REQUEST"),
        ("/api/courses/r%C3%A4g", 422, "INVALID_REQUEST"),
        (f"/api/courses/{'a' * 1001}", 422, "INVALID_REQUEST"),
        ("/api/courses/rag/lessons/rag/Intro", 422, "INVALID_REQUEST"),
        ("/api/courses/rag/lessons/rag/.intro", 422, "INVALID_REQUEST"),
        ("/api/courses/rag/lessons/rag/in%20tro", 422, "INVALID_REQUEST"),
        (f"/api/courses/rag/lessons/rag/{'a' * 82}", 422, "INVALID_REQUEST"),
        ("/api/courses/rag/lessons/LIBRARY/vectors", 422, "INVALID_REQUEST"),
        ("/api/courses/rag/lessons/other/intro", 404, "LESSON_NOT_FOUND"),
        ("/api/courses/rag/lessons/library/vec.tors", 404, "LESSON_NOT_FOUND"),
        ("/api/courses/rag/lessons/library/chunking", 404, "LESSON_NOT_FOUND"),
        ("/api/courses/rag/lessons/rag/nope", 404, "LESSON_NOT_FOUND"),
        ("/api/courses/rag/lessons/rag", 404, "NOT_FOUND"),
        ("/api/courses/rag/lessons/rag/intro/extra", 404, "NOT_FOUND"),
        ("/api/concepts/Vectors", 422, "INVALID_REQUEST"),
        ("/api/concepts/vec.tors", 422, "INVALID_REQUEST"),
        (f"/api/concepts/{'a' * 82}", 422, "INVALID_REQUEST"),
        ("/api/concepts/nothing-here", 404, "CONCEPT_NOT_FOUND"),
        ("/api/papers/not-an-id/passages/101", 422, "INVALID_REQUEST"),
        ("/api/papers/2401.00001v2/passages/101", 422, "INVALID_REQUEST"),
        ("/api/papers/2401.00001/passages/0", 422, "INVALID_REQUEST"),
        ("/api/papers/2401.00001/passages/-1", 422, "INVALID_REQUEST"),
        ("/api/papers/2401.00001/passages/abc", 422, "INVALID_REQUEST"),
        ("/api/papers/2401.00001/passages/99999999999999999999", 422, "INVALID_REQUEST"),
        ("/api/papers/2401.00001/passages/102", 404, "PASSAGE_NOT_FOUND"),  # stored, unshown
        ("/api/papers/2401.00002/passages/201", 404, "PASSAGE_NOT_FOUND"),  # stored, unshown
        ("/api/papers/2401.00002/passages/101", 404, "PASSAGE_NOT_FOUND"),  # another paper's
        ("/api/papers/2401.00001/passages/999", 404, "PASSAGE_NOT_FOUND"),
        ("/api/papers/2401.09999/passages/101", 404, "PASSAGE_NOT_FOUND"),
        ("/api/papers/hep-th/9901001/passages/101", 404, "PASSAGE_NOT_FOUND"),
    ],
)
def test_bad_or_unknown_addresses_are_typed_and_echo_nothing(
    built: course_build.CourseBuildReport,
    synced: Session,
    api: TestClient,
    path: str,
    status: int,
    code: str,
) -> None:
    body = assert_problem(api.get(path), status, code)
    if status == 404:
        assert body["detail"] == api_message(ApiErrorCode(code))[1]
    for token in ("Intro", "LIBRARY", "Vectors", "vec.tors", "not-an-id", "aaaa", "nothing-here"):
        assert token not in body["detail"]


def test_the_paper_route_still_serves_papers(
    built: course_build.CourseBuildReport, api: TestClient
) -> None:
    """The passage route is declared before the paper's `{arxiv_id:path}` route."""
    response = api.get(f"/api/papers/{world.P1}")
    assert response.status_code == 200 and response.json()["paper"]["id"] == world.P1


# --------------------------------------------------------------------- GET /api/concepts
def test_a_concept_names_its_prerequisites_lesson_and_courses(
    built: course_build.CourseBuildReport, synced: Session, api: TestClient
) -> None:
    course = loaded(synced)

    vectors = api.get("/api/concepts/vectors")
    fusion = api.get("/api/concepts/rank-fusion")
    cosine = api.get("/api/concepts/cosine-similarity")

    assert vectors.status_code == 200, vectors.text
    body = vectors.json()
    teaching = [
        k for k, d in course.lessons.items() if k == "library/vectors" or "vectors" in d.concept_ids
    ]
    assert body == {
        "slug": "vectors",
        "label": "Vectors and similarity",
        "aliases": [],
        "kind": "foundation",
        "level": 1,
        "prerequisites": [],
        "lesson": "library/vectors",
        "courses": [{"topic": "rag", "lessons": teaching}],
    }
    assert fusion.json()["prerequisites"] == ["bm25", "cosine-similarity"]
    assert fusion.json()["level"] == 2
    # A library concept with no lesson in any current course.
    assert cosine.json()["aliases"] == ["cosine"] and cosine.json()["prerequisites"] == ["vectors"]
    assert cosine.json()["lesson"] is None and cosine.json()["courses"] == []


def test_a_concept_without_a_course_still_answers(synced: Session, api: TestClient) -> None:
    body = api.get("/api/concepts/bm25").json()
    assert body["lesson"] is None and body["courses"] == [] and body["prerequisites"] == ["vectors"]


# ----------------------------------------------------- GET /api/papers/{id}/passages/{pid}
def _outside(text: str, start: int, end: int) -> list[str]:
    """The non-blank pieces of `text` outside [start, end)."""
    return [piece.strip() for piece in (text[:start], text[end:]) if piece.strip()]


def test_a_quoted_passage_serves_only_its_section_path_and_the_quote(
    built: course_build.CourseBuildReport, stored: Session, api: TestClient
) -> None:
    course = loaded(stored)
    block = next(
        b
        for b in course.lessons["rag/intro"].blocks
        if isinstance(b, ShownResearch) and b.passage_id == 101
    )
    text = world.PASSAGE_TEXTS[101][2]

    response = api.get(f"/api/papers/{world.P1}/passages/101")

    assert response.status_code == 200, response.text
    body = response.json()
    ref = {"topic": "rag", "key": "rag/intro", "version": 1, "block_id": block.id}
    assert body == {
        "paper_id": world.P1,
        "passage_id": 101,
        "section_path": "1 Introduction",
        "quotes": [
            {
                "kind": "research",
                "quote": block.quote,
                "char_start": block.char_start,
                "char_end": block.char_end,
                "shown_in": [ref],
            }
        ],
        "cited_by": [ref],
    }
    assert text[block.char_start : block.char_end] == block.quote
    for piece in _outside(text, block.char_start, block.char_end):  # never the rest
        assert piece not in response.text
    assert text not in response.text


def test_a_library_lessons_quote_is_served_with_its_course(
    built: course_build.CourseBuildReport, api: TestClient
) -> None:
    body = api.get(f"/api/papers/{world.P4}/passages/401").json()
    assert [q["kind"] for q in body["quotes"]] == ["research"]
    assert [(r["topic"], r["key"]) for r in body["quotes"][0]["shown_in"]] == [
        ("rag", "library/vectors")
    ]


def test_a_quote_no_longer_matching_its_passage_is_not_served(
    built: course_build.CourseBuildReport, stored: Session, api: TestClient
) -> None:
    """Defence in depth: the offsets are re-checked against the stored passage (5.2)."""
    from app.storage.models import Passage

    passage = stored.get(Passage, 101)
    assert passage is not None
    passage.text = "X" * len(passage.text)
    stored.commit()

    response = api.get(f"/api/papers/{world.P1}/passages/101")

    assert_problem(response, 404, "PASSAGE_NOT_FOUND")  # cited, but no quote of it is shown
    assert "XXXX" not in response.text


def test_a_reference_quote_of_a_referenced_sentence_is_served(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    report = build_with_model(stored, db_engine, data, by_purpose())
    assert any(d.support_state in ("checked", "partly_checked") for d in report.lessons.values())
    with TestClient(create_app(app_settings(db_engine, data))) as api:
        response = api.get(f"/api/papers/{world.P3}/passages/301")

    assert response.status_code == 200, response.text
    body = response.json()
    assert {q["kind"] for q in body["quotes"]} == {"reference"}
    (quote,) = body["quotes"]
    text = world.PASSAGE_TEXTS[301][2]
    assert quote["quote"] == REFERENCE == text[quote["char_start"] : quote["char_end"]]
    for piece in _outside(text, quote["char_start"], quote["char_end"]):
        assert piece not in response.text
    assert quote["shown_in"] and all(r["topic"] == "rag" for r in quote["shown_in"])


def test_a_passage_cited_without_a_quote_is_not_served(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    """Literal reading of plan section 8: served only when a lesson shows a quote span of it."""

    def no_quote(user: str) -> dict[str, Any]:
        answer = check_answer(user)
        for sentence in answer["sentences"]:
            sentence["reference_quote"] = None
        return answer

    report = build_with_model(stored, db_engine, data, by_purpose(check=no_quote))
    records = [
        rec
        for doc in report.lessons.values()
        for block in doc.blocks
        for support in getattr(block, "sentence_support", [])
        for rec in support.support_records
    ]
    assert records and {(r.passage_id, r.reference_quote) for r in records} == {(301, None)}
    with TestClient(create_app(app_settings(db_engine, data))) as api:
        response = api.get(f"/api/papers/{world.P3}/passages/301")

    body = assert_problem(response, 404, "PASSAGE_NOT_FOUND")
    assert body["detail"] == api_message(ApiErrorCode.PASSAGE_NOT_FOUND)[1]
    assert "Cosine" not in response.text


# ------------------------------------------------------------ B0 courses are not served
def test_a_b0_course_is_not_served_here_and_its_endpoint_is_unchanged(
    db_session: Session, db_engine: Engine, tmp_path: Path
) -> None:
    from tests import test_course_pipeline as b0

    b0.seed(db_session)
    b0.write_primer(tmp_path)
    b0.run(db_session, db_engine, tmp_path)
    settings = b0.settings_for(db_engine, tmp_path)
    with TestClient(create_app(settings)) as api:
        old = api.get("/api/landscapes/rag/course")
        new = api.get("/api/courses/rag")
        lesson = api.get("/api/courses/rag/lessons/rag/intro")

    assert old.status_code == 200
    assert old.json() == b0.load_course(db_session, "rag").model_dump(mode="json")  # type: ignore[union-attr]
    assert_problem(new, 404, "CURRICULUM_COURSE_NOT_FOUND")
    assert_problem(lesson, 404, "CURRICULUM_COURSE_NOT_FOUND")


def test_an_a4_course_is_not_served_by_the_b0_endpoint(
    built: course_build.CourseBuildReport, api: TestClient
) -> None:
    assert_problem(api.get("/api/landscapes/rag/course"), 404, "COURSE_NOT_FOUND")


# ----------------------------------------------------------------------- job handovers
def _active_job_at(session: Session, stage: JobStage) -> uuid.UUID:
    topic = session.scalar(select(Topic).where(Topic.slug == "rag"))
    assert topic is not None
    jobs = JobRepository(session)
    job = jobs.create(topic.id)
    jobs.start(job)
    jobs.advance_stage(job, stage)
    session.commit()
    return job.id


@pytest.mark.parametrize("stage", [JobStage.COURSE, JobStage.DEEP_EXTRACT])
@pytest.mark.parametrize("generation", [True, False])
@pytest.mark.parametrize("force", [False, True])
def test_a_landscape_request_never_joins_another_kind_of_job(
    stored: Session, db_engine: Engine, data: Path, stage: JobStage, generation: bool, force: bool
) -> None:
    """409 `TOPIC_BUSY` at the join's place: before the generation switch, whichever it says."""
    job_id = _active_job_at(stored, stage)
    limit = 20 if generation else 0
    settings = app_settings(db_engine, data, landscape_global_limit_per_hour=limit)
    with TestClient(create_app(settings)) as api:
        response = api.post("/api/landscapes", json={"topic": "RAG", "force_refresh": force})
        health = api.get("/api/health").json()

    body = assert_problem(response, 409, "TOPIC_BUSY")
    assert body["detail"] == api_message(ApiErrorCode.TOPIC_BUSY)[1]
    assert str(job_id) not in response.text
    assert jobs_count(stored) == 1
    assert health["generation"]["available"] is generation  # the switch is untouched


def test_losing_the_create_race_to_another_kind_of_job_is_busy_and_refunds(
    stored: Session, db_engine: Engine, data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _active_job_at(stored, JobStage.COURSE)
    real_find = JobRepository.find_active_for_topic
    hidden: list[bool] = []

    def not_seen_once(self: JobRepository, topic_id: int) -> Any:
        if not hidden:  # the route's check misses the course job that just started
            hidden.append(True)
            return None
        return real_find(self, topic_id)

    monkeypatch.setattr(JobRepository, "find_active_for_topic", not_seen_once)
    settings = app_settings(db_engine, data, landscape_global_limit_per_hour=20)
    with TestClient(create_app(settings)) as api:
        response = api.post("/api/landscapes", json={"topic": "RAG"})
        limits = api.app.state.limits  # type: ignore[attr-defined]
        hits = (limits.per_address._hits.get("testclient"), limits.overall._hits.get("*"))

    assert_problem(response, 409, "TOPIC_BUSY")
    assert hits == (None, None)  # refunded
    assert jobs_count(stored) == 1


def test_a_landscape_job_in_flight_is_still_joined(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    settings = app_settings(db_engine, data, landscape_global_limit_per_hour=20)
    with TestClient(create_app(settings)) as api:
        first = api.post("/api/landscapes", json={"topic": "RAG"})
        again = api.post("/api/landscapes", json={"topic": "RAG"})
    assert first.status_code == again.status_code == 202
    assert again.json()["joined"] and again.json()["job_id"] == first.json()["job_id"]


def test_a_completed_course_job_is_not_served(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    report = build_with_model(stored, db_engine, data, OfflineProvider())
    job = stored.get(Job, report.job_id)
    assert job is not None and job.status is JobStatus.COMPLETE and job.stage is JobStage.DONE
    with TestClient(create_app(app_settings(db_engine, data))) as api:
        assert_problem(api.get(f"/api/jobs/{job.id}"), 404, "JOB_NOT_FOUND")
        assert_problem(
            api.delete(f"/api/jobs/{job.id}", headers={"X-Cancel-Token": "x"}),
            404,
            "JOB_NOT_FOUND",
        )


async def test_a_completed_deep_extraction_job_is_not_served(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    report = await deep_extract_stage(stored, db_engine, Scripted(deep_answer))
    job = stored.get(Job, report.job_id)
    assert job is not None and job.status is JobStatus.COMPLETE and job.stage is JobStage.DONE
    with TestClient(create_app(app_settings(db_engine, data))) as api:
        assert_problem(api.get(f"/api/jobs/{job.id}"), 404, "JOB_NOT_FOUND")
        assert_problem(api.delete(f"/api/jobs/{job.id}"), 404, "JOB_NOT_FOUND")


@pytest.mark.parametrize("status", [JobStatus.FAILED, JobStatus.CANCELLED])
@pytest.mark.parametrize("stage", [JobStage.COURSE, JobStage.DEEP_EXTRACT])
def test_an_ended_job_of_another_kind_is_not_served(
    stored: Session, api: TestClient, stage: JobStage, status: JobStatus
) -> None:
    job_id = _active_job_at(stored, stage)
    jobs = JobRepository(stored)
    job = jobs.get(job_id)
    assert job is not None
    if status is JobStatus.FAILED:
        jobs.fail(job, "RuntimeError", "boom")
    else:
        jobs.cancel(job)
    stored.commit()
    assert_problem(api.get(f"/api/jobs/{job_id}"), 404, "JOB_NOT_FOUND")
    assert_problem(api.delete(f"/api/jobs/{job_id}"), 404, "JOB_NOT_FOUND")


@pytest.mark.parametrize(
    ("checkpoint", "served"),
    [({"search": {"paper_ids": []}}, True), ({}, False), ({"course": {"course_id": 1}}, False)],
)
def test_a_completed_job_is_served_only_with_a_landscape_checkpoint(
    stored: Session, api: TestClient, checkpoint: dict[str, Any], served: bool
) -> None:
    topic = stored.scalar(select(Topic).where(Topic.slug == "rag"))
    assert topic is not None
    jobs = JobRepository(stored)
    job = jobs.create(topic.id)
    jobs.start(job)
    jobs.update_progress(job, checkpoint=checkpoint)
    jobs.complete(job)
    stored.commit()

    response = api.get(f"/api/jobs/{job.id}")

    if served:
        assert response.status_code == 200 and response.json()["stage"] == "done"
    else:
        assert_problem(response, 404, "JOB_NOT_FOUND")


def _probe(engine: Engine, data: Path, session: Session) -> dict[str, Any]:
    """While another kind of job has just been created and started (still at stage `search`):
    what a landscape request and a job poll get, and the row as committed."""
    job = session.scalar(select(Job).where(Job.status == JobStatus.RUNNING))
    assert job is not None
    settings = app_settings(engine, data, landscape_global_limit_per_hour=20)
    with TestClient(create_app(settings)) as api:
        return {
            "stage": job.stage,
            "checkpoint": dict(job.checkpoint),
            "post": api.post("/api/landscapes", json={"topic": "RAG"}),
            "get": api.get(f"/api/jobs/{job.id}"),
            "delete": api.delete(f"/api/jobs/{job.id}"),
            "job_id": job.id,
        }


class _Stop(Exception):
    pass


def _assert_never_joined_or_served(seen: dict[str, Any], kind: str, session: Session) -> None:
    assert seen["stage"] is JobStage.SEARCH  # before it entered its own stage
    assert seen["checkpoint"] == {"job_kind": kind}  # the marker is in the first commit
    assert_problem(seen["post"], 409, "TOPIC_BUSY")
    assert_problem(seen["get"], 404, "JOB_NOT_FOUND")
    assert_problem(seen["delete"], 404, "JOB_NOT_FOUND")
    session.expire_all()
    job = session.get(Job, seen["job_id"])
    assert job is not None and job.status is JobStatus.FAILED and job.stage is JobStage.SEARCH
    assert jobs_count(session) == 1  # the landscape request created nothing


def test_a_course_job_is_marked_from_its_first_commit(
    stored: Session, db_engine: Engine, data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    async def at_start(session: Session, *args: Any, **kwargs: Any) -> Any:
        seen.update(_probe(db_engine, data, session))
        raise _Stop

    monkeypatch.setattr(course_build, "_run_with_client", at_start)
    with pytest.raises(_Stop):
        build_with_model(stored, db_engine, data, OfflineProvider())

    _assert_never_joined_or_served(seen, "course", stored)
    with TestClient(create_app(app_settings(db_engine, data))) as api:  # failed: still 404
        assert_problem(api.get(f"/api/jobs/{seen['job_id']}"), 404, "JOB_NOT_FOUND")


async def test_a_deep_extraction_job_is_marked_from_its_first_commit(
    stored: Session, db_engine: Engine, data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.pipeline import deep_extract

    seen: dict[str, Any] = {}

    async def at_start(session: Session, *args: Any, **kwargs: Any) -> Any:
        seen.update(_probe(db_engine, data, session))
        raise _Stop

    monkeypatch.setattr(deep_extract, "_run", at_start)
    with pytest.raises(_Stop):
        await deep_extract_stage(stored, db_engine, Scripted(deep_answer))

    _assert_never_joined_or_served(seen, "deep_extract", stored)


def test_the_kind_marker_alone_decides(stored: Session) -> None:
    """A marked job is another kind at any stage and status, a landscape stage included."""
    from app.api.job_kinds import is_landscape_job

    topic = stored.scalar(select(Topic).where(Topic.slug == "rag"))
    assert topic is not None
    jobs = JobRepository(stored)
    job = jobs.create(topic.id, checkpoint={"job_kind": "course"})
    assert not is_landscape_job(job)  # queued at `search`
    jobs.start(job)
    jobs.update_progress(job, checkpoint={"search": {"paper_ids": []}})
    jobs.complete(job)
    assert not is_landscape_job(job)  # done with a landscape checkpoint too


def test_the_create_race_check_uses_the_same_rule(stored: Session) -> None:
    """`ActiveJobExists` carries the job that won; the route reads its kind from that row."""
    _active_job_at(stored, JobStage.COURSE)
    topic = stored.scalar(select(Topic).where(Topic.slug == "rag"))
    assert topic is not None
    with pytest.raises(ActiveJobExists) as caught:
        JobRepository(stored).create(topic.id)
    from app.api.job_kinds import is_landscape_job

    assert not is_landscape_job(caught.value.job)


# ---------------------------------------------------------------------- pins and layering
def test_the_path_grammars_match_the_contract() -> None:
    assert curriculum.SLUG.pattern == concepts_router.CONCEPT_SLUG_PATTERN
    assert course_build._LESSON_ID.pattern == courses_router.LESSON_ID_PATTERN
    grammar = re.compile(courses_router.TOPIC_SLUG_PATTERN)
    for topic in ("RAG", "retrieval augmented generation", "C++ / C#", "x 2.0 beta"):
        assert grammar.match(slugify(topic))


def test_the_course_routers_only_read() -> None:
    """No build, no sync, and no read of a lesson's verification log (`logs`)."""
    for name in ("routers/courses.py", "routers/concepts.py", "course_reads.py"):
        tree = ast.parse((APP / "api" / name).read_text(encoding="utf-8"))
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        names |= {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
        attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        assert not {"build_course", "sync_curriculum", "build_topic_course"} & names, name
        assert not {"logs", "verification_log"} & attrs, name
