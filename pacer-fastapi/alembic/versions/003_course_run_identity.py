"""add course run identity attributes and status

Revision ID: 003
Revises: 002
Create Date: 2026-07-31 00:00:00.000000

"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: str | None = "002"
branch_labels: str | list[str] | None = None
depends_on: str | list[str] | None = None


def upgrade() -> None:
    # Add identity attribute columns to course_runs (all nullable)
    try:
        with op.batch_alter_table("course_runs") as batch:
            batch.add_column(sa.Column("semester", sa.String(20), nullable=True))
            batch.add_column(sa.Column("study_program", sa.String(20), nullable=True))
            batch.add_column(sa.Column("course_level", sa.String(20), nullable=True))
            batch.add_column(
                sa.Column(
                    "instructor_id",
                    sa.Integer(),
                    sa.ForeignKey("users.id", name="fk_course_runs_instructor_id_users"),
                    nullable=True,
                )
            )
            batch.add_column(
                sa.Column("status", sa.String(20), nullable=False, server_default="active")
            )
    except Exception:
        pass  # Columns may already exist from a previous partial run

    # Backfill status: completed if end_date has passed, active otherwise
    op.execute(
        sa.text(
            "UPDATE course_runs SET status = 'completed' "
            "WHERE end_date < date('now') AND status = 'active'"
        )
    )


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch:
        batch.drop_column("status")
        batch.drop_column("instructor_id")
        batch.drop_column("course_level")
        batch.drop_column("study_program")
        batch.drop_column("semester")
