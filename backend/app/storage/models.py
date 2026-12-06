"""SQLAlchemy models for every table in IMPLEMENTATION_PLAN.md section 6.2.

All tables are created up front, including ones later phases fill, so the schema does
not churn mid-project. Conventions:

- Enums are stored as their lowercase *values* in a VARCHAR with a CHECK constraint
  (`native_enum=False`), so SQLite and Postgres behave the same.
- Constraint names come from `NAMING_CONVENTION`; Alembic needs deterministic names to
  drop or alter constraints on SQLite.
- Timestamps are timezone-aware UTC, set in Python (`utcnow`) so they also work on SQLite.

Dependency rule: no application imports.
"""

from __future__ import annotations

import enum
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


# ----------------------------------------------------------------------------- enums
class JobStatus(enum.StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETE = "complete"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobStage(enum.StrEnum):
    SEARCH = "search"
    RANK = "rank"
    EXTRACT = "extract"
    GRAPH = "graph"
    MAP = "map"
    DONE = "done"


class PaperType(enum.StrEnum):
    METHOD = "method"
    SURVEY = "survey"
    BENCHMARK = "benchmark"
    ANALYSIS = "analysis"
    APPLICATION = "application"
    POSITION = "position"


class EvidenceSource(enum.StrEnum):
    ABSTRACT = "abstract"
    TITLE = "title"
    FULLTEXT = "fulltext"


class ConceptKind(enum.StrEnum):
    METHOD = "method"
    TECHNIQUE = "technique"
    TASK = "task"
    DATASET = "dataset"
    PROBLEM = "problem"
    ARCHITECTURE = "architecture"


class AliasSource(enum.StrEnum):
    SEED = "seed"
    CLUSTER = "cluster"
    MANUAL = "manual"


class NodeType(enum.StrEnum):
    PAPER = "paper"
    CONCEPT = "concept"


class Relation(enum.StrEnum):
    USES = "USES"
    ADDRESSES = "ADDRESSES"
    EVALUATES_ON = "EVALUATES_ON"
    INTRODUCES = "INTRODUCES"
    BUILDS_ON = "BUILDS_ON"
    IMPROVES = "IMPROVES"
    CONTRASTS_WITH = "CONTRASTS_WITH"
    SURVEYS = "SURVEYS"


class LandscapeStatus(enum.StrEnum):
    BUILDING = "building"
    COMPLETE = "complete"
    FAILED = "failed"


class InsightStatus(enum.StrEnum):
    OK = "ok"
    UNUSABLE = "unusable"  # extracted, but too many fields were dropped to use
    FAILED = "failed"  # no usable output after the repair ladder; stored so it is not retried


class LLMCallStatus(enum.StrEnum):
    """Outcome of one provider request. Only the first four carry a response (and usage)."""

    IN_FLIGHT = "in_flight"  # recorded before sending; never settled if the process died
    OK = "ok"
    INVALID_OUTPUT = "invalid_output"  # a response whose output failed parsing or validation
    TRUNCATED = "truncated"  # stopped at max_tokens
    REFUSED = "refused"
    RATE_LIMITED = "rate_limited"  # 429
    OVERLOADED = "overloaded"  # 529
    SERVER_ERROR = "server_error"  # other 5xx
    TIMEOUT = "timeout"
    CONNECTION_ERROR = "connection_error"
    CLIENT_ERROR = "client_error"  # 4xx other than 429


class PaperRole(enum.StrEnum):
    SEMINAL = "seminal"
    CORE = "core"
    RECENT = "recent"
    SURVEY = "survey"
    PERIPHERAL = "peripheral"


class SentenceRole(enum.StrEnum):
    """What an abstract sentence does, by fixed patterns (`app/learn/sentences.py`)."""

    DEFINITION = "definition"
    MOTIVATION = "motivation"
    MECHANISM = "mechanism"
    RESULT = "result"
    LIMITATION = "limitation"
    OTHER = "other"


class SourceKind(enum.StrEnum):
    """A fetched document's origin (learning step A3, `docs/SOURCES_POLICY.md`)."""

    ARXIV_HTML = "arxiv_html"
    WIKIPEDIA = "wikipedia"


class PassageKind(enum.StrEnum):
    PARAGRAPH = "paragraph"
    CAPTION = "caption"
    LIST_ITEM = "list_item"


def _enum(cls: type[enum.StrEnum], name: str) -> SAEnum:
    return SAEnum(
        cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=32,
        values_callable=lambda members: [m.value for m in members],
    )


# ---------------------------------------------------------------------------- papers
class Paper(Base):
    """Canonical, topic-independent. `id` is the version-stripped arXiv id."""

    __tablename__ = "papers"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    latest_version: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    abstract: Mapped[str] = mapped_column(Text, nullable=False)
    primary_category: Mapped[str | None] = mapped_column(String)
    categories: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at_source: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pdf_url: Mapped[str | None] = mapped_column(Text)
    abs_url: Mapped[str | None] = mapped_column(Text)
    doi: Mapped[str | None] = mapped_column(String)
    comment: Mapped[str | None] = mapped_column(Text)
    journal_ref: Mapped[str | None] = mapped_column(Text)
    citation_count: Mapped[int | None] = mapped_column(Integer)  # NULL = unknown
    citation_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    title_norm: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    authors: Mapped[list[PaperAuthor]] = relationship(
        back_populates="paper", order_by="PaperAuthor.position", cascade="all, delete-orphan"
    )
    embedding: Mapped[PaperEmbedding | None] = relationship(
        back_populates="paper", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("ix_papers_title_norm", "title_norm"),
        Index("ix_papers_published_at", "published_at"),
        Index("ix_papers_primary_category", "primary_category"),
    )


class Author(Base):
    __tablename__ = "authors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    # Unique: this is the author dedupe key (two papers sharing an author share one row).
    name_norm: Mapped[str] = mapped_column(String, nullable=False, unique=True)


class PaperAuthor(Base):
    __tablename__ = "paper_authors"

    paper_id: Mapped[str] = mapped_column(
        ForeignKey("papers.id", ondelete="CASCADE"), primary_key=True
    )
    author_id: Mapped[int] = mapped_column(
        ForeignKey("authors.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)

    paper: Mapped[Paper] = relationship(back_populates="authors")
    author: Mapped[Author] = relationship()

    __table_args__ = (
        UniqueConstraint("paper_id", "position"),
        Index("ix_paper_authors_author_id", "author_id"),
    )


class PaperEmbedding(Base):
    __tablename__ = "paper_embeddings"

    paper_id: Mapped[str] = mapped_column(
        ForeignKey("papers.id", ondelete="CASCADE"), primary_key=True
    )
    model: Mapped[str] = mapped_column(String, nullable=False)
    dim: Mapped[int] = mapped_column(Integer, nullable=False)
    vector: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)  # float32 bytes
    text_hash: Mapped[str] = mapped_column(String, nullable=False)  # detects changed abstracts
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    paper: Mapped[Paper] = relationship(back_populates="embedding")

    __table_args__ = (UniqueConstraint("paper_id", "model"),)


# --------------------------------------------------------------------- topics and jobs
class Topic(Base):
    __tablename__ = "topics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    raw_query: Mapped[str] = mapped_column(Text, nullable=False)
    expanded_queries: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    last_built_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    build_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    topic_id: Mapped[int] = mapped_column(ForeignKey("topics.id"), nullable=False)
    status: Mapped[JobStatus] = mapped_column(
        _enum(JobStatus, "job_status"), default=JobStatus.QUEUED, nullable=False
    )
    stage: Mapped[JobStage] = mapped_column(
        _enum(JobStage, "job_stage"), default=JobStage.SEARCH, nullable=False
    )
    progress: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    stage_detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    error_type: Mapped[str | None] = mapped_column(String)
    error_message: Mapped[str | None] = mapped_column(Text)
    checkpoint: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cost_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    # Beyond plan 6.2: a running job renews this as it makes progress; once it passes, the
    # job is presumed dead. NULL until the job starts (and on jobs that never ran).
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Migration 0005 (Phase 7 queue). When the job was queued: the worker takes queued jobs
    # oldest first. Rows that predate the column got their `started_at` (else the upgrade time).
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    # The worker that holds the lease (fencing token). NULL for jobs run by the CLI, which
    # a worker never resumes. Every write a worker makes is conditional on this value, so a
    # worker that lost the job to another cannot overwrite it.
    lease_owner: Mapped[str | None] = mapped_column(String)
    # How many times a worker has claimed the job; a job that keeps dying stops being resumed.
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    __table_args__ = (
        CheckConstraint("progress >= 0 AND progress <= 1", name="progress_range"),
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        Index("ix_jobs_topic_id", "topic_id"),
        Index("ix_jobs_status_created_at", "status", "created_at"),
        # At most one queued/running job per topic: blocks duplicate concurrent builds.
        Index(
            "uq_jobs_active_topic",
            "topic_id",
            unique=True,
            sqlite_where=text("status IN ('queued', 'running')"),
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
    )


# --------------------------------------------------------------------------- insights
class Insight(Base):
    """One per (paper, prompt_version, model); the unique key *is* the LLM cache.

    `problem`, `method_summary` and `paper_type` are NULL when the verifier dropped the field
    (never a placeholder string) and on `failed` rows, which carry no extracted content.
    """

    __tablename__ = "insights"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    paper_id: Mapped[str] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"))
    prompt_version: Mapped[str] = mapped_column(String, nullable=False)
    model: Mapped[str] = mapped_column(String, nullable=False)
    # Beyond plan 6.2: hash of the title and abstract the evidence offsets point into. A
    # cached row whose hash no longer matches the paper is stale.
    source_hash: Mapped[str] = mapped_column(String, nullable=False)
    # Beyond plan 6.2: lets failed and unusable papers be cached too, so a re-run does not
    # call the LLM for them again.
    status: Mapped[InsightStatus] = mapped_column(
        _enum(InsightStatus, "insight_status"), default=InsightStatus.OK, nullable=False
    )
    problem: Mapped[str | None] = mapped_column(Text)
    method_name: Mapped[str | None] = mapped_column(Text)
    method_summary: Mapped[str | None] = mapped_column(Text)
    contributions: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    techniques: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    tasks: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    datasets: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    metrics: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    limitations: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    builds_on: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    paper_type: Mapped[PaperType | None] = mapped_column(_enum(PaperType, "paper_type"))
    novelty_claim: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    dropped_fields: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    spans: Mapped[list[EvidenceSpan]] = relationship(
        back_populates="insight", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("paper_id", "prompt_version", "model"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="confidence_range"),
    )


class EvidenceSpan(Base):
    __tablename__ = "evidence_spans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    insight_id: Mapped[int] = mapped_column(ForeignKey("insights.id", ondelete="CASCADE"))
    field: Mapped[str] = mapped_column(String, nullable=False)  # e.g. contributions[0]
    quote: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[EvidenceSource] = mapped_column(
        _enum(EvidenceSource, "evidence_source"), nullable=False
    )
    char_start: Mapped[int] = mapped_column(Integer, nullable=False)
    char_end: Mapped[int] = mapped_column(Integer, nullable=False)
    match_score: Mapped[float] = mapped_column(Float, nullable=False)

    insight: Mapped[Insight] = relationship(back_populates="spans")

    __table_args__ = (
        CheckConstraint("char_start >= 0 AND char_end >= char_start", name="span_offsets"),
        Index("ix_evidence_spans_insight_id", "insight_id"),
    )


# ------------------------------------------------------------------- concepts and graph
class Concept(Base):
    __tablename__ = "concepts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    canonical_label: Mapped[str] = mapped_column(Text, nullable=False)
    label_norm: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    kind: Mapped[ConceptKind] = mapped_column(_enum(ConceptKind, "concept_kind"), nullable=False)
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary)
    mention_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    first_seen_paper_id: Mapped[str | None] = mapped_column(
        ForeignKey("papers.id", ondelete="SET NULL")
    )


class ConceptAlias(Base):
    __tablename__ = "concept_aliases"

    alias_norm: Mapped[str] = mapped_column(String, primary_key=True)
    concept_id: Mapped[int] = mapped_column(ForeignKey("concepts.id", ondelete="CASCADE"))
    source: Mapped[AliasSource] = mapped_column(_enum(AliasSource, "alias_source"), nullable=False)

    __table_args__ = (Index("ix_concept_aliases_concept_id", "concept_id"),)


class GraphEdge(Base):
    """`insight_id` is provenance: an edge without a source is a bug. Every edge is written
    with one (title-matched BUILDS_ON included); derived relations are computed at
    serialisation and never stored. The column is nullable only because the foreign key is
    `ON DELETE SET NULL`: re-extracting a paper leaves its old edges without a source until
    the next graph build, which deletes them. `landscape_id` NULL = global edge."""

    __tablename__ = "graph_edges"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    landscape_id: Mapped[int | None] = mapped_column(
        ForeignKey("landscapes.id", ondelete="CASCADE")
    )
    src_type: Mapped[NodeType] = mapped_column(_enum(NodeType, "src_node_type"), nullable=False)
    src_id: Mapped[str] = mapped_column(String, nullable=False)  # paper id or concept id
    dst_type: Mapped[NodeType] = mapped_column(_enum(NodeType, "dst_node_type"), nullable=False)
    dst_id: Mapped[str] = mapped_column(String, nullable=False)
    relation: Mapped[Relation] = mapped_column(_enum(Relation, "relation"), nullable=False)
    weight: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    insight_id: Mapped[int | None] = mapped_column(ForeignKey("insights.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("landscape_id", "src_type", "src_id", "dst_type", "dst_id", "relation"),
        # SQL treats NULLs as distinct, so the constraint above cannot dedupe global
        # edges (landscape_id IS NULL); this partial index does.
        Index(
            "uq_graph_edges_global",
            "src_type",
            "src_id",
            "dst_type",
            "dst_id",
            "relation",
            unique=True,
            sqlite_where=text("landscape_id IS NULL"),
            postgresql_where=text("landscape_id IS NULL"),
        ),
        Index("ix_graph_edges_src", "src_type", "src_id"),
        Index("ix_graph_edges_dst", "dst_type", "dst_id"),
    )


# ----------------------------------------------------------------------- landscapes
class Landscape(Base):
    __tablename__ = "landscapes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("topics.id"), nullable=False)
    # Plan section 6.1 draws JOB ||--o| LANDSCAPE ("produces"); 6.2 lists no column for
    # it, so this nullable link carries that relationship.
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"))
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[LandscapeStatus] = mapped_column(
        _enum(LandscapeStatus, "landscape_status"), default=LandscapeStatus.BUILDING
    )
    overview_md: Mapped[str | None] = mapped_column(Text)
    coverage: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    timeline: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    open_problems: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    model: Mapped[str | None] = mapped_column(String)
    prompt_version: Mapped[str | None] = mapped_column(String)
    embedding_model: Mapped[str | None] = mapped_column(String)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    is_current: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    themes: Mapped[list[Theme]] = relationship(
        back_populates="landscape", order_by="Theme.rank", cascade="all, delete-orphan"
    )
    papers: Mapped[list[LandscapePaper]] = relationship(
        back_populates="landscape", order_by="LandscapePaper.rank", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("topic_id", "version"),
        Index(
            "uq_landscapes_current_topic",
            "topic_id",
            unique=True,
            sqlite_where=text("is_current"),
            postgresql_where=text("is_current"),
        ),
    )


class Theme(Base):
    __tablename__ = "themes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    landscape_id: Mapped[int] = mapped_column(ForeignKey("landscapes.id", ondelete="CASCADE"))
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    paper_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    concept_ids: Mapped[list[int]] = mapped_column(JSON, default=list, nullable=False)
    centroid: Mapped[bytes | None] = mapped_column(LargeBinary)
    coherence: Mapped[float | None] = mapped_column(Float)

    landscape: Mapped[Landscape] = relationship(back_populates="themes")

    __table_args__ = (UniqueConstraint("landscape_id", "rank"),)


class LandscapePaper(Base):
    __tablename__ = "landscape_papers"

    landscape_id: Mapped[int] = mapped_column(
        ForeignKey("landscapes.id", ondelete="CASCADE"), primary_key=True
    )
    paper_id: Mapped[str] = mapped_column(ForeignKey("papers.id"), primary_key=True)
    theme_id: Mapped[int | None] = mapped_column(ForeignKey("themes.id", ondelete="SET NULL"))
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    final_score: Mapped[float] = mapped_column(Float, nullable=False)
    # {semantic, lexical, recency, influence, mmr_penalty}
    score_breakdown: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    role: Mapped[PaperRole] = mapped_column(_enum(PaperRole, "paper_role"), nullable=False)

    landscape: Mapped[Landscape] = relationship(back_populates="papers")

    __table_args__ = (Index("ix_landscape_papers_paper_id", "paper_id"),)


# --------------------------------------------------------------------------- llm audit
class LLMCall(Base):
    """One row per provider request actually sent, retries and repairs included.

    Beyond plan 6.2 (migration 0004): the row is written as `in_flight` before the request
    goes out and settled afterwards, so a job's request count survives a crash. Usage
    columns are NULL when the provider reported none (an error, a timeout, a request that
    never settled): unknown, never zero. Insight-cache hits are not requests and get no
    row, so `cached` is always false.
    """

    __tablename__ = "llm_calls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"))
    # Beyond plan 6.2: the paper an extraction request was about.
    paper_id: Mapped[str | None] = mapped_column(ForeignKey("papers.id", ondelete="SET NULL"))
    purpose: Mapped[str] = mapped_column(String, nullable=False)  # e.g. extract, extract_repair
    model: Mapped[str] = mapped_column(String, nullable=False)
    prompt_version: Mapped[str] = mapped_column(String, nullable=False)
    # Beyond plan 6.2: transport attempt within one logical call (1 = first send).
    attempt: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)  # includes thinking tokens
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    # Beyond plan 6.2: cost in the provider's currency, and in rupees at the configured rate.
    cost_usd: Mapped[float | None] = mapped_column(Float)
    cost_inr: Mapped[float | None] = mapped_column(Float)
    cached: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[LLMCallStatus] = mapped_column(
        _enum(LLMCallStatus, "llm_call_status"), nullable=False
    )
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    __table_args__ = (
        CheckConstraint("attempt >= 1", name="attempt_positive"),
        Index("ix_llm_calls_job_id", "job_id"),
        Index("ix_llm_calls_paper_id", "paper_id"),
    )


# -------------------------------------------------------------------- learning (R3.2 B0)
class EvidenceSentence(Base):
    """One sentence of a stored abstract, the unit of evidence for the learning layer.

    Beyond plan 6.2 (migration 0006). `text` is exactly `papers.abstract[char_start:char_end]`
    (Python string offsets). `source_hash` is the sha256 of the abstract the sentence came
    from and `index_version` names the splitter and role rules: when either differs, the
    paper's sentences are deleted and indexed again. Global per paper, like
    `paper_embeddings`.
    """

    __tablename__ = "evidence_sentences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    paper_id: Mapped[str] = mapped_column(
        ForeignKey("papers.id", ondelete="CASCADE"), nullable=False
    )
    idx: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    char_start: Mapped[int] = mapped_column(Integer, nullable=False)
    char_end: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[SentenceRole] = mapped_column(_enum(SentenceRole, "sentence_role"), nullable=False)
    source_hash: Mapped[str] = mapped_column(String, nullable=False)
    index_version: Mapped[str] = mapped_column(String, nullable=False)

    __table_args__ = (
        UniqueConstraint("paper_id", "idx"),
        CheckConstraint(
            "idx >= 0 AND char_start >= 0 AND char_end > char_start", name="sentence_offsets"
        ),
    )


class Course(Base):
    """A topic's concept course (R3.2 B0), built by fixed rules from a curated primer and the
    topic's stored abstracts; no model writes any of it.

    Beyond plan 6.2 (migration 0006). `document` is the whole `CourseDTO` as JSON, so a course
    reloads exactly as built even after the papers or the primer change. `inputs` is the
    re-run key: a build with equal inputs reuses the current course. At most one course per
    topic is current (partial unique index). `landscape_id` is the landscape whose papers
    marked "on the map" (NULL once that landscape is deleted).
    """

    __tablename__ = "courses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("topics.id"), nullable=False)
    landscape_id: Mapped[int | None] = mapped_column(
        ForeignKey("landscapes.id", ondelete="SET NULL")
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    primer_sha256: Mapped[str] = mapped_column(String, nullable=False)
    primer_reviewed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    inputs: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    document: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    built_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("topic_id", "version"),
        CheckConstraint("version >= 1", name="version_positive"),
        Index(
            "uq_courses_current_topic",
            "topic_id",
            unique=True,
            sqlite_where=text("is_current"),
            postgresql_where=text("is_current"),
        ),
    )


# ---------------------------------------------------------------- sources (learning A3)
class Source(Base):
    """One fetched document: a paper's arXiv HTML full text or an allow-listed reference article.

    Beyond plan 6.2 (migration 0007, `docs/PHASE_8_LEARNING_A3_PLAN.md`). `text` is the
    canonical plain text: the document's passages, each passed through the storage normaliser
    (`app.sources.text`: NFKC, whitespace collapsed, control and format characters removed,
    never truncated or rewritten), joined by a blank line ("\n\n"). Every passage and every
    later quote can be checked against it; never normalise the whole text again, which would
    remove the separators and move the offsets. `sha256` is the digest of the
    raw document as fetched. `version_label` is the arXiv version (`v4`) or the Wikipedia
    revision id. An `arxiv_html` source belongs to a paper; a `wikipedia` source to none.
    """

    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[SourceKind] = mapped_column(_enum(SourceKind, "source_kind"), nullable=False)
    paper_id: Mapped[str | None] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"))
    url: Mapped[str] = mapped_column(Text, nullable=False)
    version_label: Mapped[str] = mapped_column(String, nullable=False)
    licence: Mapped[str] = mapped_column(String, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String, nullable=False)
    parser_version: Mapped[str] = mapped_column(String, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    passages: Mapped[list[Passage]] = relationship(
        back_populates="source", order_by="Passage.idx", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("kind", "url", "version_label"),
        CheckConstraint(
            "(kind = 'arxiv_html' AND paper_id IS NOT NULL)"
            " OR (kind <> 'arxiv_html' AND paper_id IS NULL)",
            name="paper_matches_kind",
        ),
        Index("ix_sources_paper_id", "paper_id"),
    )


class Passage(Base):
    """A paragraph, caption or list item of a source.

    `text == sources.text[char_start:char_end]` (Python string offsets).
    """

    __tablename__ = "passages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[int] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE"), nullable=False
    )
    idx: Mapped[int] = mapped_column(Integer, nullable=False)
    section_path: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[PassageKind] = mapped_column(_enum(PassageKind, "passage_kind"), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    char_start: Mapped[int] = mapped_column(Integer, nullable=False)
    char_end: Mapped[int] = mapped_column(Integer, nullable=False)

    source: Mapped[Source] = relationship(back_populates="passages")
    embedding: Mapped[PassageEmbedding | None] = relationship(
        back_populates="passage", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("source_id", "idx"),
        CheckConstraint(
            "idx >= 0 AND char_start >= 0 AND char_end > char_start", name="passage_offsets"
        ),
    )


class PassageEmbedding(Base):
    """One vector per passage, the same shape as `paper_embeddings`."""

    __tablename__ = "passage_embeddings"

    passage_id: Mapped[int] = mapped_column(
        ForeignKey("passages.id", ondelete="CASCADE"), primary_key=True
    )
    model: Mapped[str] = mapped_column(String, nullable=False)
    dim: Mapped[int] = mapped_column(Integer, nullable=False)
    vector: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)  # float32 bytes
    text_hash: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    passage: Mapped[Passage] = relationship(back_populates="embedding")


class PaperExternal(Base):
    """What outside services say about a paper: OpenAlex's work and citation count, and the
    arXiv licence.

    **Citation counts live here, never in `papers.citation_count`**: two different counts in
    a pool switch the ranker's influence signal on (missing ones take the pool median), which
    would change every ranking (`docs/PHASE_8_LEARNING_A3_PLAN.md`, section 2). A NULL
    `openalex_id` with a set `openalex_fetched_at` means OpenAlex was asked and has no work.
    """

    __tablename__ = "paper_external"

    paper_id: Mapped[str] = mapped_column(
        ForeignKey("papers.id", ondelete="CASCADE"), primary_key=True
    )
    openalex_id: Mapped[str | None] = mapped_column(String)
    cited_by_count: Mapped[int | None] = mapped_column(Integer)
    arxiv_licence: Mapped[str | None] = mapped_column(String)
    openalex_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    licence_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(
            "cited_by_count IS NULL OR cited_by_count >= 0", name="cited_by_count_nonneg"
        ),
    )


class PaperReference(Base):
    """One entry of a paper's reference list, as OpenAlex gives it (one level only)."""

    __tablename__ = "paper_references"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    citing_paper_id: Mapped[str] = mapped_column(
        ForeignKey("papers.id", ondelete="CASCADE"), nullable=False
    )
    cited_openalex_id: Mapped[str] = mapped_column(String, nullable=False)
    cited_arxiv_id: Mapped[str | None] = mapped_column(String)
    cited_doi: Mapped[str | None] = mapped_column(String)
    cited_title: Mapped[str | None] = mapped_column(Text)
    cited_year: Mapped[int | None] = mapped_column(Integer)

    __table_args__ = (
        UniqueConstraint("citing_paper_id", "cited_openalex_id"),
        Index("ix_paper_references_cited_openalex_id", "cited_openalex_id"),
    )


class TopicFoundation(Base):
    """A topic's foundation paper: a work cited by several of the topic's map papers.

    `paper_id` is set when the work is on arXiv and stored; a work outside arXiv (the BM25
    papers, say) is kept as metadata with `paper_id` NULL. `rule_version` names the
    selection rule; a topic's rows are replaced together on each build.
    """

    __tablename__ = "topic_foundations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("topics.id"), nullable=False)
    openalex_id: Mapped[str] = mapped_column(String, nullable=False)
    paper_id: Mapped[str | None] = mapped_column(ForeignKey("papers.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(Text, nullable=False)
    year: Mapped[int | None] = mapped_column(Integer)
    cited_by_pool: Mapped[int] = mapped_column(Integer, nullable=False)
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    rule_version: Mapped[str] = mapped_column(String, nullable=False)
    built_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("topic_id", "openalex_id"),
        # Named by hand: the naming convention keys unique constraints on the first column.
        UniqueConstraint("topic_id", "rank", name="uq_topic_foundations_rank"),
        CheckConstraint("cited_by_pool >= 1 AND rank >= 1", name="counts_positive"),
    )
