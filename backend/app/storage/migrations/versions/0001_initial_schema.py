"""initial schema

Revision ID: 0001
Revises:
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "authors",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("name_norm", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_authors")),
        sa.UniqueConstraint("name_norm", name=op.f("uq_authors_name_norm")),
    )
    op.create_table(
        "papers",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("latest_version", sa.Integer(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("abstract", sa.Text(), nullable=False),
        sa.Column("primary_category", sa.String(), nullable=True),
        sa.Column("categories", sa.JSON(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at_source", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pdf_url", sa.Text(), nullable=True),
        sa.Column("abs_url", sa.Text(), nullable=True),
        sa.Column("doi", sa.String(), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("journal_ref", sa.Text(), nullable=True),
        sa.Column("citation_count", sa.Integer(), nullable=True),
        sa.Column("citation_fetched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("title_norm", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_papers")),
    )
    with op.batch_alter_table("papers", schema=None) as batch_op:
        batch_op.create_index("ix_papers_primary_category", ["primary_category"], unique=False)
        batch_op.create_index("ix_papers_published_at", ["published_at"], unique=False)
        batch_op.create_index("ix_papers_title_norm", ["title_norm"], unique=False)

    op.create_table(
        "topics",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("slug", sa.String(), nullable=False),
        sa.Column("raw_query", sa.Text(), nullable=False),
        sa.Column("expanded_queries", sa.JSON(), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_built_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("build_count", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_topics")),
        sa.UniqueConstraint("slug", name=op.f("uq_topics_slug")),
    )
    op.create_table(
        "concepts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("canonical_label", sa.Text(), nullable=False),
        sa.Column("label_norm", sa.String(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "method",
                "technique",
                "task",
                "dataset",
                "problem",
                "architecture",
                name="concept_kind",
                native_enum=False,
                create_constraint=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("embedding", sa.LargeBinary(), nullable=True),
        sa.Column("mention_count", sa.Integer(), nullable=False),
        sa.Column("first_seen_paper_id", sa.String(), nullable=True),
        sa.CheckConstraint(
            "kind IN ('method', 'technique', 'task', 'dataset', 'problem', 'architecture')",
            name=op.f("ck_concepts_concept_kind"),
        ),
        sa.ForeignKeyConstraint(
            ["first_seen_paper_id"],
            ["papers.id"],
            name=op.f("fk_concepts_first_seen_paper_id_papers"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_concepts")),
        sa.UniqueConstraint("label_norm", name=op.f("uq_concepts_label_norm")),
    )
    op.create_table(
        "insights",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("paper_id", sa.String(), nullable=False),
        sa.Column("prompt_version", sa.String(), nullable=False),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column("problem", sa.Text(), nullable=False),
        sa.Column("method_name", sa.Text(), nullable=True),
        sa.Column("method_summary", sa.Text(), nullable=False),
        sa.Column("contributions", sa.JSON(), nullable=False),
        sa.Column("techniques", sa.JSON(), nullable=False),
        sa.Column("tasks", sa.JSON(), nullable=False),
        sa.Column("datasets", sa.JSON(), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=True),
        sa.Column("limitations", sa.JSON(), nullable=False),
        sa.Column("builds_on", sa.JSON(), nullable=False),
        sa.Column(
            "paper_type",
            sa.Enum(
                "method",
                "survey",
                "benchmark",
                "analysis",
                "application",
                "position",
                name="paper_type",
                native_enum=False,
                create_constraint=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("novelty_claim", sa.Text(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("verified", sa.Boolean(), nullable=False),
        sa.Column("dropped_fields", sa.JSON(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "paper_type IN ('method', 'survey', 'benchmark', 'analysis', 'application', 'position')",
            name=op.f("ck_insights_paper_type"),
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1", name=op.f("ck_insights_confidence_range")
        ),
        sa.ForeignKeyConstraint(
            ["paper_id"],
            ["papers.id"],
            name=op.f("fk_insights_paper_id_papers"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_insights")),
        sa.UniqueConstraint(
            "paper_id", "prompt_version", "model", name=op.f("uq_insights_paper_id")
        ),
    )
    op.create_table(
        "jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("topic_id", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "queued",
                "running",
                "complete",
                "failed",
                "cancelled",
                name="job_status",
                native_enum=False,
                create_constraint=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column(
            "stage",
            sa.Enum(
                "search",
                "rank",
                "extract",
                "graph",
                "map",
                "done",
                name="job_stage",
                native_enum=False,
                create_constraint=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("progress", sa.Float(), nullable=False),
        sa.Column("stage_detail", sa.JSON(), nullable=False),
        sa.Column("error_type", sa.String(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("checkpoint", sa.JSON(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cost_inr", sa.Float(), nullable=False),
        sa.CheckConstraint(
            "stage IN ('search', 'rank', 'extract', 'graph', 'map', 'done')",
            name=op.f("ck_jobs_job_stage"),
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'complete', 'failed', 'cancelled')",
            name=op.f("ck_jobs_job_status"),
        ),
        sa.CheckConstraint("progress >= 0 AND progress <= 1", name=op.f("ck_jobs_progress_range")),
        sa.ForeignKeyConstraint(["topic_id"], ["topics.id"], name=op.f("fk_jobs_topic_id_topics")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_jobs")),
    )
    with op.batch_alter_table("jobs", schema=None) as batch_op:
        batch_op.create_index("ix_jobs_topic_id", ["topic_id"], unique=False)
        batch_op.create_index(
            "uq_jobs_active_topic",
            ["topic_id"],
            unique=True,
            sqlite_where=sa.text("status IN ('queued', 'running')"),
            postgresql_where=sa.text("status IN ('queued', 'running')"),
        )

    op.create_table(
        "paper_authors",
        sa.Column("paper_id", sa.String(), nullable=False),
        sa.Column("author_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["author_id"],
            ["authors.id"],
            name=op.f("fk_paper_authors_author_id_authors"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["paper_id"],
            ["papers.id"],
            name=op.f("fk_paper_authors_paper_id_papers"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("paper_id", "author_id", name=op.f("pk_paper_authors")),
        sa.UniqueConstraint("paper_id", "position", name=op.f("uq_paper_authors_paper_id")),
    )
    with op.batch_alter_table("paper_authors", schema=None) as batch_op:
        batch_op.create_index("ix_paper_authors_author_id", ["author_id"], unique=False)

    op.create_table(
        "paper_embeddings",
        sa.Column("paper_id", sa.String(), nullable=False),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column("dim", sa.Integer(), nullable=False),
        sa.Column("vector", sa.LargeBinary(), nullable=False),
        sa.Column("text_hash", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["paper_id"],
            ["papers.id"],
            name=op.f("fk_paper_embeddings_paper_id_papers"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("paper_id", name=op.f("pk_paper_embeddings")),
        sa.UniqueConstraint("paper_id", "model", name=op.f("uq_paper_embeddings_paper_id")),
    )
    op.create_table(
        "concept_aliases",
        sa.Column("alias_norm", sa.String(), nullable=False),
        sa.Column("concept_id", sa.Integer(), nullable=False),
        sa.Column(
            "source",
            sa.Enum(
                "seed",
                "cluster",
                "manual",
                name="alias_source",
                native_enum=False,
                create_constraint=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.CheckConstraint(
            "source IN ('seed', 'cluster', 'manual')", name=op.f("ck_concept_aliases_alias_source")
        ),
        sa.ForeignKeyConstraint(
            ["concept_id"],
            ["concepts.id"],
            name=op.f("fk_concept_aliases_concept_id_concepts"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("alias_norm", name=op.f("pk_concept_aliases")),
    )
    with op.batch_alter_table("concept_aliases", schema=None) as batch_op:
        batch_op.create_index("ix_concept_aliases_concept_id", ["concept_id"], unique=False)

    op.create_table(
        "evidence_spans",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("insight_id", sa.Integer(), nullable=False),
        sa.Column("field", sa.String(), nullable=False),
        sa.Column("quote", sa.Text(), nullable=False),
        sa.Column(
            "source",
            sa.Enum(
                "abstract",
                "title",
                "fulltext",
                name="evidence_source",
                native_enum=False,
                create_constraint=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("char_start", sa.Integer(), nullable=False),
        sa.Column("char_end", sa.Integer(), nullable=False),
        sa.Column("match_score", sa.Float(), nullable=False),
        sa.CheckConstraint(
            "source IN ('abstract', 'title', 'fulltext')",
            name=op.f("ck_evidence_spans_evidence_source"),
        ),
        sa.CheckConstraint(
            "char_start >= 0 AND char_end >= char_start",
            name=op.f("ck_evidence_spans_span_offsets"),
        ),
        sa.ForeignKeyConstraint(
            ["insight_id"],
            ["insights.id"],
            name=op.f("fk_evidence_spans_insight_id_insights"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evidence_spans")),
    )
    with op.batch_alter_table("evidence_spans", schema=None) as batch_op:
        batch_op.create_index("ix_evidence_spans_insight_id", ["insight_id"], unique=False)

    op.create_table(
        "landscapes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("topic_id", sa.Integer(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "building",
                "complete",
                "failed",
                name="landscape_status",
                native_enum=False,
                create_constraint=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("overview_md", sa.Text(), nullable=True),
        sa.Column("coverage", sa.JSON(), nullable=False),
        sa.Column("timeline", sa.JSON(), nullable=False),
        sa.Column("open_problems", sa.JSON(), nullable=False),
        sa.Column("model", sa.String(), nullable=True),
        sa.Column("prompt_version", sa.String(), nullable=True),
        sa.Column("embedding_model", sa.String(), nullable=True),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False),
        sa.CheckConstraint(
            "status IN ('building', 'complete', 'failed')",
            name=op.f("ck_landscapes_landscape_status"),
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name=op.f("fk_landscapes_job_id_jobs"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["topic_id"], ["topics.id"], name=op.f("fk_landscapes_topic_id_topics")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_landscapes")),
        sa.UniqueConstraint("topic_id", "version", name=op.f("uq_landscapes_topic_id")),
    )
    with op.batch_alter_table("landscapes", schema=None) as batch_op:
        batch_op.create_index(
            "uq_landscapes_current_topic",
            ["topic_id"],
            unique=True,
            sqlite_where=sa.text("is_current"),
            postgresql_where=sa.text("is_current"),
        )

    op.create_table(
        "llm_calls",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("purpose", sa.String(), nullable=False),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column("prompt_version", sa.String(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("cached", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name=op.f("fk_llm_calls_job_id_jobs"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_llm_calls")),
    )
    with op.batch_alter_table("llm_calls", schema=None) as batch_op:
        batch_op.create_index("ix_llm_calls_job_id", ["job_id"], unique=False)

    op.create_table(
        "graph_edges",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("landscape_id", sa.Integer(), nullable=True),
        sa.Column(
            "src_type",
            sa.Enum(
                "paper",
                "concept",
                name="src_node_type",
                native_enum=False,
                create_constraint=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("src_id", sa.String(), nullable=False),
        sa.Column(
            "dst_type",
            sa.Enum(
                "paper",
                "concept",
                name="dst_node_type",
                native_enum=False,
                create_constraint=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("dst_id", sa.String(), nullable=False),
        sa.Column(
            "relation",
            sa.Enum(
                "USES",
                "ADDRESSES",
                "EVALUATES_ON",
                "INTRODUCES",
                "BUILDS_ON",
                "IMPROVES",
                "CONTRASTS_WITH",
                "SURVEYS",
                name="relation",
                native_enum=False,
                create_constraint=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("weight", sa.Float(), nullable=False),
        sa.Column("insight_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "dst_type IN ('paper', 'concept')", name=op.f("ck_graph_edges_dst_node_type")
        ),
        sa.CheckConstraint(
            "relation IN ('USES', 'ADDRESSES', 'EVALUATES_ON', 'INTRODUCES', 'BUILDS_ON', 'IMPROVES', 'CONTRASTS_WITH', 'SURVEYS')",
            name=op.f("ck_graph_edges_relation"),
        ),
        sa.CheckConstraint(
            "src_type IN ('paper', 'concept')", name=op.f("ck_graph_edges_src_node_type")
        ),
        sa.ForeignKeyConstraint(
            ["insight_id"],
            ["insights.id"],
            name=op.f("fk_graph_edges_insight_id_insights"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["landscape_id"],
            ["landscapes.id"],
            name=op.f("fk_graph_edges_landscape_id_landscapes"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_graph_edges")),
        sa.UniqueConstraint(
            "landscape_id",
            "src_type",
            "src_id",
            "dst_type",
            "dst_id",
            "relation",
            name=op.f("uq_graph_edges_landscape_id"),
        ),
    )
    with op.batch_alter_table("graph_edges", schema=None) as batch_op:
        batch_op.create_index("ix_graph_edges_dst", ["dst_type", "dst_id"], unique=False)
        batch_op.create_index("ix_graph_edges_src", ["src_type", "src_id"], unique=False)
        batch_op.create_index(
            "uq_graph_edges_global",
            ["src_type", "src_id", "dst_type", "dst_id", "relation"],
            unique=True,
            sqlite_where=sa.text("landscape_id IS NULL"),
            postgresql_where=sa.text("landscape_id IS NULL"),
        )

    op.create_table(
        "themes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("landscape_id", sa.Integer(), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("paper_ids", sa.JSON(), nullable=False),
        sa.Column("concept_ids", sa.JSON(), nullable=False),
        sa.Column("centroid", sa.LargeBinary(), nullable=True),
        sa.Column("coherence", sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(
            ["landscape_id"],
            ["landscapes.id"],
            name=op.f("fk_themes_landscape_id_landscapes"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_themes")),
        sa.UniqueConstraint("landscape_id", "rank", name=op.f("uq_themes_landscape_id")),
    )
    op.create_table(
        "landscape_papers",
        sa.Column("landscape_id", sa.Integer(), nullable=False),
        sa.Column("paper_id", sa.String(), nullable=False),
        sa.Column("theme_id", sa.Integer(), nullable=True),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("final_score", sa.Float(), nullable=False),
        sa.Column("score_breakdown", sa.JSON(), nullable=False),
        sa.Column(
            "role",
            sa.Enum(
                "seminal",
                "core",
                "recent",
                "survey",
                "peripheral",
                name="paper_role",
                native_enum=False,
                create_constraint=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.CheckConstraint(
            "role IN ('seminal', 'core', 'recent', 'survey', 'peripheral')",
            name=op.f("ck_landscape_papers_paper_role"),
        ),
        sa.ForeignKeyConstraint(
            ["landscape_id"],
            ["landscapes.id"],
            name=op.f("fk_landscape_papers_landscape_id_landscapes"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["paper_id"], ["papers.id"], name=op.f("fk_landscape_papers_paper_id_papers")
        ),
        sa.ForeignKeyConstraint(
            ["theme_id"],
            ["themes.id"],
            name=op.f("fk_landscape_papers_theme_id_themes"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("landscape_id", "paper_id", name=op.f("pk_landscape_papers")),
    )
    with op.batch_alter_table("landscape_papers", schema=None) as batch_op:
        batch_op.create_index("ix_landscape_papers_paper_id", ["paper_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("landscape_papers", schema=None) as batch_op:
        batch_op.drop_index("ix_landscape_papers_paper_id")

    op.drop_table("landscape_papers")
    op.drop_table("themes")
    with op.batch_alter_table("graph_edges", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_graph_edges_global",
            sqlite_where=sa.text("landscape_id IS NULL"),
            postgresql_where=sa.text("landscape_id IS NULL"),
        )
        batch_op.drop_index("ix_graph_edges_src")
        batch_op.drop_index("ix_graph_edges_dst")

    op.drop_table("graph_edges")
    with op.batch_alter_table("llm_calls", schema=None) as batch_op:
        batch_op.drop_index("ix_llm_calls_job_id")

    op.drop_table("llm_calls")
    with op.batch_alter_table("landscapes", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_landscapes_current_topic",
            sqlite_where=sa.text("is_current"),
            postgresql_where=sa.text("is_current"),
        )

    op.drop_table("landscapes")
    with op.batch_alter_table("evidence_spans", schema=None) as batch_op:
        batch_op.drop_index("ix_evidence_spans_insight_id")

    op.drop_table("evidence_spans")
    with op.batch_alter_table("concept_aliases", schema=None) as batch_op:
        batch_op.drop_index("ix_concept_aliases_concept_id")

    op.drop_table("concept_aliases")
    op.drop_table("paper_embeddings")
    with op.batch_alter_table("paper_authors", schema=None) as batch_op:
        batch_op.drop_index("ix_paper_authors_author_id")

    op.drop_table("paper_authors")
    with op.batch_alter_table("jobs", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_jobs_active_topic",
            sqlite_where=sa.text("status IN ('queued', 'running')"),
            postgresql_where=sa.text("status IN ('queued', 'running')"),
        )
        batch_op.drop_index("ix_jobs_topic_id")

    op.drop_table("jobs")
    op.drop_table("insights")
    op.drop_table("concepts")
    op.drop_table("topics")
    with op.batch_alter_table("papers", schema=None) as batch_op:
        batch_op.drop_index("ix_papers_title_norm")
        batch_op.drop_index("ix_papers_published_at")
        batch_op.drop_index("ix_papers_primary_category")

    op.drop_table("papers")
    op.drop_table("authors")
