"""CS16 through the real CC1 entry (`build_course`, reached only by `eval.course_builds`), on the
evaluator's own fixtures: a fresh migrated database and a temporary file root. No model request,
no network.

Only the not-ready cases that need no undeclared input format are built here:
`ReservedTopicSlug` (C16), `NoLandscape`, `NoOutline`, `NoCoursePapers` and
`InvalidReferenceList` (C10's YAML shape, at the one declared path
`data/reference_sources.yaml` under `data_dir`).

**Why most cases accept a set of errors.** `contract_v1` fixes the precedence of one error only:
`ReservedTopicSlug` is raised first (C16); C15's `InvalidLessonFile` is raised after planning.
The order among the other CC2 / C10 errors is undeclared. And every case here has no concept
library, whose path and format are undeclared (C17 (b), (e)), so `InvalidLibrary` may also
apply ("fails validation") if the stage treats a missing library as invalid. Each case therefore
accepts its planted error plus exactly the other errors whose condition also holds, and says
which; CS16's other halves (no job, request, row or file) are checked in full.

Not built: `InvalidOutline` (the outline file's path is undeclared: C17 (e); its key grammar is
declared in C10 but cannot be planted without the path) and `InvalidLessonFile` (lesson-file
format undeclared: C17 (b)).
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from eval import course_builds as B
from eval.course_providers import refusing_factory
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
