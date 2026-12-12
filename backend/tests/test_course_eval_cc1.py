"""CS16 through the real CC1 entry (`build_course`, reached only by `eval.course_builds`), on the
evaluator's own fixtures: a fresh migrated database and a temporary file root. No request
leaves the process (no client, the refusing stand-in, or `plan_v1` replies the evaluator
scripted), and no network.

Two groups of cases:

- **Partial worlds** (no library file, no outline, perhaps no landscape): `ReservedTopicSlug`
  (C16), `NoLandscape`, `NoOutline`, `NoCoursePapers` and `InvalidReferenceList` (C10, at
  `<data_dir>/reference_sources.yaml`).
- **One input broken in a ready world** (`tests.course_eval_build_world.build_world`, whose
  unbroken build succeeds: `test_course_eval_builds.py`), with the files at C17 (a)'s places and
  in C17 (b)-(d)'s formats: `InvalidOutline` (C10, C17 (c)), `InvalidLibrary` (C17 (b)),
  `InvalidLessonFile` for a load error (C17 (d)), a cycle among written lesson files (C11) and a
  library lesson naming a topic lesson (C12), each before any job, request, row or file; and
  C15's `InvalidLessonFile` raised after planning (a failed job, the plan requests recorded, no
  lesson request, nothing of the course stored, no file).

**Why the partial-world cases accept a set of errors.** `contract_v1` fixes the precedence of
one error only: `ReservedTopicSlug` is raised first (C16); C15's `InvalidLessonFile` is raised
after planning. The order among the other CC2 / C10 errors is undeclared. A partial world has
no concept library file, and a missing library may "fail validation" (`InvalidLibrary`); with
no landscape there is no map paper either. Each such case therefore accepts its planted error
plus exactly the other errors whose condition also holds, and says which. A broken-input case
breaks one thing only, so it accepts exactly one error. CS16's other halves (no job, request,
row or file) are checked in full in both groups.

Not built: an outline key of a valid form that names no library concept (C10 fixes the form
only; whether that is an error is undeclared), and an outline key with no lesson file in a
build with no client (undeclared: `docs/EVALUATION.md`, observations).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml
from eval import course_builds as B
from eval.course_encoder import (
    ConceptEntry,
    hash_embedder,
    library_path,
    outline_path,
    plan_reply,
)
from eval.course_providers import (
    CourseRequestLog,
    ScriptedOrRefusing,
    logging_factory,
    refusing_factory,
    scripted_or_refusing_factory,
)
from eval.course_snapshot import db_state, tree_state
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.config import Settings
from app.storage.models import (
    Landscape,
    LandscapePaper,
    LandscapeStatus,
    Paper,
    PaperRole,
    Topic,
)
from tests.course_eval_build_world import (
    SLUG,
    BuildWorld,
    build_world,
    intro_blocks,
    library_lesson,
)

NOW = datetime(2026, 12, 8, tzinfo=UTC)


class NoEmbedder:
    """Fails loudly if a not-ready build reaches the embedder."""

    def encode(self, texts: Any, is_query: bool = False) -> np.ndarray:
        raise AssertionError("a not-ready build must not embed anything")


def _settings(engine: Engine, data_dir: Path) -> Settings:
    return Settings(database_url=str(engine.url), data_dir=data_dir)


@pytest.mark.parametrize("with_client", [False, True])
@pytest.mark.parametrize("topic_exists", [False, True])
def test_reserved_slug_library_is_refused_first(
    db_engine: Engine, tmp_path: Path, with_client: bool, topic_exists: bool
) -> None:
    data = tmp_path / "data"
    data.mkdir()
    with Session(db_engine) as session:
        if topic_exists:
            session.add(Topic(slug="library", raw_query="library"))
            session.commit()
        before, files_before = db_state(session), tree_state(data)
        outcome = B.run_build(
            B.bind_stage(),
            "library",
            session,
            settings=_settings(db_engine, data),
            client_factory=refusing_factory() if with_client else None,
            embedder=NoEmbedder(),
            now=NOW,
        )
        result = B.cs16_not_ready(
            B.NotReadyCase("reserved slug", frozenset({"ReservedTopicSlug"})),
            outcome,
            before,
            db_state(session),
            files_before,
            tree_state(data),
        )
    assert result.passed, (result.failures, outcome.error)


def test_topic_with_nothing_to_build_from_raises_a_declared_error_and_writes_nothing(
    db_engine: Engine, tmp_path: Path
) -> None:
    """No landscape, no client, no files at all. Five declared conditions hold at once (no
    landscape; no outline and no client; no library; hence no map paper; no reference list,
    if a missing file "fails to load"), and their precedence is undeclared, so the exact error
    is not determinable; the set is kept and CS16's no-write halves are checked."""
    data = tmp_path / "data"
    data.mkdir()
    applicable = frozenset(
        {"NoLandscape", "NoOutline", "InvalidLibrary", "NoCoursePapers", "InvalidReferenceList"}
    )
    with Session(db_engine) as session:
        session.add(Topic(slug="retrieval-qa", raw_query="retrieval qa"))
        session.commit()
        before, files_before = db_state(session), tree_state(data)
        outcome = B.run_build(
            B.bind_stage(),
            "retrieval-qa",
            session,
            settings=_settings(db_engine, data),
            client_factory=None,
            embedder=NoEmbedder(),
            now=NOW,
        )
        result = B.cs16_not_ready(
            B.NotReadyCase("nothing to build from", applicable),
            outcome,
            before,
            db_state(session),
            files_before,
            tree_state(data),
        )
    assert result.passed, (result.failures, outcome.error)


VALID_REFERENCES = "arxiv: []\n"  # C10's shape with no entry: valid, allow-lists nothing


def _topic_with_landscape(session: Session, *, abstract: str, landscape: bool = True) -> None:
    topic = Topic(slug="retrieval-qa", raw_query="retrieval qa")
    session.add(topic)
    session.add(Paper(id="2001.00001", title="Dense Retrieval", abstract=abstract, title_norm="d"))
    session.flush()
    if landscape:
        row = Landscape(
            topic_id=topic.id, version=1, status=LandscapeStatus.COMPLETE, is_current=True
        )
        session.add(row)
        session.flush()
        session.add(
            LandscapePaper(
                landscape_id=row.id,
                paper_id="2001.00001",
                rank=1,
                final_score=1.0,
                role=PaperRole.CORE,
            )
        )
    session.commit()


def _case(
    db_engine: Engine,
    tmp_path: Path,
    name: str,
    expected: frozenset[str],
    *,
    abstract: str = "Dense retrievers map questions to vectors.",
    landscape: bool = True,
    references: str | None = VALID_REFERENCES,
    with_client: bool = True,
) -> None:
    data = tmp_path / "data"
    data.mkdir()
    if references is not None:
        (data / "reference_sources.yaml").write_text(references, encoding="utf-8")
    with Session(db_engine) as session:
        _topic_with_landscape(session, abstract=abstract, landscape=landscape)
        before, files_before = db_state(session), tree_state(data)
        outcome = B.run_build(
            B.bind_stage(),
            "retrieval-qa",
            session,
            settings=_settings(db_engine, data),
            client_factory=refusing_factory() if with_client else None,
            embedder=NoEmbedder(),
            now=NOW,
        )
        result = B.cs16_not_ready(
            B.NotReadyCase(name, expected),
            outcome,
            before,
            db_state(session),
            files_before,
            tree_state(data),
        )
    assert result.passed, (result.failures, outcome.error)


def test_no_landscape(db_engine: Engine, tmp_path: Path) -> None:
    """Planted: no current complete landscape. Also holds: no library (InvalidLibrary, if a
    missing library fails validation) and, with no landscape, no map paper (NoCoursePapers)."""
    _case(
        db_engine,
        tmp_path,
        "no landscape",
        frozenset({"NoLandscape", "InvalidLibrary", "NoCoursePapers"}),
        landscape=False,
    )


def test_no_outline_and_no_client(db_engine: Engine, tmp_path: Path) -> None:
    """Planted: no outline file and no client. Also holds: no library (InvalidLibrary)."""
    _case(
        db_engine,
        tmp_path,
        "no outline",
        frozenset({"NoOutline", "InvalidLibrary"}),
        with_client=False,
    )


def test_no_course_papers(db_engine: Engine, tmp_path: Path) -> None:
    """Planted: the only map paper has an empty abstract and no passage (`papers.abstract` is
    NOT NULL, so empty is the stored form of "no abstract"). Also holds: no library."""
    _case(
        db_engine,
        tmp_path,
        "no course papers",
        frozenset({"NoCoursePapers", "InvalidLibrary"}),
        abstract="",
    )


@pytest.mark.parametrize(
    ("name", "references"),
    [
        ("unparsable reference list", "arxiv: [unclosed\n"),
        ("entry without arxiv_id", "arxiv:\n  - {reviewed: true}\n"),
        ("reviewed is not a boolean", "arxiv:\n  - {arxiv_id: '2001.00001', reviewed: maybe}\n"),
    ],
)
def test_invalid_reference_list(
    db_engine: Engine, tmp_path: Path, name: str, references: str
) -> None:
    """Planted: `data/reference_sources.yaml` breaks C10's shape (`{arxiv_id, reviewed,
    title?}`). Also holds: no library (InvalidLibrary)."""
    _case(
        db_engine,
        tmp_path,
        name,
        frozenset({"InvalidReferenceList", "InvalidLibrary"}),
        references=references,
    )


# ------------------------------------------------- one input broken in a ready world (C17)

TOPIC_KEY = f"{SLUG}/intro"
EMBEDDER = hash_embedder()


def _ready_settings(engine: Engine, data_dir: Path) -> Settings:
    # A build with a client prices its worst case in INR; nothing is spent here.
    return Settings(database_url=str(engine.url), data_dir=data_dir, usd_to_inr=85.0)


def _raw(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _broken_case(
    db_engine: Engine,
    tmp_path: Path,
    name: str,
    expected: str,
    plant: Callable[[BuildWorld], None],
    *,
    with_client: bool,
) -> B.BuildOutcome:
    """Build the ready world, break one input with `plant`, build once: the one expected
    error, and no job, request, row or file (CS16)."""
    log = CourseRequestLog()
    with Session(db_engine) as session:
        world = build_world(session, tmp_path)
        plant(world)
        before, files_before = db_state(session), tree_state(world.data_dir)
        outcome = B.run_build(
            B.bind_stage(),
            SLUG,
            session,
            settings=_ready_settings(db_engine, world.data_dir),
            client_factory=logging_factory(refusing_factory(), log) if with_client else None,
            embedder=EMBEDDER,
            now=NOW,
        )
        result = B.cs16_not_ready(
            B.NotReadyCase(name, frozenset({expected})),
            outcome,
            before,
            db_state(session),
            files_before,
            tree_state(world.data_dir),
        )
    assert result.passed, (result.failures, outcome.error)
    assert log.entries == [], log.as_dicts()
    return outcome


def _outline(world: BuildWorld, value: Any) -> None:
    _raw(outline_path(world.data_dir, SLUG), yaml.safe_dump(value, sort_keys=False))


def _good_parts(**more: list[str]) -> dict[str, list[str]]:
    return {"p02": ["library/retrieval"], "p04": [TOPIC_KEY], **more}


# C10 and C17 (c): each outline breaks one rule; the rest is the ready world's outline.
OUTLINE_CASES: dict[str, Callable[[BuildWorld], None]] = {
    "outline: unknown top-level field": lambda w: _outline(
        w, {"topic": SLUG, "parts": _good_parts(), "notes": "extra"}
    ),
    "outline: topic key with upper case and a space": lambda w: _outline(
        w, {"topic": SLUG, "parts": _good_parts(p05=[f"{SLUG}/Bad Key"])}
    ),
    "outline: key of another topic": lambda w: _outline(
        w, {"topic": SLUG, "parts": _good_parts(p05=["other-topic/intro"])}
    ),
    "outline: topic is not the topic's slug": lambda w: _outline(
        w, {"topic": "other-topic", "parts": _good_parts()}
    ),
    "outline: unknown part id": lambda w: _outline(
        w, {"topic": SLUG, "parts": _good_parts(p15=[f"{SLUG}/later"])}
    ),
    "outline: a key listed twice": lambda w: _outline(
        w, {"topic": SLUG, "parts": _good_parts(p05=[TOPIC_KEY])}
    ),
    "outline: unparsable YAML": lambda w: _raw(
        outline_path(w.data_dir, SLUG), "topic: [unclosed\n"
    ),
}


@pytest.mark.parametrize("with_client", [False, True])
@pytest.mark.parametrize("name", sorted(OUTLINE_CASES))
def test_invalid_outline(db_engine: Engine, tmp_path: Path, name: str, with_client: bool) -> None:
    _broken_case(
        db_engine, tmp_path, name, "InvalidOutline", OUTLINE_CASES[name], with_client=with_client
    )


@pytest.mark.parametrize("with_client", [False, True])
def test_invalid_outline_library_key_of_the_wrong_shape(
    db_engine: Engine, tmp_path: Path, with_client: bool
) -> None:
    """C10, C17 (c): `library/Bad Key` is not `library/<slug>`, so the outline is invalid.
    Kept apart from the topic-key cases so its result is reported on its own."""
    _broken_case(
        db_engine,
        tmp_path,
        "outline: library key with upper case and a space",
        "InvalidOutline",
        lambda w: _outline(w, {"topic": SLUG, "parts": _good_parts(p05=["library/Bad Key"])}),
        with_client=with_client,
    )


def _library(world: BuildWorld, entries: list[dict[str, Any]], **top: Any) -> None:
    _raw(
        library_path(world.data_dir),
        yaml.safe_dump({"concepts": entries, **top}, sort_keys=False),
    )


def _entry(
    slug: str, kind: str = "foundation", prerequisites: tuple[str, ...] = ()
) -> dict[str, Any]:
    return ConceptEntry(slug, slug.title(), kind, 1, prerequisites=prerequisites).as_dict()


# C17 (b): each library breaks one rule; `retrieval` (which the lesson files name) stays.
LIBRARY_CASES: dict[str, Callable[[BuildWorld], None]] = {
    "library: unknown kind": lambda w: _library(
        w, [_entry("retrieval"), _entry("ranking", kind="method")]
    ),
    "library: prerequisite cycle": lambda w: _library(
        w,
        [
            _entry("retrieval", prerequisites=("ranking",)),
            _entry("ranking", kind="technique", prerequisites=("retrieval",)),
        ],
    ),
    "library: self-loop": lambda w: _library(
        w, [_entry("retrieval"), _entry("ranking", prerequisites=("ranking",))]
    ),
    "library: prerequisite naming no entry": lambda w: _library(
        w, [_entry("retrieval"), _entry("ranking", prerequisites=("reranking",))]
    ),
    "library: unknown top-level key": lambda w: _library(w, [_entry("retrieval")], version=2),
    "library: unknown entry key": lambda w: _library(
        w, [{**_entry("retrieval"), "notes": "extra"}]
    ),
    "library: duplicate slug": lambda w: _library(w, [_entry("retrieval"), _entry("retrieval")]),
    "library: unparsable YAML": lambda w: _raw(library_path(w.data_dir), "concepts: [unclosed\n"),
}


@pytest.mark.parametrize("with_client", [False, True])
@pytest.mark.parametrize("name", sorted(LIBRARY_CASES))
def test_invalid_library(db_engine: Engine, tmp_path: Path, name: str, with_client: bool) -> None:
    _broken_case(
        db_engine, tmp_path, name, "InvalidLibrary", LIBRARY_CASES[name], with_client=with_client
    )


def _topic_lesson(world: BuildWorld, lesson_id: str, prerequisites: list[str]) -> str:
    key = f"{SLUG}/{lesson_id}"
    world.encoder.lesson_file(
        key,
        f"Lesson {lesson_id}",
        [
            {
                "id": "t1",
                "layer": "core",
                "label": "teaching",
                "kind": "prose",
                "sentences": [f"Lesson {lesson_id} explains one step."],
            }
        ],
        prerequisites=prerequisites,
    )
    return key


def _cycle(world: BuildWorld) -> None:
    """C11: two written topic lessons, each the other's prerequisite."""
    first = _topic_lesson(world, "first", [f"{SLUG}/second"])
    second = _topic_lesson(world, "second", [first])
    world.encoder.outline(SLUG, _good_parts(p05=[first, second]))


def _library_names_topic_lesson(world: BuildWorld) -> None:
    """C12: the library lesson names a topic lesson of the course (the topic lesson names no
    prerequisite, so no cycle is planted beside it)."""
    world.encoder.lesson_file(
        TOPIC_KEY,
        "How retrieval feeds an answer",
        intro_blocks(world),
        concept_ids=["retrieval"],
    )
    world.encoder.lesson_file(
        "library/retrieval",
        "Retrieval",
        library_lesson(),
        concept_ids=["retrieval"],
        prerequisites=[TOPIC_KEY],
    )


def _unknown_lesson_key(world: BuildWorld) -> None:
    """C17 (d): a load error (an unknown top-level key) in a topic lesson file."""
    world.encoder.lesson_file(
        TOPIC_KEY,
        "How retrieval feeds an answer",
        intro_blocks(world),
        concept_ids=["retrieval"],
        extra={"notes": "extra"},
    )


LESSON_CASES: dict[str, Callable[[BuildWorld], None]] = {
    "C11: cycle among written topic lesson files": _cycle,
    "C12: library lesson naming a topic lesson": _library_names_topic_lesson,
    "C17 (d): unknown key in a lesson file": _unknown_lesson_key,
}


@pytest.mark.parametrize("with_client", [False, True])
@pytest.mark.parametrize("name", sorted(LESSON_CASES))
def test_invalid_lesson_file_before_any_job(
    db_engine: Engine, tmp_path: Path, name: str, with_client: bool
) -> None:
    _broken_case(
        db_engine, tmp_path, name, "InvalidLessonFile", LESSON_CASES[name], with_client=with_client
    )


@pytest.mark.parametrize("prerequisite", [f"{SLUG}/missing", "library/ranking"])
def test_c15_unknown_prerequisite_after_planning(
    db_engine: Engine, tmp_path: Path, prerequisite: str
) -> None:
    """C15: no outline file, so the scripted `plan_v1` reply plans the course; the topic
    lesson file it places names a prerequisite that is neither a planned key nor a library
    slug. Expected: `InvalidLessonFile` after planning, one failed job, the plan requests
    recorded in the ledger and nothing else sent, nothing of the course stored, no file."""
    log = CourseRequestLog()
    with Session(db_engine) as session:
        world = build_world(session, tmp_path)
        outline_path(world.data_dir, SLUG).unlink()
        world.encoder.lesson_file(
            TOPIC_KEY,
            "How retrieval feeds an answer",
            intro_blocks(world),
            concept_ids=["retrieval"],
            prerequisites=[prerequisite],
        )
        plan = plan_reply(
            {
                "p02": [{"key": "library/retrieval", "title": "Retrieval"}],
                "p04": [
                    {
                        "key": TOPIC_KEY,
                        "title": "How retrieval feeds an answer",
                        "concept_ids": ["retrieval"],
                        "prerequisites": ["retrieval"],
                    }
                ],
            }
        )
        world.encoder.planner_reply(SLUG, plan, plan)  # the same plan for any retry
        provider = ScriptedOrRefusing(world.fixtures_dir)
        before, files_before = db_state(session), tree_state(world.data_dir)
        outcome = B.run_build(
            B.bind_stage(),
            SLUG,
            session,
            settings=_ready_settings(db_engine, world.data_dir),
            client_factory=logging_factory(scripted_or_refusing_factory(provider), log),
            embedder=EMBEDDER,
            now=NOW,
        )
        result = B.cs16_not_ready(
            B.NotReadyCase(
                "C15: unknown prerequisite after planning",
                frozenset({"InvalidLessonFile"}),
                post_planning=True,
            ),
            outcome,
            before,
            db_state(session),
            files_before,
            tree_state(world.data_dir),
            [e.purpose for e in log.entries],
        )
    # the plan was replayed (a refusal before planning sends nothing)
    assert provider.scripted, (provider.scripted, provider.refused, outcome.error, result.failures)
    assert result.passed, (result.failures, outcome.error, log.as_dicts())
