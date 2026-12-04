"""learning courses

R3.2 step B0 (docs/PHASE_8_REDESIGN_R3_2_LEARNING_ARCHITECTURE.md, approved 2026-12-03).
Two tables beyond plan 6.2, both new, so no existing row changes:

- `evidence_sentences`: the sentences of stored abstracts, with offsets and a rule-given
  role; the evidence index of the learning layer. Deleted with their paper.
- `courses`: a topic's concept course as a JSON document, versioned, at most one current
  per topic (partial unique index `uq_courses_current_topic`).

The downgrade drops both tables, and with them every stored course: courses are rebuilt
by `make course` at no cost.

Revision ID: 0006
Revises: 0005
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ROLES = ("definition", "motivation", "mechanism", "result", "limitation", "other")


def upgrade() -> None:
    op.create_table(
        "evidence_sentences",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("paper_id", sa.String(), nullable=False),
        sa.Column("idx", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("char_start", sa.Integer(), nullable=False),
        sa.Column("char_end", sa.Integer(), nullable=False),
        sa.Column(
            "role",
            sa.Enum(
                *_ROLES,
                name="sentence_role",
                native_enum=False,
                create_constraint=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("source_hash", sa.String(), nullable=False),
        sa.Column("index_version", sa.String(), nullable=False),
        sa.CheckConstraint(
            "idx >= 0 AND char_start >= 0 AND char_end > char_start",
            name=op.f("ck_evidence_sentences_sentence_offsets"),
        ),
        sa.CheckConstraint(
            "role IN (" + ", ".join(f"'{r}'" for r in _ROLES) + ")",
            name=op.f("ck_evidence_sentences_sentence_role"),
        ),
        sa.ForeignKeyConstraint(
            ["paper_id"],
            ["papers.id"],
            name=op.f("fk_evidence_sentences_paper_id_papers"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evidence_sentences")),
        sa.UniqueConstraint("paper_id", "idx", name=op.f("uq_evidence_sentences_paper_id")),
    )

    op.create_table(
        "courses",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("topic_id", sa.Integer(), nullable=False),
        sa.Column("landscape_id", sa.Integer(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False),
        sa.Column("primer_sha256", sa.String(), nullable=False),
        sa.Column("primer_reviewed", sa.Boolean(), nullable=False),
        sa.Column("inputs", sa.JSON(), nullable=False),
        sa.Column("document", sa.JSON(), nullable=False),
        sa.Column("built_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("version >= 1", name=op.f("ck_courses_version_positive")),
        sa.ForeignKeyConstraint(
            ["landscape_id"],
            ["landscapes.id"],
            name=op.f("fk_courses_landscape_id_landscapes"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["topic_id"], ["topics.id"], name=op.f("fk_courses_topic_id_topics")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_courses")),
        sa.UniqueConstraint("topic_id", "version", name=op.f("uq_courses_topic_id")),
    )
    with op.batch_alter_table("courses", schema=None) as batch_op:
        batch_op.create_index(
            "uq_courses_current_topic",
            ["topic_id"],
            unique=True,
            sqlite_where=sa.text("is_current"),
            postgresql_where=sa.text("is_current"),
        )


def downgrade() -> None:
    with op.batch_alter_table("courses", schema=None) as batch_op:
        batch_op.drop_index("uq_courses_current_topic")
    op.drop_table("courses")
    op.drop_table("evidence_sentences")
