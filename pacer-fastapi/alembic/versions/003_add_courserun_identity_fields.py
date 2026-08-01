"""add courserun identity fields

Revision ID: 003
Revises: 002
Create Date: 2026-08-01 00:00:00.000000

"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: str | None = "002"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    connection = op.get_bind()

    # Check current columns to make migration idempotent
    inspector = sa.inspect(connection)
    columns = {col["name"] for col in inspector.get_columns("course_runs")}

    if "semester" not in columns:
        op.add_column(
            "course_runs",
            sa.Column("semester", sa.String(20), nullable=True),
        )
    if "study_program" not in columns:
        op.add_column(
            "course_runs",
            sa.Column("study_program", sa.String(20), nullable=True),
        )
    if "course_level" not in columns:
        op.add_column(
            "course_runs",
            sa.Column("course_level", sa.String(20), nullable=True),
        )
    if "instructor_id" not in columns:
        # Note: FK constraint omitted for SQLite compatibility (ALTER of constraints
        # not supported). The model-level FK is sufficient for ORM behavior.
        op.add_column(
            "course_runs",
            sa.Column("instructor_id", sa.Integer(), nullable=True),
        )
    if "status" not in columns:
        # Default to 'active'; will be updated below based on end_date
        op.add_column(
            "course_runs",
            sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        )

    # Set status for pre-existing runs:
    # If end_date has passed, mark as completed; otherwise active.
    # Use raw SQL for idempotency — only update rows where status is the default.
    course_runs = sa.table(
        "course_runs",
        sa.column("id"),
        sa.column("end_date"),
        sa.column("status"),
    )

    # Try to get today's date; on SQLite we use a string comparison with YYYY-MM-DD format
    from datetime import date
    today = date.today().isoformat()

    op.execute(
        sa.update(course_runs)
        .where(
            sa.and_(
                course_runs.c.end_date < today,
                course_runs.c.status == "active",  # Only default 'active' rows
            )
        )
        .values(status="completed")
    )


def downgrade() -> None:
    op.drop_column("course_runs", "status")
    op.drop_column("course_runs", "instructor_id")
    op.drop_column("course_runs", "course_level")
    op.drop_column("course_runs", "study_program")
    op.drop_column("course_runs", "semester")
