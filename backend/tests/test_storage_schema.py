"""Schema tests: the migration, the models and IMPLEMENTATION_PLAN.md section 6.2 agree."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.storage.db import make_engine, resolve_database_url
from app.storage.models import (
    Author,
    Base,
    Concept,
    ConceptKind,
    EvidenceSource,
    EvidenceSpan,
    GraphEdge,
    Insight,
    InsightStatus,
    Job,
    JobStage,
    JobStatus,
    Landscape,
    LandscapePaper,
    LLMCall,
    LLMCallStatus,
    NodeType,
    Paper,
    PaperAuthor,
    PaperEmbedding,
    PaperRole,
    PaperType,
    Passage,
    PassageKind,
    Relation,
    Source,
    SourceKind,
    Theme,
    Topic,
    TopicFoundation,
)

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"

# Section 6.2 of the plan, column names only. Deviations are called out inline.
PLAN_COLUMNS: dict[str, set[str]] = {
    # Beyond plan 6.2: the learning layer's two tables (R3.2 step B0, migration 0006).
    "evidence_sentences": {
        "id",
        "paper_id",
        "idx",
        "text",
        "char_start",
        "char_end",
        "role",
        "source_hash",
        "index_version",
    },
    # Beyond plan 6.2: learning step A3's six tables (migration 0007).
    "sources": {
        "id",
        "kind",
        "paper_id",
        "url",
        "version_label",
        "licence",
        "title",
        "text",
        "sha256",
        "parser_version",
        "fetched_at",
    },
    "passages": {
        "id",
        "source_id",
        "idx",
        "section_path",
        "kind",
        "text",
        "char_start",
        "char_end",
    },
    "passage_embeddings": {"passage_id", "model", "dim", "vector", "text_hash", "created_at"},
    "paper_external": {
        "paper_id",
        "openalex_id",
        "cited_by_count",
        "arxiv_licence",
        "openalex_fetched_at",
        "licence_fetched_at",
    },
    "paper_references": {
        "id",
        "citing_paper_id",
        "cited_openalex_id",
        "cited_arxiv_id",
        "cited_doi",
        "cited_title",
        "cited_year",
    },
    "topic_foundations": {
        "id",
        "topic_id",
        "openalex_id",
        "paper_id",
        "title",
        "year",
        "cited_by_pool",
        "rank",
        "rule_version",
        "built_at",
    },
    "courses": {
        "id",
        "topic_id",
        "format",  # migration 0008: 1 = B0 concept course, 2 = A4 course
        "landscape_id",
        "version",
        "is_current",
        "primer_sha256",
        "primer_reviewed",
        "inputs",
        "document",
        "built_at",
    },
    "papers": {
        "id",
        "latest_version",
        "title",
        "abstract",
        "primary_category",
        "categories",
        "published_at",
        "updated_at_source",
        "pdf_url",
        "abs_url",
        "doi",
        "comment",
        "journal_ref",
        "citation_count",
        "citation_fetched_at",
        "title_norm",
        "created_at",
        "updated_at",
    },
    "authors": {"id", "name", "name_norm"},
    "paper_authors": {"paper_id", "author_id", "position"},
    "paper_embeddings": {"paper_id", "model", "dim", "vector", "text_hash", "created_at"},
    "topics": {
        "id",
        "slug",
        "raw_query",
        "expanded_queries",
        "first_seen_at",
        "last_built_at",
        "build_count",
    },
    "jobs": {
        "id",
        "topic_id",
        "status",
        "stage",
        "progress",
        "stage_detail",
        "error_type",
        "error_message",
        "checkpoint",
        "started_at",
        "finished_at",
        "cost_inr",
        "lease_expires_at",  # beyond the plan: heartbeat lease, migration 0002
        "created_at",  # beyond the plan: queue order, migration 0005
        "lease_owner",  # beyond the plan: worker fencing token, migration 0005
        "attempts",  # beyond the plan: resume attempts, migration 0005
    },
    "insights": {
        "id",
        "paper_id",
        "prompt_version",
        "model",
        "source_hash",  # beyond the plan: staleness check for the cache, migration 0003
        "status",  # beyond the plan: caches failed/unusable papers too, migration 0003
        "problem",
        "method_name",
        "method_summary",
        "contributions",
        "techniques",
        "tasks",
        "datasets",
        "metrics",
        "limitations",
        "builds_on",
        "paper_type",
        "novelty_claim",
        "confidence",
        "verified",
        "dropped_fields",
        "input_tokens",
        "output_tokens",
        "created_at",
    },
    "evidence_spans": {
        "id",
        "insight_id",
        "field",
        "quote",
        "source",
        "char_start",
        "char_end",
        "match_score",
    },
    "concepts": {
        "id",
        "canonical_label",
        "label_norm",
        "kind",
        "embedding",
        "mention_count",
        "first_seen_paper_id",
    },
    "concept_aliases": {"alias_norm", "concept_id", "source"},
    "graph_edges": {
        "id",
        "landscape_id",
        "src_type",
        "src_id",
        "dst_type",
        "dst_id",
        "relation",
        "weight",
        "insight_id",
        "created_at",
    },
    "landscapes": {
        "id",
        "topic_id",
        "version",
        "status",
        "overview_md",
        "coverage",
        "timeline",
        "open_problems",
        "model",
        "prompt_version",
        "embedding_model",
        "generated_at",
        "is_current",
        "job_id",  # deviation: carries the JOB ||--o| LANDSCAPE relation from section 6.1
    },
    "themes": {
        "id",
        "landscape_id",
        "rank",
        "title",
        "description",
        "paper_ids",
        "concept_ids",
        "centroid",
        "coherence",
    },
    "landscape_papers": {
        "landscape_id",
        "paper_id",
        "theme_id",
        "rank",
        "final_score",
        "score_breakdown",
        "role",
    },
    "llm_calls": {
        "id",
        "job_id",
        "purpose",
        "model",
        "prompt_version",
        "input_tokens",
        "output_tokens",
        "latency_ms",
        "cost_inr",  # beyond the plan: per-call spend, migration 0003
        "paper_id",  # beyond the plan: request ledger, migration 0004
        "attempt",
        "cost_usd",
        "subject_key",  # beyond the plan: a call's subject, migration 0008 (contract CC7)
        "cached",
        "status",
        "error",
        "created_at",
    },
    # Beyond plan 6.2: learning step A4's seven tables (migration 0008).
    "curriculum_concepts": {
        "id",
        "slug",
        "label",
        "aliases",
        "kind",
        "level",
        "concept_id",
        "origin",
        "updated_at",
    },
    "concept_prerequisites": {"concept_id", "requires_id", "origin"},
    "lessons": {
        "id",
        "key",
        "version",
        "scope",
        "topic_id",
        "writer",
        "inputs",
        "document",
        "sha256",
        "verification_log",
        "built_at",
    },
    "lesson_claims": {"id", "lesson_id", "block_id", "idx", "label", "text"},
    "claim_support": {"id", "claim_id", "passage_id", "method", "verdict", "score"},
    "lesson_reviews": {
        "id",
        "lesson_id",
        "lesson_version",
        "reviewer",
        "reviewed_at",
        "verdict",
        "notes",
    },
    "deep_insights": {
        "id",
        "paper_id",
        "prompt_version",
        "model",
        "source_sha256",
        "status",
        "document",
        "created_at",
    },
}


def _upgrade(url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    return cfg


@pytest.fixture
def db_url(tmp_path: Path) -> str:
    return f"sqlite:///{tmp_path / 'test.db'}"


@pytest.fixture
def engine(db_url: str) -> Iterator[Engine]:
    """A fresh SQLite file built by the real Alembic migration."""
    _upgrade(db_url)
    eng = make_engine(db_url)
    yield eng
    eng.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    with Session(engine) as s:
        yield s


# ------------------------------------------------------------------------ helpers
def make_paper(pid: str = "2005.11401", title: str = "A title") -> Paper:
    return Paper(id=pid, title=title, abstract="An abstract.", title_norm=title.casefold())


def make_topic(slug: str = "rag") -> Topic:
    return Topic(slug=slug, raw_query=slug)


def llm_call_with_usage(**overrides: object) -> LLMCall:
    """A settled request whose usage the provider reported."""
    fields: dict[str, object] = {
        "purpose": "extract",
        "model": "m",
        "prompt_version": "v1",
        "status": LLMCallStatus.OK,
        "input_tokens": 10,
        "output_tokens": 5,
        "latency_ms": 100,
        "cost_usd": 0.0001,
        "cost_inr": 0.01,
    }
    fields.update(overrides)
    return LLMCall(**fields)


def make_insight(paper_id: str, prompt: str = "extract_v1", model: str = "m") -> Insight:
    return Insight(
        paper_id=paper_id,
        prompt_version=prompt,
        model=model,
        source_hash="h",
        problem="p",
        method_summary="s",
        paper_type=PaperType.METHOD,
    )


# ---------------------------------------------------------- migration vs plan vs models
def test_migration_creates_exactly_the_plan_tables(engine: Engine):
    tables = set(inspect(engine).get_table_names()) - {"alembic_version"}
    assert tables == set(PLAN_COLUMNS)
    assert len(tables) == 30  # the plan's 15, learning 2 (0006), sources 6 (0007), A4 7 (0008)


@pytest.mark.parametrize("table", sorted(PLAN_COLUMNS))
def test_table_columns_match_plan(engine: Engine, table: str):
    columns = {c["name"] for c in inspect(engine).get_columns(table)}
    assert columns == PLAN_COLUMNS[table]


def test_models_cover_the_same_tables_as_the_plan():
    assert set(Base.metadata.tables) == set(PLAN_COLUMNS)


def test_migration_has_no_drift_from_models(engine: Engine):
    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"compare_type": True})
        assert compare_metadata(ctx, Base.metadata) == []


def test_upgrade_downgrade_upgrade_is_clean(db_url: str):
    cfg = _upgrade(db_url)
    engine = make_engine(db_url)
    assert (
        len(inspect(engine).get_table_names()) == 31
    )  # 15 + 2 (0006) + 6 (0007) + 7 (0008) + alembic_version

    command.downgrade(cfg, "base")
    assert inspect(engine).get_table_names() == ["alembic_version"]
    with engine.connect() as conn:  # no leftover app indexes (alembic_version's own PK aside)
        leftovers = conn.execute(
            text(
                "SELECT name FROM sqlite_master "
                "WHERE type='index' AND tbl_name != 'alembic_version'"
            )
        ).all()
        assert leftovers == []

    command.upgrade(cfg, "head")
    assert len(inspect(engine).get_table_names()) == 31
    engine.dispose()


def test_job_lease_migration_backfills_only_running_jobs(db_url: str):
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "0001")
    engine = make_engine(db_url)
    running, complete, queued = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with engine.begin() as conn:
        for slug in ("a", "b", "c"):
            conn.execute(
                text(
                    "INSERT INTO topics (slug, raw_query, expanded_queries, first_seen_at, "
                    f"build_count) VALUES ('{slug}', '{slug}', '[]', '2026-01-01', 0)"
                )
            )
        for topic_id, job_id, status, started in [
            (1, running, "running", "'2026-01-01 10:00:00.000000'"),
            (2, complete, "complete", "'2026-01-01 10:00:00.000000'"),
            (3, queued, "queued", "NULL"),
        ]:
            conn.execute(
                text(
                    "INSERT INTO jobs (id, topic_id, status, stage, progress, stage_detail, "
                    "checkpoint, cost_inr, started_at) VALUES "
                    f"('{job_id.hex}', {topic_id}, '{status}', 'search', 0, '{{}}', '{{}}', 0, "
                    f"{started})"
                )
            )

    command.upgrade(cfg, "head")

    with Session(engine) as session:
        jobs = {j.id: j for j in session.query(Job)}
        started = jobs[running].started_at
        assert started is not None
        assert jobs[running].lease_expires_at == started + timedelta(minutes=20)
        assert jobs[complete].lease_expires_at is None  # finished jobs have no lease
        assert jobs[queued].lease_expires_at is None
    engine.dispose()


def test_job_lease_migration_downgrades_to_the_initial_schema(db_url: str):
    cfg = _upgrade(db_url)
    engine = make_engine(db_url)
    assert "lease_expires_at" in {c["name"] for c in inspect(engine).get_columns("jobs")}

    command.downgrade(cfg, "0001")
    assert "lease_expires_at" not in {c["name"] for c in inspect(engine).get_columns("jobs")}

    command.upgrade(cfg, "head")
    assert "lease_expires_at" in {c["name"] for c in inspect(engine).get_columns("jobs")}
    engine.dispose()


def _alembic_cfg(url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def _insights_at_0002(engine: Engine) -> None:
    """One paper, one insight and one LLM call, written with the revision-0002 columns."""
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO papers (id, title, abstract, categories, title_norm, created_at, "
                "updated_at) VALUES ('2005.11401', 't', 'a', '[]', 't', '2026-01-01', '2026-01-01')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO insights (paper_id, prompt_version, model, problem, method_summary, "
                "contributions, techniques, tasks, datasets, limitations, builds_on, paper_type, "
                "confidence, verified, dropped_fields, input_tokens, output_tokens, created_at) "
                "VALUES ('2005.11401', 'extract_v1', 'm', 'p', 's', '[]', '[]', '[]', '[]', '[]', "
                "'[]', 'method', 0.5, 1, '[]', 10, 5, '2026-01-01')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO llm_calls (purpose, model, prompt_version, input_tokens, "
                "output_tokens, latency_ms, cached, status, created_at) VALUES "
                "('extract', 'm', 'extract_v1', 10, 5, 100, 0, 'ok', '2026-01-01')"
            )
        )


def test_insight_migration_gives_existing_rows_neutral_values(db_url: str):
    cfg = _alembic_cfg(db_url)
    command.upgrade(cfg, "0002")
    engine = make_engine(db_url)
    _insights_at_0002(engine)

    command.upgrade(cfg, "head")

    with Session(engine) as session:
        insight = session.query(Insight).one()
        assert (insight.status, insight.source_hash) == (InsightStatus.OK, "")
        assert (insight.problem, insight.paper_type) == ("p", PaperType.METHOD)  # untouched
        assert session.query(LLMCall).one().cost_inr == 0.0
    columns = {c["name"]: c for c in inspect(engine).get_columns("insights")}
    for name in ("source_hash", "status"):  # the temporary server defaults are gone again
        assert columns[name]["default"] is None and columns[name]["nullable"] is False
    for name in ("problem", "method_summary", "paper_type"):
        assert columns[name]["nullable"] is True
    engine.dispose()


def test_insight_migration_downgrades_when_no_row_needs_the_new_nullability(db_url: str):
    cfg = _upgrade(db_url)
    engine = make_engine(db_url)
    with Session(engine) as session:
        session.add(make_paper())
        session.flush()
        session.add(make_insight("2005.11401"))
        session.add(llm_call_with_usage())
        session.commit()

    command.downgrade(cfg, "0002")

    insights = {c["name"]: c for c in inspect(engine).get_columns("insights")}
    assert not {"source_hash", "status"} & set(insights)
    for name in ("problem", "method_summary", "paper_type"):  # NOT NULL again
        assert insights[name]["nullable"] is False
    assert "cost_inr" not in {c["name"] for c in inspect(engine).get_columns("llm_calls")}
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM insights")) == 1  # data kept
        assert conn.scalar(text("SELECT count(*) FROM llm_calls")) == 1

    command.upgrade(cfg, "head")
    assert "status" in {c["name"] for c in inspect(engine).get_columns("insights")}
    engine.dispose()


def test_insight_migration_refuses_to_downgrade_over_rows_it_cannot_hold(db_url: str):
    cfg = _upgrade(db_url)
    engine = make_engine(db_url)
    with Session(engine) as session:
        session.add(make_paper())
        session.flush()
        failed = make_insight("2005.11401")
        failed.status = InsightStatus.FAILED
        failed.problem = failed.method_summary = failed.paper_type = None
        session.add(failed)
        session.commit()

    with pytest.raises(RuntimeError, match="cannot downgrade: 1 insight row"):
        command.downgrade(cfg, "0002")

    with engine.connect() as conn:  # nothing was changed or deleted
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0003"
        assert conn.scalar(text("SELECT count(*) FROM insights WHERE status = 'failed'")) == 1
    assert "status" in {c["name"] for c in inspect(engine).get_columns("insights")}
    engine.dispose()


# ------------------------------------------------- 0004: llm_calls as a request ledger
_USAGE_COLUMNS = ("input_tokens", "output_tokens", "latency_ms", "cost_inr")


def _llm_call_at_0003(engine: Engine, status: str = "ok") -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO llm_calls (job_id, purpose, model, prompt_version, input_tokens, "
                "output_tokens, latency_ms, cost_inr, cached, status, error, created_at) "
                "VALUES (NULL, 'extract', 'm', 'extract_v1', 900, 450, 1200, 0.15, 0, :status, "
                "NULL, '2026-01-01')"
            ),
            {"status": status},
        )


def _llm_call_rows(engine: Engine) -> list[tuple[object, ...]]:
    with engine.connect() as conn:
        return list(
            conn.execute(
                text(
                    "SELECT purpose, model, prompt_version, input_tokens, output_tokens, "
                    "latency_ms, cost_inr, cached, status, error, created_at FROM llm_calls"
                )
            ).all()
        )


def test_request_ledger_migration_keeps_existing_rows(db_url: str):
    cfg = _alembic_cfg(db_url)
    command.upgrade(cfg, "0003")
    engine = make_engine(db_url)
    _llm_call_at_0003(engine)
    before = _llm_call_rows(engine)

    command.upgrade(cfg, "0004")

    assert _llm_call_rows(engine) == before  # every pre-existing value is untouched
    with engine.connect() as conn:  # plain SQL: the models describe the head schema
        row = conn.execute(text("SELECT status, attempt, paper_id, cost_usd FROM llm_calls")).one()
        assert tuple(row) == (LLMCallStatus.OK.value, 1, None, None)
    columns = {c["name"]: c for c in inspect(engine).get_columns("llm_calls")}
    assert columns["attempt"]["default"] is None  # the temporary server default is gone
    assert columns["attempt"]["nullable"] is False
    for name in (*_USAGE_COLUMNS, "paper_id", "cost_usd"):
        assert columns[name]["nullable"] is True
    indexes = {ix["name"] for ix in inspect(engine).get_indexes("llm_calls")}
    assert {"ix_llm_calls_job_id", "ix_llm_calls_paper_id"} <= indexes
    engine.dispose()


def test_request_ledger_migration_refuses_a_status_outside_the_new_set(db_url: str):
    cfg = _alembic_cfg(db_url)
    command.upgrade(cfg, "0003")
    engine = make_engine(db_url)
    _llm_call_at_0003(engine, status="cached")
    before = _llm_call_rows(engine)

    with pytest.raises(RuntimeError, match=r"cannot upgrade: .*\['cached'\]"):
        command.upgrade(cfg, "0004")

    with engine.connect() as conn:  # nothing was changed
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0003"
    assert _llm_call_rows(engine) == before
    assert "attempt" not in {c["name"] for c in inspect(engine).get_columns("llm_calls")}
    engine.dispose()


def test_request_ledger_migration_upgrade_downgrade_upgrade_keeps_rows(db_url: str):
    cfg = _alembic_cfg(db_url)
    command.upgrade(cfg, "0003")
    engine = make_engine(db_url)
    _llm_call_at_0003(engine)
    before = _llm_call_rows(engine)

    command.upgrade(cfg, "0004")
    with Session(engine) as session:  # a row written under the new schema, usage known
        session.add(make_paper())
        session.commit()
    with engine.begin() as conn:  # plain SQL: the models describe the head schema
        conn.execute(
            text(
                "INSERT INTO llm_calls (paper_id, purpose, model, prompt_version, attempt,"
                " input_tokens, output_tokens, latency_ms, cost_usd, cost_inr, cached, status,"
                " created_at) VALUES ('2005.11401', 'extract', 'm', 'v1', 2, 10, 5, 100,"
                " 0.0001, 0.01, 0, 'ok', '2026-12-07 00:00:00.000000')"
            )
        )

    command.downgrade(cfg, "0003")

    columns = {c["name"]: c for c in inspect(engine).get_columns("llm_calls")}
    assert not {"paper_id", "attempt", "cost_usd"} & set(columns)
    for name in _USAGE_COLUMNS:  # NOT NULL again
        assert columns[name]["nullable"] is False
    rows = _llm_call_rows(engine)
    assert len(rows) == 2 and rows[0] == before[0]

    command.upgrade(cfg, "0004")

    assert _llm_call_rows(engine) == rows
    with engine.connect() as conn:
        calls = conn.execute(text("SELECT attempt, paper_id FROM llm_calls ORDER BY id")).all()
        assert [c.attempt for c in calls] == [1, 1]  # the dropped attempt number is not invented
        assert all(c.paper_id is None for c in calls)
    engine.dispose()


def test_request_ledger_migration_refuses_to_downgrade_over_unknown_usage(db_url: str):
    cfg = _upgrade(db_url)
    engine = make_engine(db_url)
    with Session(engine) as session:
        session.add(llm_call_with_usage())
        session.add(LLMCall(purpose="extract", model="m", prompt_version="v1", status="in_flight"))
        session.commit()

    with pytest.raises(RuntimeError, match="cannot downgrade: 1 llm_calls row"):
        command.downgrade(cfg, "0003")

    with engine.connect() as conn:  # nothing was changed or deleted
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0004"
        assert conn.scalar(text("SELECT count(*) FROM llm_calls")) == 2
    assert "attempt" in {c["name"] for c in inspect(engine).get_columns("llm_calls")}
    engine.dispose()


def test_resolve_database_url_anchors_relative_sqlite_at_repo_root():
    resolved = resolve_database_url("sqlite:///./data/app.db")
    assert resolved.startswith("sqlite:////") and resolved.endswith("/data/app.db")
    assert resolve_database_url("sqlite:///:memory:") == "sqlite:///:memory:"
    assert resolve_database_url("sqlite:////abs/x.db") == "sqlite:////abs/x.db"
    assert resolve_database_url("postgresql://u@h/db") == "postgresql://u@h/db"


# --------------------------------------------------------------------- integrity
def test_foreign_keys_are_enforced(session: Session):
    session.add(PaperAuthor(paper_id="nope", author_id=1, position=0))
    with pytest.raises(IntegrityError):
        session.commit()


def test_defaults_and_json_roundtrip(session: Session):
    paper = make_paper()
    paper.categories = ["cs.CL", "cs.LG"]
    session.add(paper)
    session.commit()
    session.expire_all()
    loaded = session.get(Paper, "2005.11401")
    assert loaded is not None
    assert loaded.categories == ["cs.CL", "cs.LG"]
    assert loaded.created_at is not None and loaded.updated_at is not None
    assert loaded.citation_count is None  # NULL means unknown


def test_updated_at_changes_but_created_at_does_not(session: Session):
    paper = make_paper()
    session.add(paper)
    session.commit()
    created, updated = paper.created_at, paper.updated_at
    paper.title = "Changed"
    session.commit()
    session.refresh(paper)
    assert paper.created_at == created
    assert paper.updated_at > updated


def test_author_name_norm_is_unique_and_shared_across_papers(session: Session):
    author = Author(name="Patrick Lewis", name_norm="patrick lewis")
    p1, p2 = make_paper("1"), make_paper("2")
    p1.authors.append(PaperAuthor(author=author, position=0))
    p2.authors.append(PaperAuthor(author=author, position=0))
    session.add_all([p1, p2])
    session.commit()
    assert session.query(Author).count() == 1
    assert session.query(PaperAuthor).count() == 2

    session.add(Author(name="P. Lewis", name_norm="patrick lewis"))
    with pytest.raises(IntegrityError):
        session.commit()


def test_deleting_a_paper_cascades_to_authors_embedding_and_insights(session: Session):
    paper = make_paper()
    paper.authors.append(PaperAuthor(author=Author(name="A", name_norm="a"), position=0))
    paper.embedding = PaperEmbedding(model="bge", dim=2, vector=b"\x00" * 8, text_hash="h")
    session.add(paper)
    session.flush()
    insight = make_insight(paper.id)
    insight.spans.append(
        EvidenceSpan(
            field="problem",
            quote="q",
            source=EvidenceSource.ABSTRACT,
            char_start=0,
            char_end=1,
            match_score=1.0,
        )
    )
    session.add(insight)
    session.commit()

    session.delete(paper)
    session.commit()
    for model in (PaperAuthor, PaperEmbedding, Insight, EvidenceSpan):
        assert session.query(model).count() == 0
    assert session.query(Author).count() == 1  # authors outlive their papers


def test_insight_unique_per_paper_prompt_and_model(session: Session):
    session.add(make_paper())
    session.flush()
    session.add(make_insight("2005.11401"))
    session.commit()
    session.add(make_insight("2005.11401", prompt="extract_v2"))  # different prompt: fine
    session.commit()
    session.add(make_insight("2005.11401"))  # same key: the LLM cache forbids a duplicate
    with pytest.raises(IntegrityError):
        session.commit()


def test_dropped_fields_are_stored_as_null_not_placeholders(session: Session):
    session.add(make_paper())
    session.flush()
    insight = make_insight("2005.11401")
    insight.problem = insight.method_summary = None
    insight.dropped_fields = ["problem", "method_summary"]
    session.add(insight)
    session.commit()
    session.refresh(insight)
    assert insight.problem is None and insight.method_summary is None
    assert insight.status is InsightStatus.OK  # the default; the row is otherwise usable


def test_failed_extraction_is_stored_without_content_and_still_caches(session: Session):
    session.add(make_paper())
    session.flush()
    failed = make_insight("2005.11401")
    failed.status = InsightStatus.FAILED
    failed.problem = failed.method_summary = failed.paper_type = None
    session.add(failed)
    session.commit()
    session.refresh(failed)
    assert failed.status is InsightStatus.FAILED and failed.paper_type is None
    assert failed.contributions == [] and failed.verified is False

    session.add(make_insight("2005.11401"))  # a retry under the same key is still refused
    with pytest.raises(IntegrityError):
        session.commit()


def test_insight_status_values_are_checked_by_the_database(session: Session):
    session.add(make_paper())
    session.flush()
    session.add(make_insight("2005.11401"))
    session.commit()
    assert {s.value for s in InsightStatus} == {"ok", "unusable", "failed"}
    with pytest.raises(IntegrityError):
        session.execute(text("UPDATE insights SET status = 'bogus'"))


def test_insight_requires_a_source_hash(session: Session):
    session.add(make_paper())
    session.flush()
    insight = make_insight("2005.11401")
    insight.source_hash = None  # type: ignore[assignment]
    session.add(insight)
    with pytest.raises(IntegrityError):
        session.commit()


def test_llm_call_usage_is_unknown_until_set_and_stores_a_value(session: Session):
    session.add_all(
        [
            LLMCall(purpose="extract", model="m", prompt_version="v1", status="in_flight"),
            llm_call_with_usage(cost_inr=0.15),
        ]
    )
    session.commit()
    pending, settled = session.query(LLMCall).order_by(LLMCall.id).all()
    # No usage reported is NULL (unknown), never a zero that would read as "free".
    assert (pending.input_tokens, pending.output_tokens, pending.latency_ms) == (None,) * 3
    assert (pending.cost_usd, pending.cost_inr) == (None, None)
    assert (pending.attempt, pending.cached, pending.paper_id) == (1, False, None)
    assert (settled.cost_inr, settled.status) == (0.15, LLMCallStatus.OK)


@pytest.mark.parametrize(
    ("column", "value"),
    [("status", "cached"), ("status", "OK"), ("attempt", 0), ("attempt", -1)],
)
def test_llm_call_status_and_attempt_are_checked_by_the_database(
    engine: Engine, column: str, value: object
):
    values = {"status": "ok", "attempt": 1, column: value}
    with engine.connect() as conn, pytest.raises(IntegrityError):
        conn.execute(
            text(
                "INSERT INTO llm_calls (purpose, model, prompt_version, attempt, cached, "
                "status, created_at) VALUES ('extract', 'm', 'v1', :attempt, 0, :status, "
                "'2026-01-01')"
            ),
            values,
        )


def test_llm_call_keeps_its_row_when_the_paper_is_deleted(session: Session):
    session.add(make_paper())
    session.flush()
    session.add(llm_call_with_usage(paper_id="2005.11401"))
    session.commit()

    session.delete(session.get(Paper, "2005.11401"))
    session.commit()
    session.expire_all()

    call = session.query(LLMCall).one()  # spend history outlives the paper
    assert call.paper_id is None and call.input_tokens == 10


def test_evidence_span_offsets_are_checked(session: Session):
    session.add(make_paper())
    session.flush()
    insight = make_insight("2005.11401")
    session.add(insight)
    session.flush()
    session.add(
        EvidenceSpan(
            insight_id=insight.id,
            field="problem",
            quote="q",
            source=EvidenceSource.TITLE,
            char_start=10,
            char_end=5,
            match_score=1.0,
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()


def test_invalid_enum_value_is_rejected_by_the_database(engine: Engine):
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO topics (slug, raw_query, expanded_queries, first_seen_at, "
                "build_count) VALUES ('t', 't', '[]', '2026-01-01', 0)"
            )
        )
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO jobs (id, topic_id, status, stage, progress, stage_detail, "
                "checkpoint, cost_inr) VALUES ('a' , 1, 'bogus', 'search', 0, '{}', '{}', 0)"
            )
        )


# -------------------------------------------------------------------------- jobs
def test_only_one_active_job_per_topic(session: Session):
    topic = make_topic()
    session.add(topic)
    session.flush()
    session.add(Job(topic_id=topic.id))  # queued
    session.commit()

    session.add(Job(topic_id=topic.id))  # second queued job for the same topic
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    session.add(Job(topic_id=topic.id, status=JobStatus.RUNNING))  # running also counts
    with pytest.raises(IntegrityError):
        session.commit()


def test_finished_jobs_do_not_block_new_ones_and_topics_are_independent(session: Session):
    t1, t2 = make_topic("a"), make_topic("b")
    session.add_all([t1, t2])
    session.flush()
    for status in (JobStatus.COMPLETE, JobStatus.FAILED, JobStatus.CANCELLED):
        session.add(Job(topic_id=t1.id, status=status, stage=JobStage.DONE))
    session.add(Job(topic_id=t1.id))  # active job alongside three finished ones
    session.add(Job(topic_id=t2.id))  # other topic unaffected
    session.commit()
    assert session.query(Job).count() == 5


def test_job_defaults_and_uuid_primary_key(session: Session):
    topic = make_topic()
    session.add(topic)
    session.flush()
    job = Job(topic_id=topic.id)
    session.add(job)
    session.commit()
    session.refresh(job)
    assert isinstance(job.id, uuid.UUID)
    assert (job.status, job.stage, job.progress) == (JobStatus.QUEUED, JobStage.SEARCH, 0.0)
    assert job.checkpoint == {} and job.stage_detail == {}


def test_job_progress_must_be_between_zero_and_one(session: Session):
    topic = make_topic()
    session.add(topic)
    session.flush()
    session.add(Job(topic_id=topic.id, progress=1.5))
    with pytest.raises(IntegrityError):
        session.commit()


# ---------------------------------------------------------- landscapes and the graph
def _landscape(topic_id: int, version: int, current: bool = False) -> Landscape:
    return Landscape(topic_id=topic_id, version=version, is_current=current)


def test_one_current_landscape_per_topic(session: Session):
    topic = make_topic()
    session.add(topic)
    session.flush()
    session.add_all([_landscape(topic.id, 1, True), _landscape(topic.id, 2, False)])
    session.commit()

    session.add(_landscape(topic.id, 3, True))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    session.add(_landscape(topic.id, 2))  # (topic, version) is unique too
    with pytest.raises(IntegrityError):
        session.commit()


def test_deleting_a_landscape_cascades_to_themes_papers_and_scoped_edges(session: Session):
    topic, paper = make_topic(), make_paper()
    session.add_all([topic, paper])
    session.flush()
    landscape = _landscape(topic.id, 1, True)
    landscape.themes.append(Theme(rank=1, title="t", description="d"))
    session.add(landscape)
    session.flush()
    landscape.papers.append(
        LandscapePaper(
            paper_id=paper.id,
            theme_id=landscape.themes[0].id,
            rank=1,
            final_score=0.9,
            role=PaperRole.CORE,
        )
    )
    session.add(
        GraphEdge(
            landscape_id=landscape.id,
            src_type=NodeType.PAPER,
            src_id=paper.id,
            dst_type=NodeType.PAPER,
            dst_id="x",
            relation=Relation.BUILDS_ON,
        )
    )
    session.commit()

    session.delete(landscape)
    session.commit()
    for model in (Theme, LandscapePaper, GraphEdge):
        assert session.query(model).count() == 0
    assert session.query(Paper).count() == 1  # papers are topic-independent


def _edge(landscape_id: int | None) -> GraphEdge:
    return GraphEdge(
        landscape_id=landscape_id,
        src_type=NodeType.PAPER,
        src_id="1",
        dst_type=NodeType.CONCEPT,
        dst_id="2",
        relation=Relation.USES,
    )


def test_duplicate_edges_rejected_both_scoped_and_global(session: Session):
    topic = make_topic()
    session.add(topic)
    session.flush()
    landscape = _landscape(topic.id, 1)
    session.add(landscape)
    session.flush()

    for scope in (landscape.id, None):  # None = global edge (NULLs are distinct in SQL)
        session.add(_edge(scope))
        session.commit()
        session.add(_edge(scope))
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

    session.add(_edge(None))  # same edge in a different scope is a different edge... but
    with pytest.raises(IntegrityError):  # ...the global one already exists
        session.commit()


def test_concept_label_norm_unique_and_kind_enum(session: Session):
    session.add(Concept(canonical_label="RAG", label_norm="rag", kind=ConceptKind.METHOD))
    session.commit()
    session.add(Concept(canonical_label="rag", label_norm="rag", kind=ConceptKind.TECHNIQUE))
    with pytest.raises(IntegrityError):
        session.commit()


# --------------------------------------------------- 0007: learning sources (A3)
_FETCHED = datetime(2026, 12, 5, tzinfo=UTC)


def _html_source(paper_id: str | None = "2005.11401") -> Source:
    return Source(
        kind=SourceKind.ARXIV_HTML,
        paper_id=paper_id,
        url="https://export.arxiv.org/html/2005.11401v4",
        version_label="v4",
        licence="http://arxiv.org/licenses/nonexclusive-distrib/1.0/",
        title="A title",
        text="First paragraph. Second paragraph.",
        sha256="0" * 64,
        parser_version="latexml_v1",
        fetched_at=_FETCHED,
    )


def test_sources_downgrade_refuses_while_documents_are_stored(db_url: str):
    cfg = _upgrade(db_url)
    engine = make_engine(db_url)
    with Session(engine) as session:
        session.add(make_paper())
        session.flush()
        session.add(_html_source())
        session.commit()

    with pytest.raises(RuntimeError, match="refusing to downgrade 0007"):
        command.downgrade(cfg, "0006")

    with engine.connect() as conn:  # nothing was changed or deleted
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0007"
        assert conn.scalar(text("SELECT count(*) FROM sources")) == 1

    with Session(engine) as session:  # once the rows are gone, the downgrade runs
        session.execute(text("DELETE FROM sources"))
        session.commit()
    command.downgrade(cfg, "0006")
    assert "sources" not in inspect(engine).get_table_names()
    engine.dispose()


def test_an_arxiv_source_needs_a_paper_and_a_reference_article_has_none(session: Session):
    session.add(make_paper())
    session.flush()
    session.add(_html_source(paper_id=None))
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()

    session.add(make_paper())
    article = _html_source()
    article.kind = SourceKind.WIKIPEDIA
    session.add(article)
    with pytest.raises(IntegrityError):
        session.flush()


def test_passages_cascade_with_their_source_and_offsets_are_checked(session: Session):
    session.add(make_paper())
    source = _html_source()
    source.passages = [
        Passage(
            idx=0,
            section_path="1 Intro",
            kind=PassageKind.PARAGRAPH,
            text="First paragraph.",
            char_start=0,
            char_end=16,
        ),
    ]
    session.add(source)
    session.flush()
    session.delete(session.get(Paper, "2005.11401"))
    session.flush()
    assert session.scalar(text("SELECT count(*) FROM passages")) == 0
    assert session.scalar(text("SELECT count(*) FROM sources")) == 0

    session.add(make_paper())
    bad = _html_source()
    bad.passages = [
        Passage(
            idx=0, section_path="", kind=PassageKind.PARAGRAPH, text="x", char_start=5, char_end=5
        ),
    ]
    session.add(bad)
    with pytest.raises(IntegrityError):
        session.flush()


def test_topic_foundation_ranks_are_unique_per_topic(session: Session):
    topic = Topic(slug="rag", raw_query="rag")
    session.add(topic)
    session.flush()

    def row(openalex_id: str, rank: int) -> TopicFoundation:
        return TopicFoundation(
            topic_id=topic.id,
            openalex_id=openalex_id,
            title="T",
            cited_by_pool=3,
            rank=rank,
            rule_version="foundations_v1",
            built_at=_FETCHED,
        )

    session.add_all([row("W1", 1), row("W2", 2)])
    session.flush()
    session.add(row("W3", 2))
    with pytest.raises(IntegrityError):
        session.flush()
