"""insight status, source hash and nullable content; per-call cost

Phase 4 storage needs:

- `insights.problem`, `method_summary` and `paper_type` nullable: the verifier drops a field
  it cannot ground, and a dropped field is stored as NULL rather than a placeholder.
- `insights.status` (ok / unusable / failed) so papers that failed extraction or lost most of
  their fields are cached too, and a re-run does not call the LLM for them again.
- `insights.source_hash` so a cached insight whose paper text changed can be recognised as stale.
- `llm_calls.cost_inr` so a job's spend is a sum over its calls.

Revision ID: 0003
Revises: 0002
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PAPER_TYPE = sa.Enum(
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
)
_STATUS = sa.Enum(
    "ok",
    "unusable",
    "failed",
    name="insight_status",
    native_enum=False,
    create_constraint=False,
    length=32,
)


def upgrade() -> None:
    # The temporary server defaults fill existing rows when SQLite rebuilds a table (it copies
    # only the old columns), so they must outlive that rebuild. They are dropped in a second
    # step so the database matches the models; the application always supplies these values.
    # An empty hash never matches a real one, so any pre-existing row counts as stale.
    with op.batch_alter_table("insights", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("source_hash", sa.String(), nullable=False, server_default="")
        )
        batch_op.add_column(sa.Column("status", _STATUS, nullable=False, server_default="ok"))
        batch_op.create_check_constraint(
            op.f("ck_insights_insight_status"), "status IN ('ok', 'unusable', 'failed')"
        )
        batch_op.alter_column("problem", existing_type=sa.Text(), nullable=True)
        batch_op.alter_column("method_summary", existing_type=sa.Text(), nullable=True)
        batch_op.alter_column("paper_type", existing_type=_PAPER_TYPE, nullable=True)

    with op.batch_alter_table("llm_calls", schema=None) as batch_op:
        batch_op.add_column(sa.Column("cost_inr", sa.Float(), nullable=False, server_default="0"))

    with op.batch_alter_table("insights", schema=None) as batch_op:
        batch_op.alter_column(
            "source_hash", existing_type=sa.String(), existing_nullable=False, server_default=None
        )
        batch_op.alter_column(
            "status", existing_type=_STATUS, existing_nullable=False, server_default=None
        )

    with op.batch_alter_table("llm_calls", schema=None) as batch_op:
        batch_op.alter_column(
            "cost_inr", existing_type=sa.Float(), existing_nullable=False, server_default=None
        )


def downgrade() -> None:
    bind = op.get_bind()
    # Insights written after this revision may hold NULLs the old schema cannot store.
    # Refuse rather than delete or invent values; nothing has been changed at this point.
    insights = sa.table(
        "insights",
        sa.column("problem", sa.Text()),
        sa.column("method_summary", sa.Text()),
        sa.column("paper_type", sa.String()),
    )
    incompatible = bind.scalar(
        sa.select(sa.func.count()).where(
            sa.or_(
                insights.c.problem.is_(None),
                insights.c.method_summary.is_(None),
                insights.c.paper_type.is_(None),
            )
        )
    )
    if incompatible:
        raise RuntimeError(
            f"cannot downgrade: {incompatible} insight row(s) have a NULL problem, "
            "method_summary or paper_type (dropped fields or failed extractions), which the "
            "previous schema cannot store. Delete those rows first if they can be regenerated."
        )

    with op.batch_alter_table("llm_calls", schema=None) as batch_op:
        batch_op.drop_column("cost_inr")

    with op.batch_alter_table("insights", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_insights_insight_status"), type_="check")
        batch_op.drop_column("status")
        batch_op.drop_column("source_hash")
        batch_op.alter_column("paper_type", existing_type=_PAPER_TYPE, nullable=False)
        batch_op.alter_column("method_summary", existing_type=sa.Text(), nullable=False)
        batch_op.alter_column("problem", existing_type=sa.Text(), nullable=False)
