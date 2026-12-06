"""learning sources

Learning step A3 (`docs/PHASE_8_LEARNING_A3_PLAN.md`, section 2; schema approved by the owner
on 2026-12-05, A3-1). Six tables beyond plan 6.2, all new, so no existing row changes:

- `sources`: fetched documents (a paper's arXiv HTML full text, an allow-listed Wikipedia
  article) with their canonical plain text, licence, raw sha256 and parser version;
- `passages`: paragraphs, captions and list items, with offsets into `sources.text`;
- `passage_embeddings`: one vector per passage, the same shape as `paper_embeddings`;
- `paper_external`: OpenAlex work id and citation count, and the arXiv licence, kept apart
  from `papers.citation_count` so rankings do not change;
- `paper_references`: one level of references per paper, from OpenAlex;
- `topic_foundations`: a topic's foundation papers, by the citation rule.

The downgrade refuses to run while `sources` holds rows, so fetched text is never discarded
silently; delete them first (`make fulltext ARGS=--purge` and `make references ARGS=--purge`).

Revision ID: 0007
Revises: 0006
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SOURCE_KINDS = ("arxiv_html", "wikipedia")
_PASSAGE_KINDS = ("paragraph", "caption", "list_item")


def _kind(values: tuple[str, ...], name: str) -> sa.Enum:
    # The CHECK is declared once, by name, on the table (as in 0003-0006).
    return sa.Enum(*values, name=name, native_enum=False, create_constraint=False, length=32)


def _in(values: tuple[str, ...]) -> str:
    return "kind IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def upgrade() -> None:
    op.create_table(
        "sources",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("kind", _kind(_SOURCE_KINDS, "source_kind"), nullable=False),
        sa.Column("paper_id", sa.String(), nullable=True),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("version_label", sa.String(), nullable=False),
        sa.Column("licence", sa.String(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(), nullable=False),
        sa.Column("parser_version", sa.String(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(kind = 'arxiv_html' AND paper_id IS NOT NULL)"
            " OR (kind <> 'arxiv_html' AND paper_id IS NULL)",
            name=op.f("ck_sources_paper_matches_kind"),
        ),
        sa.CheckConstraint(_in(_SOURCE_KINDS), name=op.f("ck_sources_source_kind")),
        sa.ForeignKeyConstraint(
            ["paper_id"],
            ["papers.id"],
            name=op.f("fk_sources_paper_id_papers"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sources")),
        sa.UniqueConstraint("kind", "url", "version_label", name=op.f("uq_sources_kind")),
    )
    with op.batch_alter_table("sources", schema=None) as batch_op:
        batch_op.create_index("ix_sources_paper_id", ["paper_id"], unique=False)

    op.create_table(
        "passages",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("idx", sa.Integer(), nullable=False),
        sa.Column("section_path", sa.Text(), nullable=False),
        sa.Column("kind", _kind(_PASSAGE_KINDS, "passage_kind"), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("char_start", sa.Integer(), nullable=False),
        sa.Column("char_end", sa.Integer(), nullable=False),
        sa.CheckConstraint(_in(_PASSAGE_KINDS), name=op.f("ck_passages_passage_kind")),
        sa.CheckConstraint(
            "idx >= 0 AND char_start >= 0 AND char_end > char_start",
            name=op.f("ck_passages_passage_offsets"),
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["sources.id"],
            name=op.f("fk_passages_source_id_sources"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_passages")),
        sa.UniqueConstraint("source_id", "idx", name=op.f("uq_passages_source_id")),
    )

    op.create_table(
        "passage_embeddings",
        sa.Column("passage_id", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column("dim", sa.Integer(), nullable=False),
        sa.Column("vector", sa.LargeBinary(), nullable=False),
        sa.Column("text_hash", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["passage_id"],
            ["passages.id"],
            name=op.f("fk_passage_embeddings_passage_id_passages"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("passage_id", name=op.f("pk_passage_embeddings")),
    )

    op.create_table(
        "paper_external",
        sa.Column("paper_id", sa.String(), nullable=False),
        sa.Column("openalex_id", sa.String(), nullable=True),
        sa.Column("cited_by_count", sa.Integer(), nullable=True),
        sa.Column("arxiv_licence", sa.String(), nullable=True),
        sa.Column("openalex_fetched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("licence_fetched_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "cited_by_count IS NULL OR cited_by_count >= 0",
            name=op.f("ck_paper_external_cited_by_count_nonneg"),
        ),
        sa.ForeignKeyConstraint(
            ["paper_id"],
            ["papers.id"],
            name=op.f("fk_paper_external_paper_id_papers"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("paper_id", name=op.f("pk_paper_external")),
    )

    op.create_table(
        "paper_references",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("citing_paper_id", sa.String(), nullable=False),
        sa.Column("cited_openalex_id", sa.String(), nullable=False),
        sa.Column("cited_arxiv_id", sa.String(), nullable=True),
        sa.Column("cited_doi", sa.String(), nullable=True),
        sa.Column("cited_title", sa.Text(), nullable=True),
        sa.Column("cited_year", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["citing_paper_id"],
            ["papers.id"],
            name=op.f("fk_paper_references_citing_paper_id_papers"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_paper_references")),
        sa.UniqueConstraint(
            "citing_paper_id",
            "cited_openalex_id",
            name=op.f("uq_paper_references_citing_paper_id"),
        ),
    )
    with op.batch_alter_table("paper_references", schema=None) as batch_op:
        batch_op.create_index(
            "ix_paper_references_cited_openalex_id", ["cited_openalex_id"], unique=False
        )

    op.create_table(
        "topic_foundations",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("topic_id", sa.Integer(), nullable=False),
        sa.Column("openalex_id", sa.String(), nullable=False),
        sa.Column("paper_id", sa.String(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("cited_by_pool", sa.Integer(), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("rule_version", sa.String(), nullable=False),
        sa.Column("built_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "cited_by_pool >= 1 AND rank >= 1",
            name=op.f("ck_topic_foundations_counts_positive"),
        ),
        sa.ForeignKeyConstraint(
            ["paper_id"],
            ["papers.id"],
            name=op.f("fk_topic_foundations_paper_id_papers"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["topic_id"], ["topics.id"], name=op.f("fk_topic_foundations_topic_id_topics")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_topic_foundations")),
        sa.UniqueConstraint("topic_id", "openalex_id", name=op.f("uq_topic_foundations_topic_id")),
        sa.UniqueConstraint("topic_id", "rank", name="uq_topic_foundations_rank"),
    )


def downgrade() -> None:
    held: int = op.get_bind().execute(sa.text("SELECT COUNT(*) FROM sources")).scalar_one()
    if held:
        raise RuntimeError(
            f"refusing to downgrade 0007: `sources` holds {held} fetched document(s); "
            "delete them first (`make fulltext ARGS=--purge`, `make references ARGS=--purge`)"
        )
    op.drop_table("topic_foundations")
    with op.batch_alter_table("paper_references", schema=None) as batch_op:
        batch_op.drop_index("ix_paper_references_cited_openalex_id")
    op.drop_table("paper_references")
    op.drop_table("paper_external")
    op.drop_table("passage_embeddings")
    op.drop_table("passages")
    with op.batch_alter_table("sources", schema=None) as batch_op:
        batch_op.drop_index("ix_sources_paper_id")
    op.drop_table("sources")
