"""job lease

Replaces the fixed "running for more than 20 minutes" staleness check with a lease that a
running job renews as it makes progress.

Revision ID: 0002
Revises: 0001
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The window the old check used; a job already running when this migration lands gets
# the lease it would have had under that rule.
_LEGACY_WINDOW = timedelta(minutes=20)


def upgrade() -> None:
    with op.batch_alter_table("jobs", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True)
        )

    jobs = sa.table(
        "jobs",
        sa.column("id", sa.Uuid()),
        sa.column("status", sa.String()),
        sa.column("started_at", sa.DateTime(timezone=True)),
        sa.column("lease_expires_at", sa.DateTime(timezone=True)),
    )
    bind = op.get_bind()
    running = bind.execute(
        sa.select(jobs.c.id, jobs.c.started_at).where(
            jobs.c.status == "running", jobs.c.started_at.is_not(None)
        )
    ).all()
    for row in running:
        started_at: datetime = row.started_at
        if started_at.tzinfo is None:  # SQLite hands back naive datetimes
            started_at = started_at.replace(tzinfo=UTC)
        bind.execute(
            sa.update(jobs)
            .where(jobs.c.id == row.id)
            .values(lease_expires_at=started_at + _LEGACY_WINDOW)
        )


def downgrade() -> None:
    with op.batch_alter_table("jobs", schema=None) as batch_op:
        batch_op.drop_column("lease_expires_at")
