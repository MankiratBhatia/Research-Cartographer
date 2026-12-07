"""learning curriculum, lessons and deep insights

Learning step A4 (`docs/PHASE_8_LEARNING_A4_PLAN.md`, section 4.2; decision A4-5, approved by
the owner on 2026-12-07). Seven new tables beyond plan 6.2:

- `curriculum_concepts`, `concept_prerequisites`: the global concept library and its
  prerequisite edges (kept acyclic by the writer);
- `lessons`: versioned lessons, shared library lessons and a topic's own, with their
  verification log (never served);
- `lesson_claims`, `claim_support`: one row per shown sentence and what supports it;
- `lesson_reviews`: a person's review of exactly one lesson version;
- `deep_insights`: what deep extraction found in a paper's full text.

Changes to existing tables, where every existing row keeps its values:

- `courses.format` (1 = B0 concept course, 2 = A4 course; existing rows 1). Versions and the
  current course are counted per topic and format. The B0 primer columns become nullable,
  with a CHECK that they are set exactly on format 1.
- `llm_calls.subject_key` (nullable): the lesson key or other subject of a call that is not
  about one paper (contract CC7).
- `jobs.stage` gains `deep_extract` and `course` (the CHECK constraint is rebuilt).

The downgrade refuses while anything exists that the previous schema cannot hold or that
cannot be rebuilt at no cost: lessons, deep insights, A4 courses, jobs at the new stages,
requests with a subject key (landscape calls carry their topic's slug from this revision on),
or curriculum entries and edges a model wrote or a person reviewed. Authored curriculum rows
are synced from `data/curriculum/` and are dropped.

Revision ID: 0008
Revises: 0007
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_STAGES = ("search", "rank", "extract", "graph", "map", "done")
_NEW_STAGES = ("search", "rank", "extract", "graph", "map", "deep_extract", "course", "done")
_CURRICULUM_KINDS = ("foundation", "technique", "architecture", "evaluation", "application")
_ORIGINS = ("authored", "model", "reviewed")
_SCOPES = ("library", "topic")
_LABELS = ("teaching", "research", "metadata", "example", "computed", "gap", "about")
_METHODS = ("span", "model_check", "computed", "metadata")
_VERDICTS = ("supports", "does_not_support", "contradicts", "no_relevant_passage")
_REVIEW_VERDICTS = ("approved", "rejected")
_INSIGHT_STATUSES = ("ok", "unusable", "failed")


def _enum(values: tuple[str, ...], name: str) -> sa.Enum:
    # The CHECK is declared once, by name, on the table (as in 0003-0007).
    return sa.Enum(*values, name=name, native_enum=False, create_constraint=False, length=32)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def upgrade() -> None:
    # ------------------------------------------------------------ existing tables
    with op.batch_alter_table("jobs", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_jobs_job_stage"), type_="check")
        batch_op.alter_column(
            "stage",
            existing_type=_enum(_OLD_STAGES, "job_stage"),
            type_=_enum(_NEW_STAGES, "job_stage"),
            existing_nullable=False,
        )
        batch_op.create_check_constraint(op.f("ck_jobs_job_stage"), _in("stage", _NEW_STAGES))

    with op.batch_alter_table("llm_calls", schema=None) as batch_op:
        batch_op.add_column(sa.Column("subject_key", sa.String(), nullable=True))

    # The temporary server default fills `format` on existing rows while SQLite rebuilds the
    # table; it is dropped below so the database matches the models.
    with op.batch_alter_table("courses", schema=None) as batch_op:
        batch_op.drop_index("uq_courses_current_topic")
        batch_op.drop_constraint(op.f("uq_courses_topic_id"), type_="unique")
        batch_op.add_column(sa.Column("format", sa.Integer(), nullable=False, server_default="1"))
        batch_op.alter_column("primer_sha256", existing_type=sa.String(), nullable=True)
        batch_op.alter_column("primer_reviewed", existing_type=sa.Boolean(), nullable=True)
        batch_op.create_check_constraint(op.f("ck_courses_format_known"), "format IN (1, 2)")
        batch_op.create_check_constraint(
            op.f("ck_courses_primer_matches_format"),
            "(format = 1 AND primer_sha256 IS NOT NULL AND primer_reviewed IS NOT NULL)"
            " OR (format = 2 AND primer_sha256 IS NULL AND primer_reviewed IS NULL)",
        )
        batch_op.create_unique_constraint(
            op.f("uq_courses_topic_id"), ["topic_id", "format", "version"]
        )
        batch_op.create_index(
            "uq_courses_current_topic",
            ["topic_id", "format"],
            unique=True,
            sqlite_where=sa.text("is_current"),
            postgresql_where=sa.text("is_current"),
        )
    with op.batch_alter_table("courses", schema=None) as batch_op:
        batch_op.alter_column(
            "format", existing_type=sa.Integer(), existing_nullable=False, server_default=None
        )

    # ---------------------------------------------------------------- new tables
    op.create_table(
        "curriculum_concepts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("slug", sa.String(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("aliases", sa.JSON(), nullable=False),
        sa.Column("kind", _enum(_CURRICULUM_KINDS, "curriculum_kind"), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("concept_id", sa.Integer(), nullable=True),
        sa.Column("origin", _enum(_ORIGINS, "curriculum_origin"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            _in("kind", _CURRICULUM_KINDS), name=op.f("ck_curriculum_concepts_curriculum_kind")
        ),
        sa.CheckConstraint(
            _in("origin", _ORIGINS), name=op.f("ck_curriculum_concepts_curriculum_origin")
        ),
        sa.CheckConstraint(
            "level >= 1 AND level <= 3", name=op.f("ck_curriculum_concepts_level_range")
        ),
        sa.ForeignKeyConstraint(
            ["concept_id"],
            ["concepts.id"],
            name=op.f("fk_curriculum_concepts_concept_id_concepts"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_curriculum_concepts")),
        sa.UniqueConstraint("slug", name=op.f("uq_curriculum_concepts_slug")),
    )

    op.create_table(
        "concept_prerequisites",
        sa.Column("concept_id", sa.Integer(), nullable=False),
        sa.Column("requires_id", sa.Integer(), nullable=False),
        sa.Column("origin", _enum(_ORIGINS, "curriculum_origin"), nullable=False),
        sa.CheckConstraint(
            _in("origin", _ORIGINS), name=op.f("ck_concept_prerequisites_curriculum_origin")
        ),
        sa.CheckConstraint(
            "concept_id <> requires_id", name=op.f("ck_concept_prerequisites_not_self")
        ),
        sa.ForeignKeyConstraint(
            ["concept_id"],
            ["curriculum_concepts.id"],
            name=op.f("fk_concept_prerequisites_concept_id_curriculum_concepts"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["requires_id"],
            ["curriculum_concepts.id"],
            name=op.f("fk_concept_prerequisites_requires_id_curriculum_concepts"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("concept_id", "requires_id", name=op.f("pk_concept_prerequisites")),
    )
    with op.batch_alter_table("concept_prerequisites", schema=None) as batch_op:
        batch_op.create_index("ix_concept_prerequisites_requires_id", ["requires_id"], unique=False)

    op.create_table(
        "lessons",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("scope", _enum(_SCOPES, "lesson_scope"), nullable=False),
        sa.Column("topic_id", sa.Integer(), nullable=True),
        sa.Column("writer", sa.String(), nullable=False),
        sa.Column("inputs", sa.JSON(), nullable=False),
        sa.Column("document", sa.JSON(), nullable=False),
        sa.Column("sha256", sa.String(), nullable=False),
        sa.Column("verification_log", sa.JSON(), nullable=False),
        sa.Column("built_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(_in("scope", _SCOPES), name=op.f("ck_lessons_lesson_scope")),
        sa.CheckConstraint("version >= 1", name=op.f("ck_lessons_version_positive")),
        sa.CheckConstraint(
            "(scope = 'library' AND topic_id IS NULL)"
            " OR (scope = 'topic' AND topic_id IS NOT NULL)",
            name=op.f("ck_lessons_topic_matches_scope"),
        ),
        sa.ForeignKeyConstraint(
            ["topic_id"], ["topics.id"], name=op.f("fk_lessons_topic_id_topics")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lessons")),
        sa.UniqueConstraint("key", "version", name=op.f("uq_lessons_key")),
    )
    with op.batch_alter_table("lessons", schema=None) as batch_op:
        batch_op.create_index("ix_lessons_topic_id", ["topic_id"], unique=False)

    op.create_table(
        "lesson_claims",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("lesson_id", sa.Integer(), nullable=False),
        sa.Column("block_id", sa.String(), nullable=False),
        sa.Column("idx", sa.Integer(), nullable=False),
        sa.Column("label", _enum(_LABELS, "claim_label"), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.CheckConstraint(_in("label", _LABELS), name=op.f("ck_lesson_claims_claim_label")),
        sa.CheckConstraint("idx >= 0", name=op.f("ck_lesson_claims_idx_non_negative")),
        sa.ForeignKeyConstraint(
            ["lesson_id"],
            ["lessons.id"],
            name=op.f("fk_lesson_claims_lesson_id_lessons"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lesson_claims")),
        sa.UniqueConstraint(
            "lesson_id", "block_id", "idx", name=op.f("uq_lesson_claims_lesson_id")
        ),
    )

    op.create_table(
        "claim_support",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("claim_id", sa.Integer(), nullable=False),
        sa.Column("passage_id", sa.Integer(), nullable=True),
        sa.Column("method", _enum(_METHODS, "support_method"), nullable=False),
        sa.Column("verdict", _enum(_VERDICTS, "support_verdict"), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.CheckConstraint(_in("method", _METHODS), name=op.f("ck_claim_support_support_method")),
        sa.CheckConstraint(
            _in("verdict", _VERDICTS), name=op.f("ck_claim_support_support_verdict")
        ),
        sa.CheckConstraint(
            "(method = 'model_check' AND verdict IS NOT NULL AND passage_id IS NOT NULL)"
            " OR (method <> 'model_check' AND verdict IS NULL)",
            name=op.f("ck_claim_support_verdict_matches_method"),
        ),
        sa.ForeignKeyConstraint(
            ["claim_id"],
            ["lesson_claims.id"],
            name=op.f("fk_claim_support_claim_id_lesson_claims"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["passage_id"],
            ["passages.id"],
            name=op.f("fk_claim_support_passage_id_passages"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_claim_support")),
    )
    with op.batch_alter_table("claim_support", schema=None) as batch_op:
        batch_op.create_index("ix_claim_support_claim_id", ["claim_id"], unique=False)
        batch_op.create_index("ix_claim_support_passage_id", ["passage_id"], unique=False)

    op.create_table(
        "lesson_reviews",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("lesson_id", sa.Integer(), nullable=False),
        sa.Column("lesson_version", sa.Integer(), nullable=False),
        sa.Column("reviewer", sa.String(), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("verdict", _enum(_REVIEW_VERDICTS, "review_verdict"), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.CheckConstraint(
            _in("verdict", _REVIEW_VERDICTS), name=op.f("ck_lesson_reviews_review_verdict")
        ),
        sa.ForeignKeyConstraint(
            ["lesson_id"],
            ["lessons.id"],
            name=op.f("fk_lesson_reviews_lesson_id_lessons"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lesson_reviews")),
    )
    with op.batch_alter_table("lesson_reviews", schema=None) as batch_op:
        batch_op.create_index("ix_lesson_reviews_lesson_id", ["lesson_id"], unique=False)

    op.create_table(
        "deep_insights",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("paper_id", sa.String(), nullable=False),
        sa.Column("prompt_version", sa.String(), nullable=False),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column("source_sha256", sa.String(), nullable=False),
        sa.Column("status", _enum(_INSIGHT_STATUSES, "insight_status"), nullable=False),
        sa.Column("document", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            _in("status", _INSIGHT_STATUSES), name=op.f("ck_deep_insights_insight_status")
        ),
        sa.CheckConstraint(
            "(status = 'failed' AND document IS NULL)"
            " OR (status <> 'failed' AND document IS NOT NULL)",
            name=op.f("ck_deep_insights_document_matches_status"),
        ),
        sa.ForeignKeyConstraint(
            ["paper_id"],
            ["papers.id"],
            name=op.f("fk_deep_insights_paper_id_papers"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_deep_insights")),
        sa.UniqueConstraint(
            "paper_id", "prompt_version", "model", name=op.f("uq_deep_insights_paper_id")
        ),
    )


def _count(sql: str) -> int:
    return int(op.get_bind().execute(sa.text(sql)).scalar_one())


def downgrade() -> None:
    # Refuse before changing anything: the previous schema cannot hold these rows, and none
    # of them can be rebuilt at no cost.
    held = {
        "`lessons` row(s)": _count("SELECT COUNT(*) FROM lessons"),
        "`deep_insights` row(s)": _count("SELECT COUNT(*) FROM deep_insights"),
        "A4 course(s) (`courses.format` = 2)": _count(
            "SELECT COUNT(*) FROM courses WHERE format <> 1"
        ),
        "job(s) at stage `deep_extract` or `course`": _count(
            "SELECT COUNT(*) FROM jobs WHERE stage IN ('deep_extract', 'course')"
        ),
        "request(s) with a `subject_key`": _count(
            "SELECT COUNT(*) FROM llm_calls WHERE subject_key IS NOT NULL"
        ),
        "model-written or reviewed curriculum row(s)": _count(
            "SELECT (SELECT COUNT(*) FROM curriculum_concepts WHERE origin <> 'authored')"
            " + (SELECT COUNT(*) FROM concept_prerequisites WHERE origin <> 'authored')"
        ),
    }
    found = [f"{n} {what}" for what, n in held.items() if n]
    if found:
        raise RuntimeError(
            "refusing to downgrade 0008: the database holds " + ", ".join(found) + "; "
            "the previous schema cannot hold them. Nothing has been changed."
        )

    op.drop_table("deep_insights")
    with op.batch_alter_table("lesson_reviews", schema=None) as batch_op:
        batch_op.drop_index("ix_lesson_reviews_lesson_id")
    op.drop_table("lesson_reviews")
    with op.batch_alter_table("claim_support", schema=None) as batch_op:
        batch_op.drop_index("ix_claim_support_passage_id")
        batch_op.drop_index("ix_claim_support_claim_id")
    op.drop_table("claim_support")
    op.drop_table("lesson_claims")
    with op.batch_alter_table("lessons", schema=None) as batch_op:
        batch_op.drop_index("ix_lessons_topic_id")
    op.drop_table("lessons")
    with op.batch_alter_table("concept_prerequisites", schema=None) as batch_op:
        batch_op.drop_index("ix_concept_prerequisites_requires_id")
    op.drop_table("concept_prerequisites")
    op.drop_table("curriculum_concepts")

    with op.batch_alter_table("courses", schema=None) as batch_op:
        batch_op.drop_index("uq_courses_current_topic")
        batch_op.drop_constraint(op.f("uq_courses_topic_id"), type_="unique")
        batch_op.drop_constraint(op.f("ck_courses_primer_matches_format"), type_="check")
        batch_op.drop_constraint(op.f("ck_courses_format_known"), type_="check")
        batch_op.alter_column("primer_reviewed", existing_type=sa.Boolean(), nullable=False)
        batch_op.alter_column("primer_sha256", existing_type=sa.String(), nullable=False)
        batch_op.drop_column("format")
        batch_op.create_unique_constraint(op.f("uq_courses_topic_id"), ["topic_id", "version"])
        batch_op.create_index(
            "uq_courses_current_topic",
            ["topic_id"],
            unique=True,
            sqlite_where=sa.text("is_current"),
            postgresql_where=sa.text("is_current"),
        )

    with op.batch_alter_table("llm_calls", schema=None) as batch_op:
        batch_op.drop_column("subject_key")

    with op.batch_alter_table("jobs", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_jobs_job_stage"), type_="check")
        batch_op.alter_column(
            "stage",
            existing_type=_enum(_NEW_STAGES, "job_stage"),
            type_=_enum(_OLD_STAGES, "job_stage"),
            existing_nullable=False,
        )
        batch_op.create_check_constraint(op.f("ck_jobs_job_stage"), _in("stage", _OLD_STAGES))
