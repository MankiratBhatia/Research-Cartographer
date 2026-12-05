"""R3.2 step B0: the course stage on a migrated database, and `GET /api/landscapes/{slug}/course`.

A small world: topic `rag` with a completed job whose search pool holds five papers (one
with no abstract, one that is not stored), a related topic `dense-retrieval` with its own
pool, a current complete landscape over two of the papers with one theme, and a tiny primer
written to a temporary primers folder. No model, no network.
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.learn.primer import PrimerError
from app.learn.sentences import INDEX_VERSION
from app.main import create_app
from app.ml.embedder import Embedder
from app.pipeline.course import CourseError, build_topic_course, load_course
from app.storage.models import (
    AliasSource,
    Concept,
    ConceptAlias,
    ConceptKind,
    Course,
    EvidenceSentence,
    Job,
    JobStage,
    JobStatus,
    Landscape,
    LandscapePaper,
    LandscapeStatus,
    Paper,
    PaperEmbedding,
    PaperRole,
    Theme,
    Topic,
)
from app.storage.repositories import CourseRepository

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
ABSTRACTS = {
    "2401.00001": (
        "Retrieval-augmented generation is a framework that grounds a language model in "
        "retrieved passages. We encode each passage and retrieve the closest ones for the "
        "question. However, a dense retriever struggles with rare entity names in practice."
    ),
    "2401.00002": (
        "Retrieval-augmented generation is a method that adds documents to the prompt before "
        "answering. Our reranker improves exact match by 4.2 points on two benchmarks."
    ),
    "2401.00003": (
        "We encode retrieval-augmented generation pipelines as graphs of reusable steps. "
        "A reranker is a model that reorders the retrieved passages for the generator."
    ),
    "2401.00004": "",
    "2402.00001": (
        "Dense retrieval is a technique that maps queries and passages into one vector space. "
        "A reranker is a model that scores each passage against the question again."
    ),
}
PRIMER: dict[str, Any] = {
    "slug": "rag",
    "title": "RAG for testing",
    "version": 1,
    "reviewed": False,
    "ai_drafted": True,
    "related_topics": ["dense-retrieval", "not-stored-topic"],
    "lessons": [
        {
            "id": "what",
            "title": "What RAG is",
            "short": "The idea",
            "terms": ["retrieval-augmented generation"],
            "background": {"beginner": [{"kind": "general", "text": "Look things up first."}]},
            "check": {"question": "Q?", "options": ["yes", "no"], "answer": 0, "why": "Yes."},
        },
        {"id": "next", "title": "Next", "short": "Later", "needs": ["what"], "terms": ["hnsw"]},
    ],
}


def settings_for(engine: Engine, tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=engine.url.render_as_string(hide_password=False),
        usd_to_inr=80.0,
        data_dir=tmp_path / "data",
        primers_dir=tmp_path / "primers",
    )


def write_primer(tmp_path: Path, raw: dict[str, Any] = PRIMER) -> None:
    folder = tmp_path / "primers"
    folder.mkdir(exist_ok=True)
    (folder / "rag.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")


def seed(session: Session, *, landscape: bool = True) -> None:
    rag = Topic(slug="rag", raw_query="RAG", expanded_queries=["rag"])
    dense = Topic(slug="dense-retrieval", raw_query="dense retrieval", expanded_queries=["dr"])
    session.add_all([rag, dense])
    session.flush()
    for pid, abstract in ABSTRACTS.items():
        session.add(
            Paper(
                id=pid,
                title=f"Title {pid}",
                abstract=abstract,
                categories=[],
                title_norm=f"title {pid}",
                published_at=datetime(2024, 1, 1, tzinfo=UTC),
            )
        )
    pools = {
        rag.id: ["2401.00001", "2401.00002", "2401.00003", "2401.00004", "2401.09999"],
        dense.id: ["2402.00001", "2401.00001"],
    }
    for topic_id, pool in pools.items():
        session.add(
            Job(
                topic_id=topic_id,
                status=JobStatus.COMPLETE,
                stage=JobStage.DONE,
                started_at=datetime(2026, 11, 1, tzinfo=UTC),
                finished_at=datetime(2026, 11, 1, 1, tzinfo=UTC),
                checkpoint={"search": {"paper_ids": pool}},
            )
        )
    session.flush()
    if landscape:
        concept = Concept(
            canonical_label="Reranker", label_norm="reranker", kind=ConceptKind.TECHNIQUE
        )
        session.add(concept)
        session.flush()
        row = Landscape(
            topic_id=rag.id,
            version=1,
            status=LandscapeStatus.COMPLETE,
            is_current=True,
            generated_at=NOW,
        )
        session.add(row)
        session.flush()
        theme = Theme(
            landscape_id=row.id,
            rank=1,
            title="t",
            description="d",
            paper_ids=["2401.00001", "2401.00002"],
            concept_ids=[concept.id],
        )
        session.add(theme)
        session.flush()
        for rank, pid in enumerate(["2401.00001", "2401.00002"], start=1):
            session.add(
                LandscapePaper(
                    landscape_id=row.id,
                    paper_id=pid,
                    theme_id=theme.id,
                    rank=rank,
                    final_score=1.0,
                    score_breakdown={},
                    role=PaperRole.CORE,
                )
            )
    session.commit()


@pytest.fixture
def world(db_session: Session, tmp_path: Path) -> Session:
    seed(db_session)
    write_primer(tmp_path)
    return db_session


def run(session: Session, engine: Engine, tmp_path: Path, **kwargs: Any) -> Any:
    return build_topic_course(
        "RAG", session, settings=settings_for(engine, tmp_path), now=NOW, **kwargs
    )


def count(session: Session, model: type) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


# ------------------------------------------------------------------------- the stage
def test_a_course_is_built_over_the_pool_and_related_topics(
    world: Session, db_engine: Engine, tmp_path: Path
) -> None:
    report = run(world, db_engine, tmp_path)

    assert not report.reused and report.version == 1
    assert report.scope_topics == ["rag", "dense-retrieval"]
    assert report.missing_topics == ["not-stored-topic"]
    # The pool's 5 ids and dense-retrieval's new one; 2401.09999 is not stored and
    # 2401.00004 has no abstract.
    assert report.papers_in_scope == 6 and report.papers_with_abstract == 4
    assert report.papers_indexed == 4
    doc = load_course(world, "rag")
    assert doc is not None and doc.version == 1 and doc.topic == "RAG"
    what = doc.lessons[0]
    beginner = {e.paper_id: e for e in what.levels[0].evidence}
    assert set(beginner) == {"2401.00001", "2401.00002"}
    assert beginner["2401.00001"].on_map and beginner["2401.00002"].on_map
    for e in beginner.values():
        assert ABSTRACTS[e.paper_id][e.char_start : e.char_end] == e.text
    assert doc.lessons[1].levels[0].gap  # nothing mentions HNSW
    assert [(c.label, c.papers) for c in doc.concepts] == [("Reranker", 3)]
    reranker = {e.paper_id: e.on_map for e in doc.concepts[0].evidence}
    assert reranker == {"2401.00002": True, "2401.00003": False, "2402.00001": False}
    out = tmp_path / "data" / "out" / "rag.course.json"
    assert report.out_path == out
    assert json.loads(out.read_text(encoding="utf-8")) == doc.model_dump(mode="json")


def test_sentences_are_stored_with_offsets_hash_and_version(
    world: Session, db_engine: Engine, tmp_path: Path
) -> None:
    run(world, db_engine, tmp_path)

    rows = list(world.scalars(select(EvidenceSentence)))
    assert {r.paper_id for r in rows} == {"2401.00001", "2401.00002", "2401.00003", "2402.00001"}
    for r in rows:
        assert ABSTRACTS[r.paper_id][r.char_start : r.char_end] == r.text
        assert r.index_version == INDEX_VERSION


def test_an_unchanged_rerun_reuses_the_course_and_stores_nothing(
    world: Session, db_engine: Engine, tmp_path: Path
) -> None:
    run(world, db_engine, tmp_path)
    sentences = count(world, EvidenceSentence)

    again = run(world, db_engine, tmp_path)

    assert again.reused and again.version == 1 and again.papers_indexed == 0
    assert again.out_path is None
    assert count(world, Course) == 1 and count(world, EvidenceSentence) == sentences


def test_force_stores_a_new_current_version(
    world: Session, db_engine: Engine, tmp_path: Path
) -> None:
    run(world, db_engine, tmp_path)
    forced = run(world, db_engine, tmp_path, force=True)

    assert not forced.reused and forced.version == 2
    courses = list(world.scalars(select(Course).order_by(Course.version)))
    assert [(c.version, c.is_current) for c in courses] == [(1, False), (2, True)]


def test_a_changed_abstract_is_indexed_again_and_rebuilds(
    world: Session, db_engine: Engine, tmp_path: Path
) -> None:
    run(world, db_engine, tmp_path)
    changed = "HNSW is a method that builds a layered graph for vector search."
    world.execute(update(Paper).where(Paper.id == "2401.00003").values(abstract=changed))
    world.commit()

    report = run(world, db_engine, tmp_path)

    assert not report.reused and report.version == 2 and report.papers_indexed == 1
    texts = list(
        world.scalars(
            select(EvidenceSentence.text).where(EvidenceSentence.paper_id == "2401.00003")
        )
    )
    assert texts == [changed]
    doc = load_course(world, "rag")
    assert doc is not None
    assert [e.paper_id for e in doc.lessons[1].levels[0].evidence] == ["2401.00003"]


def test_a_changed_primer_rebuilds(world: Session, db_engine: Engine, tmp_path: Path) -> None:
    run(world, db_engine, tmp_path)
    write_primer(tmp_path, {**PRIMER, "title": "RAG, revised"})

    report = run(world, db_engine, tmp_path)

    assert not report.reused and report.version == 2
    doc = load_course(world, "rag")
    assert doc is not None and doc.title == "RAG, revised"


def _new_landscape(session: Session) -> None:
    old = session.scalars(select(Landscape)).one()
    old.is_current = False
    session.flush()
    session.add(
        Landscape(
            topic_id=old.topic_id,
            version=2,
            status=LandscapeStatus.COMPLETE,
            is_current=True,
            generated_at=NOW,
        )
    )


def _rename_concept(session: Session) -> None:
    session.execute(update(Concept).values(canonical_label="Re-ranker model"))


def _alias_concept(session: Session) -> None:
    concept = session.scalars(select(Concept)).one()
    session.add(
        ConceptAlias(alias_norm="cross-encoder", concept_id=concept.id, source=AliasSource.MANUAL)
    )


def _new_related_pool(session: Session) -> None:
    dense = session.scalars(select(Topic).where(Topic.slug == "dense-retrieval")).one()
    session.add(
        Job(
            topic_id=dense.id,
            status=JobStatus.COMPLETE,
            stage=JobStage.DONE,
            started_at=datetime(2026, 11, 2, tzinfo=UTC),
            finished_at=datetime(2026, 11, 2, 1, tzinfo=UTC),
            checkpoint={"search": {"paper_ids": ["2402.00001", "2402.00002"]}},
        )
    )


def _retitle_paper(session: Session) -> None:
    session.execute(update(Paper).where(Paper.id == "2401.00002").values(title="A new title"))


def _drop_pool_id(session: Session) -> None:
    job = session.scalars(
        select(Job).join(Topic, Topic.id == Job.topic_id).where(Topic.slug == "rag")
    ).one()
    job.checkpoint = {"search": {"paper_ids": ["2401.00001", "2401.00002", "2401.00003"]}}


@pytest.mark.parametrize(
    "change",
    [
        _new_landscape,
        _rename_concept,
        _alias_concept,
        _new_related_pool,
        _retitle_paper,
        _drop_pool_id,
    ],
)
def test_every_shown_input_is_in_the_rerun_key(
    world: Session, db_engine: Engine, tmp_path: Path, change: Any
) -> None:
    first = run(world, db_engine, tmp_path)
    change(world)
    world.commit()

    report = run(world, db_engine, tmp_path)

    assert not first.reused and not report.reused and report.version == 2


def test_a_new_index_version_reindexes_every_abstract_and_rebuilds(
    world: Session, db_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run(world, db_engine, tmp_path)
    monkeypatch.setattr("app.pipeline.course.INDEX_VERSION", "split_v9/roles_v9")

    report = run(world, db_engine, tmp_path)

    assert not report.reused and report.papers_indexed == 4
    versions = set(world.scalars(select(EvidenceSentence.index_version)))
    assert versions == {"split_v9/roles_v9"}


def test_a_current_course_of_an_older_shape_is_rebuilt_not_reused(
    world: Session, db_engine: Engine, tmp_path: Path
) -> None:
    run(world, db_engine, tmp_path)
    world.execute(update(Course).values(document={"slug": "rag", "stale_field_xyz": "old"}))
    world.commit()

    report = run(world, db_engine, tmp_path)

    assert not report.reused and report.version == 2
    assert load_course(world, "rag") is not None


def test_a_stored_row_that_does_not_reload_to_the_course_built_stores_nothing(
    world: Session, db_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_create = CourseRepository.create

    def tampered(self: CourseRepository, **kwargs: Any) -> Course:
        kwargs["document"] = {**kwargs["document"], "title": "tampered"}
        return real_create(self, **kwargs)

    monkeypatch.setattr(CourseRepository, "create", tampered)
    with pytest.raises(RuntimeError, match="does not reload"):
        run(world, db_engine, tmp_path)

    assert count(world, Course) == 0 and count(world, EvidenceSentence) == 0
    assert not (tmp_path / "data" / "out").exists()


def test_only_one_course_per_topic_can_be_current(
    world: Session, db_engine: Engine, tmp_path: Path
) -> None:
    run(world, db_engine, tmp_path)
    topic_id = world.scalar(select(Topic.id).where(Topic.slug == "rag"))
    current = CourseRepository(world).current_for_topic(int(topic_id or 0))
    assert current is not None
    world.add(
        Course(
            topic_id=current.topic_id,
            version=9,
            is_current=True,
            primer_sha256="x",
            primer_reviewed=False,
            inputs={},
            document={},
            built_at=NOW,
        )
    )
    with pytest.raises(IntegrityError):
        world.flush()
    world.rollback()


@pytest.mark.parametrize(
    ("setup", "error", "message"),
    [
        ("no_topic", CourseError, "has not been ingested"),
        ("no_primer", PrimerError, "no primer for topic 'rag'"),
        ("no_landscape", CourseError, "no current landscape"),
        ("no_pool", CourseError, "no stored search pool"),
    ],
)
def test_missing_inputs_fail_before_anything_is_written(
    db_session: Session, db_engine: Engine, tmp_path: Path, setup: str, error: type, message: str
) -> None:
    if setup != "no_topic":
        seed(db_session, landscape=setup != "no_landscape")
    if setup == "no_pool":
        _drop_pool_id(db_session)
        db_session.execute(update(Job).values(checkpoint={}))
        db_session.commit()
    if setup != "no_primer":
        write_primer(tmp_path)

    with pytest.raises(error, match=message):
        run(db_session, db_engine, tmp_path)

    assert count(db_session, EvidenceSentence) == 0 and count(db_session, Course) == 0
    assert not (tmp_path / "data" / "out").exists()


def test_a_failure_after_indexing_rolls_everything_back(
    world: Session, db_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("selection failed")

    monkeypatch.setattr("app.pipeline.course.build_course", boom)
    with pytest.raises(RuntimeError, match="selection failed"):
        run(world, db_engine, tmp_path)

    assert count(world, EvidenceSentence) == 0 and count(world, Course) == 0


# ---------------------------------------------------------------------- the endpoint
@pytest.fixture
def api(db_engine: Engine, tmp_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app(settings_for(db_engine, tmp_path))) as client:
        yield client


def assert_problem(response: Any, status: int, code: str) -> None:
    assert response.status_code == status, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == code


def test_the_course_endpoint_returns_the_stored_document(
    world: Session, db_engine: Engine, tmp_path: Path, api: TestClient
) -> None:
    run(world, db_engine, tmp_path)

    response = api.get("/api/landscapes/rag/course")

    assert response.status_code == 200
    assert response.json() == load_course(world, "rag").model_dump(mode="json")  # type: ignore[union-attr]


def test_a_topic_without_a_course_is_a_typed_404(world: Session, api: TestClient) -> None:
    assert_problem(api.get("/api/landscapes/rag/course"), 404, "COURSE_NOT_FOUND")
    assert_problem(api.get("/api/landscapes/nothing-here/course"), 404, "COURSE_NOT_FOUND")


def test_a_course_stored_in_an_older_shape_is_a_typed_410(
    world: Session, db_engine: Engine, tmp_path: Path, api: TestClient
) -> None:
    run(world, db_engine, tmp_path)
    world.execute(update(Course).values(document={"slug": "rag", "stale_field_xyz": "old"}))
    world.commit()

    response = api.get("/api/landscapes/rag/course")

    assert_problem(response, 410, "COURSE_UNAVAILABLE")
    assert "stale_field_xyz" not in response.text  # never echoes the stored body or the error


# ------------------------------------------------------------------------- try it (L1)
class HashBackend:
    """Deterministic pseudo-vectors from the text, so tests never load a model."""

    dim = 8

    def __init__(self) -> None:
        self.encoded: list[str] = []

    def encode(self, texts: list[str], batch_size: int) -> np.ndarray:
        self.encoded.extend(texts)
        rows = [
            np.random.default_rng(
                int.from_bytes(hashlib.sha256(t.encode()).digest()[:8], "big")
            ).standard_normal(self.dim)
            for t in texts
        ]
        return np.asarray(rows, dtype=np.float32)

    def count_truncated(self, texts: list[str]) -> int:
        return 0


def with_try(queries: list[str]) -> dict[str, Any]:
    raw = copy.deepcopy(PRIMER)
    raw["lessons"][0]["try_queries"] = queries
    raw["lessons"][0]["idea"] = "Look it up, then answer."
    raw["lessons"][0]["explain"] = {"beginner": ["First find, then write."]}
    raw["lessons"][0]["models"] = ["rank-fusion"]
    raw["lessons"][0]["diagram"] = {
        "description": "A question goes to a retriever and then to the model.",
        "columns": [[{"title": "Question"}], [{"title": "Retriever", "tone": "first"}]],
    }
    return raw


def test_try_queries_are_run_over_the_course_papers_with_cached_vectors(
    db_session: Session, db_engine: Engine, tmp_path: Path
) -> None:
    seed(db_session)
    write_primer(tmp_path, with_try(["reranker", "dense retrieval"]))
    backend = HashBackend()
    report = run(
        db_session, db_engine, tmp_path, embedder=Embedder("toy-embedder", backend=backend)
    )
    doc = load_course(db_session, "rag")
    assert doc is not None and not report.reused
    lesson = doc.lessons[0]
    assert lesson.try_it is not None
    assert [q.query for q in lesson.try_it.queries] == ["reranker", "dense retrieval"]
    # The papers searched are the course's papers with an abstract (2401.00004 has none).
    assert lesson.try_it.papers == 4
    assert lesson.try_it.embedding_model == "toy-embedder"
    keyword = [h.paper_id for h in lesson.try_it.queries[0].keyword]
    assert set(keyword[:3]) == {"2401.00002", "2401.00003", "2402.00001"}  # the reranker papers
    assert all(len(q.both) == 4 for q in lesson.try_it.queries)  # fewer papers than the top 5
    # The new fields are carried; a lesson without queries has none.
    assert lesson.idea == "Look it up, then answer."
    assert lesson.levels[0].explain == ["First find, then write."]
    assert lesson.models == ["rank-fusion"]
    assert lesson.diagram is not None and lesson.diagram.columns[1][0].tone == "first"
    assert doc.lessons[1].try_it is None and doc.lessons[1].levels[0].explain == []
    row = CourseRepository(db_session).current_for_topic(1)
    assert row is not None and row.inputs["try"] == {
        "version": "try_v1",
        "embedding_model": "toy-embedder",
        "top": 5,
        "rrf_k": 60,
        "bm25_k1": 1.5,
        "bm25_b": 0.75,
    }
    # Paper vectors went into the cache, so the next build embeds only the questions.
    assert count(db_session, PaperEmbedding) == 4
    backend.encoded.clear()
    run(
        db_session,
        db_engine,
        tmp_path,
        embedder=Embedder("toy-embedder", backend=backend),
        force=True,
    )
    assert backend.encoded == ["reranker", "dense retrieval"]


def test_an_unchanged_course_with_queries_is_reused_without_embedding(
    db_session: Session, db_engine: Engine, tmp_path: Path
) -> None:
    seed(db_session)
    write_primer(tmp_path, with_try(["reranker"]))
    run(db_session, db_engine, tmp_path, embedder=Embedder("toy-embedder", backend=HashBackend()))
    backend = HashBackend()
    again = run(db_session, db_engine, tmp_path, embedder=Embedder("toy-embedder", backend=backend))
    assert again.reused and backend.encoded == []


def test_another_embedding_model_rebuilds_the_course(
    db_session: Session, db_engine: Engine, tmp_path: Path
) -> None:
    seed(db_session)
    write_primer(tmp_path, with_try(["reranker"]))
    run(db_session, db_engine, tmp_path, embedder=Embedder("toy-embedder", backend=HashBackend()))
    other = run(
        db_session, db_engine, tmp_path, embedder=Embedder("other-embedder", backend=HashBackend())
    )
    assert not other.reused and other.version == 2


def test_a_course_without_queries_never_needs_an_embedder(
    world: Session, db_engine: Engine, tmp_path: Path
) -> None:
    run(world, db_engine, tmp_path)  # no embedder passed, none created
    row = CourseRepository(world).current_for_topic(1)
    assert row is not None and row.inputs["try"] is None
    assert count(world, PaperEmbedding) == 0


class LoggingBackend(HashBackend):
    """Records each encode in a shared log, so its order against the session's flushes shows."""

    def __init__(self, log: list[str]) -> None:
        super().__init__()
        self.log = log

    def encode(self, texts: list[str], batch_size: int) -> np.ndarray:
        self.log.append("encode")
        return super().encode(texts, batch_size)


def test_the_embedder_finishes_before_the_build_writes_anything(
    db_session: Session, db_engine: Engine, tmp_path: Path
) -> None:
    seed(db_session)
    write_primer(tmp_path, with_try(["reranker", "dense retrieval"]))
    log: list[str] = []
    event.listen(db_session, "after_flush", lambda *_: log.append("flush"))
    run(
        db_session,
        db_engine,
        tmp_path,
        embedder=Embedder("toy-embedder", backend=LoggingBackend(log)),
    )
    # SQLite has one writer: the slow model work must not run while this build holds the lock.
    assert "encode" in log and "flush" in log
    assert log.index("flush") > max(i for i, e in enumerate(log) if e == "encode")


class MissingModel(HashBackend):
    def encode(self, texts: list[str], batch_size: int) -> np.ndarray:
        raise OSError("model files are not cached and the hub is offline")


def test_a_model_that_cannot_be_loaded_is_a_course_error_and_stores_nothing(
    db_session: Session, db_engine: Engine, tmp_path: Path
) -> None:
    seed(db_session)
    write_primer(tmp_path, with_try(["reranker"]))
    with pytest.raises(CourseError, match="could not be loaded"):
        run(
            db_session,
            db_engine,
            tmp_path,
            embedder=Embedder("toy-embedder", backend=MissingModel()),
        )
    assert load_course(db_session, "rag") is None
    assert count(db_session, PaperEmbedding) == 0


@pytest.mark.parametrize(
    ("name", "value"),
    [("TRY_VERSION", "try_v2"), ("TOP", 3), ("RRF_K", 10), ("BM25_K1", 1.2), ("BM25_B", 0.5)],
)
def test_a_changed_try_it_setting_rebuilds_the_course(
    db_session: Session,
    db_engine: Engine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    value: object,
) -> None:
    seed(db_session)
    write_primer(tmp_path, with_try(["reranker"]))
    run(db_session, db_engine, tmp_path, embedder=Embedder("toy-embedder", backend=HashBackend()))
    monkeypatch.setattr(f"app.learn.tryit.{name}", value)
    again = run(
        db_session, db_engine, tmp_path, embedder=Embedder("toy-embedder", backend=HashBackend())
    )
    assert not again.reused and again.version == 2
