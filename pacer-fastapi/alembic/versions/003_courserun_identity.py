"""Course runs gain identity attributes and status

Revision ID: 003
Revises: 002
Create Date: 2026-01-15 00:00:00.000000

Add semester, study_program, course_level, instructor_id, and status columns
to the course_runs table. Pre-existing runs get their status derived from
existing dates (Completed if end_date is in the past, Active otherwise).
Identity attributes are left unset so they surface as Needs review.
"""
from __future__ import annotations

from datetime import date

import sqlalchemy as sa
from alembic import op

revision: str = "003"
down_revision: str | None = "002"
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    # Add new columns to course_runs
    op.add_column(
        "course_runs",
        sa.Column("semester", sa.String(10), nullable=True, server_default=None),
    )
    op.add_column(
        "course_runs",
        sa.Column("study_program", sa.String(20), nullable=True, server_default=None),
    )
    op.add_column(
        "course_runs",
        sa.Column("course_level", sa.String(20), nullable=True, server_default=None),
    )
    op.add_column(
        "course_runs",
        sa.Column("instructor_id", sa.Integer(), nullable=True, server_default=None),
    )
    # Add status column with a default so the ALTER works on existing rows
    op.add_column(
        "course_runs",
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
    )

    conn = op.get_bind()
    result = conn.execute(sa.text("SELECT id, end_date FROM course_runs"))
    for row in result.fetchall():
        run_id, end_dt = row[0], row[1]
        today = date.today()
        # end_dt could be a string depending on how SQLite returns it
        if isinstance(end_dt, str):
            parts = end_dt.split("-")
            end_dt = date(int(parts[0]), int(parts[1]), int(parts[2]))
        new_status = "completed" if end_dt < today else "active"
        conn.execute(
            sa.text("UPDATE course_runs SET status = :status WHERE id = :id"),
            {"status": new_status, "id": run_id},
        )


def downgrade() -> None:
    op.drop_column("course_runs", "status")
    op.drop_column("course_runs", "instructor_id")
    op.drop_column("course_runs", "course_level")
    op.drop_column("course_runs", "study_program")
    op.drop_column("course_runs", "semester")
