"""Add the terminal submission cleanup index.

Revision ID: 007
Revises: 006
Create Date: 2026-12-04

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "007"
down_revision: str | None = "006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Terminal jobs created before finished_at was always set need a safe
    # expiry baseline. Queued and running jobs intentionally remain untouched.
    op.execute(
        """
        UPDATE submission_jobs
        SET finished_at = updated_at
        WHERE status IN ('succeeded', 'failed')
          AND finished_at IS NULL
        """
    )
    op.create_index(
        "ix_submission_jobs_terminal_finished",
        "submission_jobs",
        ["status", "finished_at"],
        unique=False,
        postgresql_where=sa.text("status IN ('succeeded', 'failed')"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_submission_jobs_terminal_finished",
        table_name="submission_jobs",
    )
