"""job queue and fencing

Phase 7 (plan section 14.3) runs jobs in a worker that takes them from a queue and may
resume one another worker abandoned. Adds to `jobs`:

- `created_at`: when the job was queued, so the queue is served oldest first. Existing rows
  get their `started_at`, or the upgrade time if they never started.
- `lease_owner`: the worker holding the lease (a fencing token). NULL on existing rows: the
  CLI ran them, and a worker never resumes a CLI job.
- `attempts`: how many times a worker claimed the job (0 on existing rows), so a job that
  keeps dying stops being resumed. CHECK `attempts >= 0`.
- index `ix_jobs_status_created_at` for the queue scan.

Revision ID: 0005
Revises: 0004
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("jobs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("created_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("lease_owner", sa.String(), nullable=True))
        batch_op.add_column(sa.Column("attempts", sa.Integer(), nullable=True))

    jobs = sa.table(
        "jobs",
        sa.column("id", sa.Uuid()),
        sa.column("started_at", sa.DateTime(timezone=True)),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("attempts", sa.Integer()),
    )
    bind = op.get_bind()
    upgraded_at = datetime.now(UTC)
    bind.execute(sa.update(jobs).values(attempts=0))
    bind.execute(
        sa.update(jobs).where(jobs.c.started_at.is_not(None)).values(created_at=jobs.c.started_at)
    )
    bind.execute(sa.update(jobs).where(jobs.c.created_at.is_(None)).values(created_at=upgraded_at))

    with op.batch_alter_table("jobs", schema=None) as batch_op:
        batch_op.alter_column(
            "created_at", existing_type=sa.DateTime(timezone=True), nullable=False
        )
        batch_op.alter_column("attempts", existing_type=sa.Integer(), nullable=False)
        batch_op.create_check_constraint(op.f("ck_jobs_attempts_non_negative"), "attempts >= 0")
        batch_op.create_index(
            op.f("ix_jobs_status_created_at"), ["status", "created_at"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("jobs", schema=None) as batch_op:
        batch_op.drop_index(op.f("ix_jobs_status_created_at"))
        batch_op.drop_constraint(op.f("ck_jobs_attempts_non_negative"), type_="check")
        batch_op.drop_column("attempts")
        batch_op.drop_column("lease_owner")
        batch_op.drop_column("created_at")
