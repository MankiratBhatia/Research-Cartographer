"""Learning step A4.5: the course stage's model path (`build_course` with a `client_factory`).

The world is the A4.4 one (`tests/test_course_build.py`: topic `rag`, papers P1 to P4, the
survey P3 on the reference allow-list). The providers are the refusing stand-in
(`OfflineProvider`), a scripted provider (`tests/learn_a4_model.Scripted`, ledger identity
`fixture/<model>`) and `FixtureProvider` replays: no network and no real model request.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session

from app.config import Settings
from app.learn import verify as verify_module
from app.learn.assemble import lesson_bytes
from app.llm.pricing import UnknownModelPrice
from app.llm.prompts.registry import CHECK_PROMPT_VERSION
from app.llm.providers.fixtures import FixtureProvider
from app.llm.providers.offline import OfflineProvider
from app.llm.types import FatalProviderError, LLMConfigError, LLMRequest
from app.pipeline import course_build
from app.pipeline.course_build import (
    CourseBuildError,
    CourseBuildReport,
    InvalidLessonFile,
    build_course,
)
from app.storage.models import (
    ClaimLabel,
    ClaimSupport,
    Course,
    Job,
    JobStage,
    JobStatus,
    Lesson,
    LLMCall,
    SupportMethod,
    SupportVerdict,
    Topic,
)
from app.storage.repositories import ClaimRecord, JobAbandoned, SupportRecord
from tests import learn_a4_world as world
from tests.learn_a4_model import (
    Scripted,
    block,
    fatal,
    invalid,
    lesson_reply,
    plan_reply,
    refusal,
)
from tests.test_course_build import (
    LIBRARY_QUOTERS,
    NOW,
    _add_landscape,
    _lesson_quoting,
    embedder,
    footprint,
    library_quotes,
    out_path,
    seed,
    write_files,
)

REFERENCE = "Cosine similarity measures the angle between two vectors."
CHECK_MODEL = "claude-haiku-5-5"


@pytest.fixture
def data(tmp_path: Path) -> Path:
    folder = tmp_path / "data"
    write_files(folder)
    return folder


@pytest.fixture
def stored(db_session: Session, data: Path) -> Session:
    seed(db_session)
    return db_session


def settings_for(engine: Engine, data: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "database_url": engine.url.render_as_string(hide_password=False),
        "data_dir": data,
        "usd_to_inr": 90.0,
    }
    values.update(overrides)
    return Settings(**values)


def run(
    session: Session, engine: Engine, data: Path, provider: Any, **overrides: Any
) -> CourseBuildReport:
    return build_course(
        "rag",
        session,
        settings=settings_for(engine, data, **overrides),
        client_factory=lambda _: provider,
        embedder=embedder(),
        now=NOW,
    )


def calls(session: Session) -> list[LLMCall]:
    return list(session.scalars(select(LLMCall).order_by(LLMCall.id)))


def jobs(session: Session) -> list[Job]:
    return list(session.scalars(select(Job)))


_SENTENCE = re.compile(r"^SENTENCE (\d+):", re.MULTILINE)
_CLAIM = re.compile(r"^CLAIM (\d+):", re.MULTILINE)


def check_answer(user: str) -> dict[str, Any]:
    """A checker reply: `supports` with the reference passage 301 for every sentence offered it,
    `no_relevant_passage` for the others; every claim is stated."""
    sentences = []
    chunks = re.split(r"(?m)^(?=SENTENCE \d+:|CLAIM \d+:)", user)
    for chunk in chunks:
        found = _SENTENCE.match(chunk)
        if not found:
            continue
        has_301 = "\n  PASSAGE 301:" in chunk
        sentences.append(
            {
                "sentence": int(found.group(1)),
                "verdict": "supports" if has_301 else "no_relevant_passage",
                "passage_id": 301 if has_301 else None,
                "reference_quote": REFERENCE if has_301 else None,
            }
        )
    claims = [{"claim": int(n), "states_it": True} for n in _CLAIM.findall(user)]
    return {"sentences": sentences, "claims": claims}


def by_purpose(plan: Any = None, lesson: Any = None, check: Any = check_answer) -> Scripted:
    """A scripted provider answering by purpose. `plan` and `lesson` are an answer or a function
    of the request; `check` is a function of the request's user text."""

    def answer(request: LLMRequest) -> Any:
        if request.purpose == "check":
            return check(request.user)
        handler = plan if request.purpose.startswith("plan") else lesson
        if handler is None:
            raise AssertionError(f"unexpected {request.purpose} request")
        return handler(request) if callable(handler) else handler

    return Scripted(answer)


# ------------------------------------------------------------------- the refusing stand-in
def test_the_refusing_stand_in_builds_a_course_with_no_check_under_one_job(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    report = run(stored, db_engine, data, OfflineProvider())

    (job,) = jobs(stored)
    assert report.job_id == job.id and job.status is JobStatus.COMPLETE
    assert job.checkpoint["course"]["course_id"] == report.course_id
    rows = calls(stored)
    assert rows and all(c.purpose == "check" and c.job_id == job.id for c in rows)
    assert all(c.model == f"offline/{CHECK_MODEL}" and c.paper_id is None for c in rows)
    assert {c.subject_key for c in rows} <= {f"check:{k}" for k in report.document.lessons}
    assert len({c.subject_key for c in rows}) == len(rows)  # one call per lesson, no retry
    assert report.requests == {"check": len(rows)}
    assert {d.support_state for d in report.lessons.values()} <= {"not_checked", "none"}
    assert report.document.coverage.checker is None
    assert report.outline_source == "file" and report.written == report.unwritten == []
    assert all(e.startswith("check ") and e.endswith(": unusable") for e in report.events)
    assert out_path(data).exists()


def test_an_unchanged_rerun_reuses_the_course_with_no_job_and_no_request(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    first = run(stored, db_engine, data, OfflineProvider())
    before = (len(jobs(stored)), len(calls(stored)), footprint(stored))

    again = run(stored, db_engine, data, OfflineProvider())

    assert again.reused and again.course_id == first.course_id and again.job_id is None
    assert (len(jobs(stored)), len(calls(stored)), footprint(stored)) == before


def test_another_checker_identity_is_a_new_course_version(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    first = run(stored, db_engine, data, OfflineProvider())
    second = run(stored, db_engine, data, OfflineProvider(), course_checker_model="other-model")
    assert not second.reused and second.version == first.version + 1


def test_without_usd_to_inr_nothing_starts(stored: Session, db_engine: Engine, data: Path) -> None:
    with pytest.raises(LLMConfigError):
        run(stored, db_engine, data, OfflineProvider(), usd_to_inr=None)
    assert jobs(stored) == [] and calls(stored) == []
    assert footprint(stored)[0] == 0


# ------------------------------------------------------------------------ checker verdicts
def test_a_supports_verdict_on_the_reference_passage_is_stored(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    provider = by_purpose()

    report = run(stored, db_engine, data, provider)

    assert report.document.coverage.checker == f"fixture/{CHECK_MODEL}"
    assert {r.fixture_key for r in provider.requests} == {c.subject_key for c in calls(stored)}
    supports = stored.scalars(
        select(ClaimSupport).where(ClaimSupport.method == SupportMethod.MODEL_CHECK)
    ).all()
    assert supports and {(s.verdict, s.passage_id) for s in supports} == {
        (SupportVerdict.SUPPORTS, 301)
    }
    assert any(d.support_state in ("checked", "partly_checked") for d in report.lessons.values())


def test_apply_checks_runs_exactly_once_per_checked_lesson(
    stored: Session, db_engine: Engine, data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: Counter[str] = Counter()
    original = verify_module.apply_checks

    def spy(lesson: Any, outcome: Any, **kwargs: Any) -> None:
        seen[lesson.draft.key] += 1
        original(lesson, outcome, **kwargs)

    monkeypatch.setattr(course_build, "apply_checks", spy)

    report = run(stored, db_engine, data, by_purpose())

    assert set(seen) == set(report.lessons) and set(seen.values()) == {1}


def test_the_stage_refuses_a_model_check_row_it_may_not_store(
    stored: Session, db_engine: Engine, data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`_check_support_rows` runs on the model path's rows: a `does_not_support` record (which
    the verifier never produces) stops the build, nothing of the course is stored and the job
    fails."""
    original = course_build.claim_records

    def forged(doc: Any) -> list[ClaimRecord]:
        out = original(doc)
        for i, claim in enumerate(out):
            if claim.label is ClaimLabel.TEACHING:
                out[i] = ClaimRecord(
                    block_id=claim.block_id,
                    idx=claim.idx,
                    label=claim.label,
                    text=claim.text,
                    supports=(
                        SupportRecord(
                            method=SupportMethod.MODEL_CHECK,
                            passage_id=301,
                            verdict=SupportVerdict.DOES_NOT_SUPPORT,
                        ),
                    ),
                )
                break
        return out

    monkeypatch.setattr(course_build, "claim_records", forged)

    with pytest.raises(CourseBuildError, match="refusing to store"):
        run(stored, db_engine, data, by_purpose())

    (job,) = jobs(stored)
    assert job.status is JobStatus.FAILED and job.error_type == "CourseBuildError"
    assert footprint(stored)[:4] == (0, 0, 0, 0) and not out_path(data).exists()
    assert calls(stored)  # the requests already sent stay recorded


def test_a_fixture_replay_keyed_by_subject_reproduces_the_scripted_course(
    stored: Session, db_engine: Engine, data: Path, tmp_path: Path
) -> None:
    scripted = by_purpose()
    first = run(stored, db_engine, data, scripted)
    folder = tmp_path / "fixtures" / CHECK_PROMPT_VERSION
    folder.mkdir(parents=True)
    for request in scripted.requests:
        assert request.fixture_key is not None
        name = request.fixture_key.replace("/", "_") + ".json"
        (folder / name).write_text(
            json.dumps({"responses": [{"output": check_answer(request.user)}]}), encoding="utf-8"
        )

    replay = run(stored, db_engine, data, FixtureProvider(tmp_path / "fixtures"))

    assert not replay.reused and replay.version == first.version + 1
    assert {k: d.support_state for k, d in replay.lessons.items()} == {
        k: d.support_state for k, d in first.lessons.items()
    }
    assert {k: [b.model_dump() for b in d.blocks] for k, d in replay.lessons.items()} == {
        k: [b.model_dump() for b in d.blocks] for k, d in first.lessons.items()
    }


def test_an_exhausted_budget_gives_no_verdict_for_the_rest(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    provider = by_purpose()

    report = run(stored, db_engine, data, provider, max_llm_requests_per_job=1)

    assert len(provider.requests) == 1 and len(calls(stored)) == 1
    assert any(e.endswith(": budget") for e in report.events)
    (job,) = jobs(stored)
    assert job.status is JobStatus.COMPLETE
    states = Counter(d.support_state for d in report.lessons.values())
    assert states["not_checked"] >= 1


# ---------------------------------------------------------------------- CS15: fatal errors
def test_a_fatal_error_while_checking_fails_the_job_and_stores_nothing(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    with pytest.raises(FatalProviderError):
        run(stored, db_engine, data, by_purpose(check=lambda user: fatal()))

    (job,) = jobs(stored)
    assert job.status is JobStatus.FAILED and job.stage is JobStage.COURSE
    assert footprint(stored)[:4] == (0, 0, 0, 0) and not out_path(data).exists()
    assert [c.purpose for c in calls(stored)] == ["check"]


def test_a_fatal_error_while_writing_fails_the_job_and_stores_nothing(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    (data / "courses" / "rag" / "lessons" / "metrics.yaml").unlink()

    with pytest.raises(FatalProviderError):
        run(stored, db_engine, data, by_purpose(lesson=lambda r: fatal()))

    (job,) = jobs(stored)
    assert job.status is JobStatus.FAILED
    assert footprint(stored)[:4] == (0, 0, 0, 0)
    (call,) = calls(stored)
    assert (call.purpose, call.subject_key) == ("lesson", "lesson:rag/metrics")


def test_a_reaped_job_keeps_its_outcome_and_nothing_is_stored(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    def reap(user: str) -> dict[str, Any]:
        with Session(db_engine) as other:  # another worker reaps the job mid-run
            other.execute(update(Job).values(status=JobStatus.FAILED, error_message="reaped"))
            other.commit()
        return check_answer(user)

    with pytest.raises(JobAbandoned):
        run(stored, db_engine, data, by_purpose(check=reap))

    (job,) = jobs(stored)
    stored.refresh(job)
    assert job.status is JobStatus.FAILED and job.error_message == "reaped"
    assert footprint(stored)[:4] == (0, 0, 0, 0)


# ------------------------------------------------------------------ the planner and writer
def _written_lesson(request: LLMRequest) -> Any:
    if "\nkey: rag/blank\n" in request.user:
        return invalid()
    return lesson_reply(
        "Search basics",
        block("prose", sentences=["A search engine ranks documents for a query."]),
    )


PLAN = plan_reply(
    {
        "p01": [
            ("library/vectors", "Vectors", ["vectors"], []),
            ("rag/intro", "Intro", [], []),
        ],
        "p05": [
            ("library/bm25", "Keyword search", ["bm25"], ["library/vectors"]),
            ("rag/new", "Search basics", [], ["rag/intro", "ghost"]),
            ("rag/blank", "Blank", [], []),
        ],
    }
)


def test_with_no_outline_file_the_planner_decides_and_the_writer_writes(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    (data / "courses" / "rag" / "outline.yaml").unlink()
    provider = by_purpose(plan=PLAN, lesson=_written_lesson)

    report = run(stored, db_engine, data, provider)

    assert report.outline_source == "model"
    omitted = [p for p in report.plan_problems if p.endswith("(omitted)")]
    assert omitted == [
        "rag/chunking: lesson file left out of the planned outline (omitted)",
        "rag/metrics: lesson file left out of the planned outline (omitted)",
    ]
    assert not any(e.rule == "omitted" for e in report.verification_log)  # not a log rule
    assert [p.lessons for p in report.document.outline if p.lessons] == [
        ["library/vectors", "rag/intro"],
        ["library/bm25", "rag/new", "rag/blank"],
    ]
    assert report.written == ["rag/new"] and report.unwritten == ["rag/blank"]
    assert report.lessons["rag/new"].written and report.lessons["rag/new"].writer == (
        "fixture/claude-sonnet-5-5"
    )
    assert not report.lessons["rag/blank"].written
    assert ("rag/new", "ghost", "unknown_prerequisite") in {
        (e.lesson_key, e.original, e.rule) for e in report.verification_log
    }
    keys = Counter((c.purpose, c.subject_key) for c in calls(stored))
    assert keys[("plan", "plan:rag")] == 1
    assert keys[("lesson", "lesson:rag/new")] == 1
    assert keys[("lesson", "lesson:rag/blank")] == 1
    assert keys[("lesson_repair", "lesson:rag/blank")] == 1
    stored_keys = set(stored.scalars(select(Lesson.key)))
    assert {"rag/new", "rag/blank"} <= stored_keys and "rag/chunking" not in stored_keys


def test_the_refusing_stand_in_plans_the_fallback_outline_and_leaves_lessons_unwritten(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    (data / "courses" / "rag" / "outline.yaml").unlink()

    report = run(stored, db_engine, data, OfflineProvider())

    assert report.outline_source == "fallback"
    assert not any(p.endswith("(omitted)") for p in report.plan_problems)
    keys = [k for p in report.document.outline for k in p.lessons]
    assert set(keys) == {
        "library/vectors",
        "library/cosine-similarity",
        "library/chunking",
        "library/bm25",
        "library/rank-fusion",
        "rag/chunking",
        "rag/intro",
        "rag/metrics",
    }
    # rag/intro and rag/metrics (no concept) go to p04, rag/chunking (technique) to p05; the
    # reorder then moves rag/metrics' prerequisites (rag/chunking, library/bm25) before it.
    parts = {p.part: p.lessons for p in report.document.outline if p.lessons}
    assert parts == {
        "p02": ["library/vectors", "library/cosine-similarity"],
        "p04": ["rag/intro", "library/bm25", "rag/chunking", "rag/metrics"],
        "p05": ["library/chunking", "library/rank-fusion"],
    }
    for key in ("rag/chunking", "rag/intro", "rag/metrics"):
        assert report.lessons[key].written and report.lessons[key].writer == "development session"
    assert set(report.unwritten) == set(keys) - {
        "library/vectors",
        "library/bm25",
        "rag/chunking",
        "rag/intro",
        "rag/metrics",
    }
    assert report.document.coverage.unwritten == len(report.unwritten)
    purposes = Counter(c.purpose for c in calls(stored))
    assert purposes["plan"] == 1 and purposes["plan_retry"] == 1
    assert purposes["lesson"] == len(report.unwritten)  # a refusal is not repaired
    (job,) = jobs(stored)
    assert job.status is JobStatus.COMPLETE


def test_a_refused_plan_retry_and_refusals_are_events(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    (data / "courses" / "rag" / "outline.yaml").unlink()
    provider = by_purpose(plan=refusal(), lesson=lambda r: refusal(), check=lambda u: refusal())
    report = run(stored, db_engine, data, provider)
    assert "plan: unusable" in report.events and "plan_retry: unusable" in report.events
    assert any(e.startswith("lesson library/") for e in report.events)
    assert footprint(stored)[0] == 1  # one course row
    assert stored.scalar(select(Course.id)) == report.course_id


# ------------------------------------------------------------ the re-run key and pricing
@pytest.mark.parametrize("which", ["plan_prompt", "lesson_prompt", "check_prompt"])
@pytest.mark.parametrize("change", ["version", "sha256"])
def test_a_changed_prompt_version_or_hash_gives_a_new_course_version(
    stored: Session,
    db_engine: Engine,
    data: Path,
    monkeypatch: pytest.MonkeyPatch,
    which: str,
    change: str,
) -> None:
    first = run(stored, db_engine, data, OfflineProvider())
    original = getattr(course_build, which)()
    changed = replace(
        original,
        **({"version": original.version + "_x"} if change == "version" else {"sha256": "0" * 64}),
    )
    monkeypatch.setattr(course_build, which, lambda: changed)

    second = run(stored, db_engine, data, OfflineProvider())

    assert not second.reused and second.version == first.version + 1
    assert second.job_id is not None and second.job_id != first.job_id


class _RealIdentity:
    """A provider whose ledger identity is the configured model itself (as a live provider's
    is); it must never be sent anything."""

    name = "real-identity"

    def __init__(self, *, refuse: bool = False) -> None:
        self.refuse = refuse
        self.requests: list[LLMRequest] = []

    def ledger_model(self, model: str) -> str:
        return model

    async def send(self, request: LLMRequest) -> Any:
        self.requests.append(request)
        if not self.refuse:
            raise AssertionError("the price probe must not send a request")
        return refusal()  # a local stand-in: nothing leaves the process


@pytest.mark.parametrize(
    ("planned", "field"),
    [
        (False, "course_checker_model"),
        (True, "course_planner_model"),
        (True, "course_writer_model"),
    ],
)
def test_an_unpriced_model_in_use_fails_before_any_job(
    stored: Session, db_engine: Engine, data: Path, planned: bool, field: str
) -> None:
    if planned:
        (data / "courses" / "rag" / "outline.yaml").unlink()
    priced = {
        "course_planner_model": "claude-haiku-5-5",
        "course_writer_model": "claude-haiku-5-5",
        "course_checker_model": "claude-haiku-5-5",
    }

    with pytest.raises(UnknownModelPrice):
        run(stored, db_engine, data, _RealIdentity(), **{**priced, field: "unpriced-model"})

    assert jobs(stored) == [] and calls(stored) == []
    assert footprint(stored)[:4] == (0, 0, 0, 0) and not out_path(data).exists()


def test_a_model_the_build_cannot_use_is_not_probed(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    """With an outline file and every lesson file present, neither planner nor writer can be
    called, so an unpriced planner or writer model does not stop the build."""
    provider = _RealIdentity(refuse=True)
    report = run(
        stored,
        db_engine,
        data,
        provider,
        course_planner_model="unpriced-model",
        course_writer_model="unpriced-model",
        course_checker_model="claude-haiku-5-5",
    )
    assert report.job_id is not None and report.written == report.unwritten == []
    assert provider.requests and {r.purpose for r in provider.requests} == {"check"}
    assert {c.model for c in calls(stored)} == {"claude-haiku-5-5"}


def test_a_topic_file_naming_a_lesson_the_plan_left_out_fails_before_any_writing(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    """rag/chunking's file needs rag/intro; a planned outline without rag/intro makes that
    prerequisite name neither a lesson of the outline nor a library slug: `InvalidLessonFile`
    after the plan step, before any lesson request."""
    (data / "courses" / "rag" / "outline.yaml").unlink()
    plan = plan_reply(
        {
            "p01": [("library/vectors", "Vectors", ["vectors"], [])],
            "p05": [("rag/chunking", "Chunking", ["chunking"], ["library/vectors"])],
        }
    )
    provider = by_purpose(plan=plan)

    with pytest.raises(InvalidLessonFile) as raised:
        run(stored, db_engine, data, provider)

    assert raised.value.detail == (
        "rag/chunking: prerequisite(s) rag/intro name neither a lesson of the planned outline "
        "nor a library concept slug"
    )
    (job,) = jobs(stored)
    assert job.status is JobStatus.FAILED and job.error_type == "InvalidLessonFile"
    assert job.error_message == InvalidLessonFile.message  # the fixed sentence
    assert footprint(stored)[:4] == (0, 0, 0, 0) and not out_path(data).exists()
    assert [(c.purpose, c.subject_key) for c in calls(stored)] == [("plan", "plan:rag")]
    assert [r.purpose for r in provider.requests] == ["plan"]


def test_a_planned_topic_file_with_known_prerequisites_is_used(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    """The same rule accepts a prerequisite given as a bare library slug (`vectors`) or as a
    lesson key of the planned outline (`rag/intro`)."""
    (data / "courses" / "rag" / "outline.yaml").unlink()
    plan = plan_reply(
        {
            "p01": [("rag/intro", "Intro", [], [])],
            "p05": [("rag/chunking", "Chunking", ["chunking"], [])],
        }
    )
    report = run(stored, db_engine, data, by_purpose(plan=plan))
    assert report.outline_source == "model" and report.written == []
    assert report.lessons["rag/chunking"].prerequisites == ["vectors", "rag/intro"]


# ------------------------------------------------- a library lesson in two plans (CS17)
def test_a_library_file_is_the_same_lesson_whatever_the_plan(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    """C12, D-3, CS17: a library lesson file's prerequisites are used as written, never cleaned
    for a course's plan. library/bm25 needs library/cosine-similarity (no lesson file). The
    rag plan includes cosine-similarity (written by the writer; refused, so unwritten), the
    second topic's plan leaves it out: there the prerequisite is an `unavailable` plan
    problem, not an `unknown_prerequisite` drop, and library/bm25 is the same stored version,
    byte-identical, with no log entry of either plan."""
    bm25 = data / "curriculum" / "lessons" / "bm25.yaml"
    raw = yaml.safe_load(bm25.read_text(encoding="utf-8"))
    raw["prerequisites"] = ["library/cosine-similarity"]
    bm25.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    (data / "courses" / "rag" / "outline.yaml").unlink()
    with_cosine = plan_reply(
        {
            "p02": [("library/cosine-similarity", "Cosine similarity", ["cosine-similarity"], [])],
            "p05": [("library/bm25", "Keyword search", ["bm25"], [])],
        }
    )
    rag = run(stored, db_engine, data, by_purpose(plan=with_cosine, lesson=lambda r: refusal()))

    topic = Topic(slug="dense-retrieval", raw_query="dense retrieval", expanded_queries=["dr"])
    stored.add(topic)
    stored.flush()
    _add_landscape(stored, topic, [world.P1])
    stored.commit()
    without_cosine = plan_reply({"p05": [("library/bm25", "Keyword search", ["bm25"], [])]})
    dense = build_course(
        "dense retrieval",
        stored,
        settings=settings_for(db_engine, data),
        client_factory=lambda _: by_purpose(plan=without_cosine),
        embedder=embedder(),
        now=NOW,
    )

    assert rag.outline_source == dense.outline_source == "model"
    assert "library/cosine-similarity" in rag.lessons
    assert "library/cosine-similarity" not in dense.lessons
    assert lesson_bytes(rag.lessons["library/bm25"]) == lesson_bytes(dense.lessons["library/bm25"])
    assert rag.lessons["library/bm25"].prerequisites == ["library/cosine-similarity"]
    assert dense.lessons["library/bm25"].prerequisites == ["library/cosine-similarity"]
    assert "library/bm25" in dense.lessons_reused
    assert stored.scalars(select(Lesson.version).where(Lesson.key == "library/bm25")).all() == [1]
    assert "library/bm25 needs library/cosine-similarity (unavailable)" in dense.plan_problems
    assert not any(p.startswith("library/bm25") for p in rag.plan_problems)
    for report in (rag, dense):
        assert not any(
            e.lesson_key == "library/bm25"
            and e.rule in ("unknown_prerequisite", "prerequisite_cycle")
            for e in report.verification_log
        )
    row = stored.scalar(select(Lesson).where(Lesson.key == "library/bm25"))
    assert row is not None
    assert not any(e["rule"] == "unknown_prerequisite" for e in row.verification_log)
    assert row.inputs["plan_log"] == []


# ------------------------------------- a topic file needing a lesson to be written (C15)
def _intro_needs_missing(data: Path) -> None:
    (data / "courses" / "rag" / "outline.yaml").unlink()
    intro = data / "courses" / "rag" / "lessons" / "intro.yaml"
    raw = yaml.safe_load(intro.read_text(encoding="utf-8"))
    raw["prerequisites"] = ["rag/missing"]
    intro.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")


def test_a_planned_topic_file_may_need_a_lesson_the_plan_includes(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    """C15: on the planned path a topic file's prerequisite is checked against the planned
    outline, not the files present. rag/intro needs rag/missing (no file); the plan includes
    it, so the build goes on and the writer path runs (refused: stored unwritten)."""
    _intro_needs_missing(data)
    plan = plan_reply(
        {
            "p01": [("rag/missing", "Missing", [], [])],
            "p02": [("rag/intro", "Intro", [], [])],
        }
    )
    provider = by_purpose(plan=plan, lesson=lambda r: refusal(), check=lambda u: refusal())

    report = run(stored, db_engine, data, provider)

    assert report.outline_source == "model"
    assert report.unwritten == ["rag/missing"] and not report.lessons["rag/missing"].written
    assert report.lessons["rag/intro"].prerequisites == ["rag/missing"]
    assert report.lessons["rag/intro"].written
    (job,) = jobs(stored)
    assert job.status is JobStatus.COMPLETE
    assert {"rag/missing", "rag/intro"} <= set(stored.scalars(select(Lesson.key)))


def test_a_planned_topic_file_needing_a_lesson_the_plan_leaves_out_fails_after_planning(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    """C15: the same file with a plan that leaves rag/missing out: `InvalidLessonFile` right
    after planning, one failed job, the plan request recorded and nothing else, nothing
    stored, no file."""
    _intro_needs_missing(data)
    plan = plan_reply({"p02": [("rag/intro", "Intro", [], [])]})
    provider = by_purpose(plan=plan)

    with pytest.raises(InvalidLessonFile) as raised:
        run(stored, db_engine, data, provider)

    assert raised.value.detail == (
        "rag/intro: prerequisite(s) rag/missing name neither a lesson of the planned outline "
        "nor a library concept slug"
    )
    (job,) = jobs(stored)
    assert job.status is JobStatus.FAILED and job.error_type == "InvalidLessonFile"
    assert [(c.purpose, c.subject_key) for c in calls(stored)] == [("plan", "plan:rag")]
    assert [r.purpose for r in provider.requests] == ["plan"]
    assert footprint(stored)[:4] == (0, 0, 0, 0) and not out_path(data).exists()


def test_with_an_outline_file_an_unknown_topic_prerequisite_is_refused_at_load(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    """The outline-file path is unchanged: the outline is known at load, so a topic file
    naming a lesson outside it is `InvalidLessonFile` before any job or request."""
    intro = data / "courses" / "rag" / "lessons" / "intro.yaml"
    raw = yaml.safe_load(intro.read_text(encoding="utf-8"))
    raw["prerequisites"] = ["rag/missing"]
    intro.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")

    with pytest.raises(InvalidLessonFile):
        run(stored, db_engine, data, OfflineProvider())

    assert jobs(stored) == [] and calls(stored) == []


def test_a_model_edge_closing_a_cycle_with_a_topic_file_is_the_one_removed(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    """C11 through the stage: the plan's rag/missing needs rag/intro, whose file needs
    rag/missing. The model edge is removed and logged on rag/missing; rag/intro is used as
    written, with no log entry for the plan."""
    _intro_needs_missing(data)
    plan = plan_reply(
        {
            "p01": [("rag/missing", "Missing", [], ["rag/intro"])],
            "p02": [("rag/intro", "Intro", [], [])],
        }
    )
    provider = by_purpose(plan=plan, lesson=lambda r: refusal(), check=lambda u: refusal())

    report = run(stored, db_engine, data, provider)

    assert report.lessons["rag/intro"].prerequisites == ["rag/missing"]
    assert report.lessons["rag/missing"].prerequisites == []
    cycles = [e for e in report.verification_log if e.rule == "prerequisite_cycle"]
    assert [(e.lesson_key, e.original) for e in cycles] == [
        ("rag/missing", "rag/missing -> rag/intro")
    ]
    (job,) = jobs(stored)
    assert job.status is JobStatus.COMPLETE


def test_a_cycle_among_library_files_on_the_planned_path_is_refused_before_any_job(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    """C11, C12: library/vectors' file needs bm25 and library/bm25's file needs vectors: a
    cycle among written files is `InvalidLessonFile` at load, before any job or request."""
    (data / "courses" / "rag" / "outline.yaml").unlink()
    vectors = data / "curriculum" / "lessons" / "vectors.yaml"
    raw = yaml.safe_load(vectors.read_text(encoding="utf-8"))
    raw["prerequisites"] = ["library/bm25"]
    vectors.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    provider = by_purpose(plan=PLAN)

    with pytest.raises(InvalidLessonFile) as raised:
        run(stored, db_engine, data, provider)

    assert "prerequisite cycle" in raised.value.detail
    assert jobs(stored) == [] and calls(stored) == [] and provider.requests == []
    assert footprint(stored) == (0, 0, 0, 0, 0, 0) and not out_path(data).exists()


def test_a_plan_that_changes_a_file_s_prerequisites_fails_the_job_and_stores_nothing(
    stored: Session, db_engine: Engine, data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The guard in `_apply_plan`: a lesson file is used as written. A planner outcome that
    changed a file's prerequisites (impossible by construction; forced here) raises
    `CourseBuildError`: the job fails and nothing of the course is stored."""
    (data / "courses" / "rag" / "outline.yaml").unlink()
    original = course_build.Planner.plan

    async def tampered(self: Any, sheet: Any) -> Any:
        outcome = await original(self, sheet)
        entry = outcome.entries["library/bm25"]
        entries = {**outcome.entries, "library/bm25": replace(entry, prerequisites=())}
        return replace(outcome, entries=entries)

    monkeypatch.setattr(course_build.Planner, "plan", tampered)
    provider = by_purpose(plan=PLAN, lesson=lambda r: refusal(), check=lambda u: refusal())

    with pytest.raises(CourseBuildError):
        run(stored, db_engine, data, provider)

    (job,) = jobs(stored)
    assert job.status is JobStatus.FAILED and job.error_type == "CourseBuildError"
    assert [c.purpose for c in calls(stored)] == ["plan"]
    assert footprint(stored)[:4] == (0, 0, 0, 0) and not out_path(data).exists()


def test_library_lessons_over_the_course_cap_fail_the_job_and_store_nothing(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    """C18 on the model path: after the library lessons (checked first) and before any topic
    lesson, `LibraryQuoteCap` fails the job; the checker requests already sent stay recorded
    and nothing of the course is stored, no file written."""
    library_quotes(data, bm25=3)

    with pytest.raises(course_build.LibraryQuoteCap):
        run(stored, db_engine, data, OfflineProvider())

    (job,) = jobs(stored)
    assert job.status is JobStatus.FAILED and job.error_type == "LibraryQuoteCap"
    rows = calls(stored)
    assert rows and {c.subject_key for c in rows} <= {
        f"check:library/{s}"
        for s in ("vectors", "bm25", "cosine-similarity", "chunking", "rank-fusion")
    }
    assert footprint(stored)[:4] == (0, 0, 0, 0) and not out_path(data).exists()


def _outline(data: Path, parts: dict[str, list[str]]) -> None:
    (data / "courses" / "rag" / "outline.yaml").write_text(
        yaml.safe_dump({"topic": "rag", "parts": parts}, sort_keys=False), encoding="utf-8"
    )


LIBRARY_ORDER = [
    "library/vectors",
    *(f"library/{s}" for s in LIBRARY_QUOTERS),
    "library/bm25",
]


def test_shown_reference_sentences_count_toward_the_library_cap(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    """C18 counts reference quotes too. cosine-similarity, chunking and rank-fusion each quote
    the survey P3 (passage 301) three times in Research blocks: 9. The checker supports every
    Teaching sentence with passage 301, so library/vectors shows 2 reference quotes of P3 and
    library/bm25 3 (pinned below): 14, refused. With the refusing checker (no reference quote)
    the same files hold 9 and build."""
    lessons = data / "curriculum" / "lessons"
    for slug in LIBRARY_QUOTERS:
        _lesson_quoting(lessons / f"{slug}.yaml", f"library/{slug}", 3, passage_id=301)
    _outline(data, {"p01": LIBRARY_ORDER, "p04": ["rag/intro"]})

    built = run(stored, db_engine, data, OfflineProvider())
    passages = world.PASSAGES
    assert [
        course_build._doc_quote_counts(built.lessons[k], passages)[world.P3] for k in LIBRARY_ORDER
    ] == [0, 3, 3, 3, 0]

    with pytest.raises(course_build.LibraryQuoteCap) as raised:
        run(stored, db_engine, data, by_purpose())

    assert str(raised.value) == (
        f"paper {world.P3}: 14 full-text quotes (at most 12) in " + ", ".join(LIBRARY_ORDER)
    )
    failed = [j for j in jobs(stored) if j.status is JobStatus.FAILED]
    assert [j.error_type for j in failed] == ["LibraryQuoteCap"]
    assert footprint(stored)[0] == 1  # only the first (refusing-checker) course


def test_reused_library_lessons_count_toward_the_library_cap(
    stored: Session, db_engine: Engine, data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The model path counts a reused library lesson by `_doc_quote_counts`: equal to what
    `quote_counts` gave when it was verified, and enough on its own to refuse a course.

    1. A course with four of the five P4-quoting library lessons (10 quotes) builds, and the
       counts the cap check saw are recorded (every lesson verified).
    2. A changed topic lesson rebuilds with every library lesson reused: the counts are the same.
    3. Adding library/bm25 (one new lesson, 3 quotes) makes 13: refused, with the four reused
       lessons counted from their stored documents (only bm25 is checked)."""
    library_quotes(data, bm25=3)
    four = [k for k in LIBRARY_ORDER if k != "library/bm25"]
    _outline(data, {"p01": four, "p04": ["rag/intro"]})
    seen: list[dict[str, dict[str, int]]] = []
    original = course_build._check_library_cap

    def spy(keys: Any, per_lesson: Any) -> None:
        seen.append({k: dict(per_lesson[k]) for k in keys})
        original(keys, per_lesson)

    monkeypatch.setattr(course_build, "_check_library_cap", spy)
    provider = by_purpose()

    first = run(stored, db_engine, data, provider)
    assert first.lessons_reused == [] and seen[-1]["library/cosine-similarity"][world.P4] == 3
    assert sum(c.get(world.P4, 0) for c in seen[-1].values()) == 10

    intro = data / "courses" / "rag" / "lessons" / "intro.yaml"
    raw = yaml.safe_load(intro.read_text(encoding="utf-8"))
    raw["title"] = "What retrieval adds"
    intro.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    second = run(stored, db_engine, data, provider)
    assert set(second.lessons_reused) == set(four)
    assert seen[-1] == seen[-2]  # `_doc_quote_counts` of the stored docs == `quote_counts`

    _outline(data, {"p01": LIBRARY_ORDER, "p04": ["rag/intro"]})
    before = footprint(stored)
    with pytest.raises(course_build.LibraryQuoteCap) as raised:
        run(stored, db_engine, data, provider)

    assert str(raised.value).startswith(f"paper {world.P4}: 13 full-text quotes")
    job = max(jobs(stored), key=lambda j: j.created_at)
    assert job.status is JobStatus.FAILED and job.error_type == "LibraryQuoteCap"
    checked = {c.subject_key for c in calls(stored) if c.job_id == job.id}
    assert checked == {"check:library/bm25"}  # the four others were reused, not checked
    assert footprint(stored)[:4] == before[:4] and not any(
        k == "library/bm25" for k in stored.scalars(select(Lesson.key))
    )


def test_a_course_of_library_lessons_only_over_the_cap_is_refused_after_the_loop(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    """C18 with no topic lesson: the check after the last lesson refuses the course; the job
    fails and nothing is stored."""
    library_quotes(data, bm25=3)
    _outline(data, {"p01": LIBRARY_ORDER})

    with pytest.raises(course_build.LibraryQuoteCap) as raised:
        run(stored, db_engine, data, OfflineProvider())

    assert str(raised.value) == (
        f"paper {world.P4}: 13 full-text quotes (at most 12) in " + ", ".join(LIBRARY_ORDER)
    )
    (job,) = jobs(stored)
    assert job.status is JobStatus.FAILED and job.error_type == "LibraryQuoteCap"
    assert {c.subject_key for c in calls(stored)} <= {f"check:{k}" for k in LIBRARY_ORDER}
    assert footprint(stored)[:4] == (0, 0, 0, 0) and not out_path(data).exists()
