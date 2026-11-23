"""Importing extracted topics from a recorded run (`app.pipeline.import_recorded`).

The source is a real temporary database built by the real stages, then downgraded to
revision 0004 (the schema of the Phase 4 runs such as `pilot-3`); the target is a fresh
migrated database. Nothing touches the network or a model.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from app.llm.pricing import OFFLINE_PREFIX
from app.pipeline import import_recorded as module
from app.pipeline.import_recorded import (
    RecordedImportError,
    check_source,
    file_sha256,
    import_recorded_topics,
)
from app.pipeline.seed_offline import recorded_rank_clock, seed_offline_landscape
from app.storage.db import make_engine
from app.storage.models import (
    Author,
    EvidenceSpan,
    Insight,
    Job,
    LLMCall,
    Paper,
    PaperEmbedding,
    Topic,
)
from app.storage.repositories import JobRepository, TopicRepository
from tests.test_pipeline_landscape import MODEL, POOL, embedder, settings
from tests.test_seed_offline import CLOCK, old_world

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"


def migrate(url: str, revision: str) -> None:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, revision)


def downgrade(url: str, revision: str) -> None:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", url)
    command.downgrade(cfg, revision)


@pytest.fixture
async def source(tmp_path: Path) -> Path:
    """A recorded run: `rag` extracted (old rank checkpoint, ranked at CLOCK), at 0004."""
    path = tmp_path / "run" / "eval.db"
    path.parent.mkdir()
    url = f"sqlite:///{path}"
    migrate(url, "head")
    engine = make_engine(url)
    with Session(engine) as session:
        await old_world(session, tmp_path / "run")
    engine.dispose()
    downgrade(url, "0004")
    return path


def counts(engine: Engine) -> dict[str, int]:
    with Session(engine) as session:
        return {
            model.__tablename__: int(session.scalar(select(func.count()).select_from(model)) or 0)
            for model in (Topic, Paper, Author, Insight, EvidenceSpan, PaperEmbedding, Job, LLMCall)
        }


def test_check_source_refuses_held_out_phase6_missing_and_self(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, db_engine: Engine
) -> None:
    held_out = tmp_path / "runs" / "test-1" / "eval.db"
    held_out.parent.mkdir(parents=True)
    held_out.write_bytes(b"")
    with pytest.raises(RecordedImportError, match="held-out"):
        check_source(held_out, None)
    phase6 = tmp_path / "phase6"
    (phase6 / "dev").mkdir(parents=True)
    (phase6 / "dev" / "prepared.db").write_bytes(b"")
    monkeypatch.setattr(module, "PHASE6_ROOT", phase6)
    with pytest.raises(RecordedImportError, match="Phase 6"):
        check_source(phase6 / "dev" / "prepared.db", None)
    with pytest.raises(RecordedImportError, match="no database file"):
        check_source(tmp_path / "absent.db", None)
    target = Path(str(db_engine.url.database))
    with pytest.raises(RecordedImportError, match="is the target"):
        check_source(target, target)


async def test_import_then_seed_builds_a_landscape_with_no_real_request(
    source: Path, db_engine: Engine, db_session: Session, tmp_path: Path
) -> None:
    digest = file_sha256(source)
    report = import_recorded_topics(source, db_session)
    assert file_sha256(source) == digest  # read-only

    [topic] = report.topics
    assert topic.slug == "rag" and topic.papers == len(POOL)
    assert topic.insights == len(POOL) and topic.ranked_at == CLOCK
    after = counts(db_engine)
    assert after["papers"] == len(POOL) and after["insights"] == len(POOL)
    assert after["evidence_spans"] == topic.spans > 0
    assert after["llm_calls"] == 0  # no ledger row is copied

    db_session.expire_all()
    stored = TopicRepository(db_session).get_by_slug("rag")
    assert stored is not None
    extract = JobRepository(db_session).latest_complete(stored.id)
    assert extract is not None and extract.id == topic.extract_job_id
    assert recorded_rank_clock(db_session, extract) == CLOCK
    record = extract.checkpoint["import"]
    assert record["source_sha256"] == digest and record["source_job_id"]
    assert extract.checkpoint["search"]["topic_id"] == stored.id
    ids = extract.checkpoint["extract"]["insight_ids"]
    rows = db_session.scalars(select(Insight).where(Insight.id.in_(ids))).all()
    assert {r.paper_id for r in rows} == set(POOL) and {r.model for r in rows} == {MODEL}

    seeded = await seed_offline_landscape(
        "rag", db_session, settings=settings(tmp_path), embedder=embedder()
    )
    assert seeded.replayed and seeded.graph_built and not seeded.landscape.reused
    assert set(seeded.requests_by_model) == {f"{OFFLINE_PREFIX}{MODEL}"}
    assert all(theme.label_source == "fallback" for theme in seeded.landscape.dto.themes)


async def test_an_existing_topic_refuses_the_whole_import(
    source: Path, db_engine: Engine, db_session: Session
) -> None:
    TopicRepository(db_session).get_or_create("rag", "RAG", ["q"])
    db_session.commit()
    before = counts(db_engine)
    with pytest.raises(RecordedImportError, match="topics already in the target"):
        import_recorded_topics(source, db_session)
    assert counts(db_engine) == before


async def test_an_existing_paper_refuses_the_whole_import(
    source: Path, db_engine: Engine, db_session: Session
) -> None:
    from app.storage.repositories import PaperRepository
    from tests.factories import make_dto

    PaperRepository(db_session).upsert_many([make_dto(1)])  # 2401.00001, one of the pool
    db_session.commit()
    before = counts(db_engine)
    with pytest.raises(RecordedImportError, match="already in the target"):
        import_recorded_topics(source, db_session)
    assert counts(db_engine) == before


async def test_an_unknown_slug_is_refused(source: Path, db_session: Session) -> None:
    with pytest.raises(RecordedImportError, match="no extracted topic"):
        import_recorded_topics(source, db_session, slugs=["nothing-here"])


@pytest.fixture
def empty_source(tmp_path: Path) -> Iterator[Path]:
    path = tmp_path / "empty" / "eval.db"
    path.parent.mkdir()
    migrate(f"sqlite:///{path}", "0004")
    yield path


def test_a_source_without_extractions_is_refused(empty_source: Path, db_session: Session) -> None:
    with pytest.raises(RecordedImportError, match="no topic with a completed extraction"):
        import_recorded_topics(empty_source, db_session)


def test_imported_times_are_written_only_on_a_complete_job(db_session: Session) -> None:
    from datetime import UTC, datetime

    from app.storage.repositories import InvalidJobTransition

    topic, _ = TopicRepository(db_session).get_or_create("rag", "RAG", ["q"])
    jobs = JobRepository(db_session)
    job = jobs.create(topic.id)
    jobs.start(job)
    when = datetime(2026, 11, 11, 10, 0, tzinfo=UTC)
    with pytest.raises(InvalidJobTransition):
        jobs.record_imported_times(job, started_at=when, finished_at=when)
    jobs.complete(job)
    jobs.record_imported_times(job, started_at=when, finished_at=None)
    db_session.commit()
    db_session.expire_all()
    stored = db_session.get(Job, job.id)
    assert stored is not None and stored.lease_expires_at is None
    assert stored.started_at.replace(tzinfo=UTC) == when  # SQLite returns naive values
    assert stored.created_at.replace(tzinfo=UTC) == when
    assert stored.finished_at is not None
