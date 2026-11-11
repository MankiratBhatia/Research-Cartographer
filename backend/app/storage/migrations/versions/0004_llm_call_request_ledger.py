"""llm_calls as a ledger of provider requests

Phase 4 counts every request sent to the provider (first calls, repairs and transport
retries) against the job's budget, and records it before sending so the count survives a
crash. That needs:

- `paper_id` and `attempt`, so a paper's requests and their retry position are visible.
- `cost_usd`, the provider's own currency, next to `cost_inr` (converted at a configured rate).
- Nullable `input_tokens`, `output_tokens`, `latency_ms` and `cost_inr`: a request that got no
  usage back (an error, a timeout, one still `in_flight`) has unknown usage, not zero.
- A CHECK on `status`, which was free text.

Existing rows keep their values; `attempt` becomes 1. The upgrade refuses to run while a row
holds a status outside the new set, rather than rewriting it.

Revision ID: 0004
Revises: 0003
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATUSES = (
    "in_flight",
    "ok",
    "invalid_output",
    "truncated",
    "refused",
    "rate_limited",
    "overloaded",
    "server_error",
    "timeout",
    "connection_error",
    "client_error",
)
_STATUS = sa.Enum(
    *_STATUSES,
    name="llm_call_status",
    native_enum=False,
    create_constraint=False,
    length=32,
)
_USAGE = (
    ("input_tokens", sa.Integer()),
    ("output_tokens", sa.Integer()),
    ("latency_ms", sa.Integer()),
    ("cost_inr", sa.Float()),
)
_llm_calls = sa.table(
    "llm_calls",
    sa.column("status", sa.String()),
    *(sa.column(name, type_) for name, type_ in _USAGE),
)


def upgrade() -> None:
    bind = op.get_bind()
    unknown: list[str] = list(
        bind.scalars(
            sa.select(_llm_calls.c.status).distinct().where(_llm_calls.c.status.not_in(_STATUSES))
        ).all()
    )
    if unknown:
        raise RuntimeError(
            f"cannot upgrade: llm_calls holds status value(s) {sorted(unknown)} outside "
            f"{list(_STATUSES)}. Nothing has been changed; map those rows by hand first."
        )

    # The temporary server default fills `attempt` on existing rows while SQLite rebuilds the
    # table; it is dropped below so the database matches the models.
    with op.batch_alter_table("llm_calls", schema=None) as batch_op:
        batch_op.add_column(sa.Column("paper_id", sa.String(), nullable=True))
        batch_op.add_column(sa.Column("attempt", sa.Integer(), nullable=False, server_default="1"))
        batch_op.add_column(sa.Column("cost_usd", sa.Float(), nullable=True))
        for name, type_ in _USAGE:
            batch_op.alter_column(name, existing_type=type_, nullable=True)
        batch_op.alter_column(
            "status", existing_type=sa.String(), type_=_STATUS, existing_nullable=False
        )
        batch_op.create_check_constraint(
            op.f("ck_llm_calls_llm_call_status"), f"status IN {_STATUSES!r}"
        )
        batch_op.create_check_constraint(op.f("ck_llm_calls_attempt_positive"), "attempt >= 1")
        batch_op.create_foreign_key(
            op.f("fk_llm_calls_paper_id_papers"),
            "papers",
            ["paper_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index("ix_llm_calls_paper_id", ["paper_id"], unique=False)

    with op.batch_alter_table("llm_calls", schema=None) as batch_op:
        batch_op.alter_column(
            "attempt", existing_type=sa.Integer(), existing_nullable=False, server_default=None
        )


def downgrade() -> None:
    bind = op.get_bind()
    # The previous schema requires usage on every row. Refuse rather than invent zeros;
    # nothing has been changed at this point. Every status fits its free-text column.
    incompatible = bind.scalar(
        sa.select(sa.func.count()).where(
            sa.or_(*(_llm_calls.c[name].is_(None) for name, _ in _USAGE))
        )
    )
    if incompatible:
        raise RuntimeError(
            f"cannot downgrade: {incompatible} llm_calls row(s) have unknown usage (NULL "
            "tokens, latency or cost), which the previous schema cannot store."
        )

    with op.batch_alter_table("llm_calls", schema=None) as batch_op:
        batch_op.drop_index("ix_llm_calls_paper_id")
        batch_op.drop_constraint(op.f("fk_llm_calls_paper_id_papers"), type_="foreignkey")
        batch_op.drop_constraint(op.f("ck_llm_calls_attempt_positive"), type_="check")
        batch_op.drop_constraint(op.f("ck_llm_calls_llm_call_status"), type_="check")
        batch_op.alter_column(
            "status", existing_type=_STATUS, type_=sa.String(), existing_nullable=False
        )
        for name, type_ in _USAGE:
            batch_op.alter_column(name, existing_type=type_, nullable=False)
        batch_op.drop_column("cost_usd")
        batch_op.drop_column("attempt")
        batch_op.drop_column("paper_id")
