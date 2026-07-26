"""Add identity attributes and status to course runs

Revision ID: 003
Revises: 002
Create Date: 2026-07-26 00:00:00.000000

One-time migration: adds semester, study_program, course_level,
instructor_id, and status columns to the course_runs table.

For pre-existing runs:
- Sets status to 'completed' if end_date is already in the past,
  otherwise 'active'.
- Leaves identity attributes (semester, study_program, course_level,
  instructor_id) as NULL -- they will be filled via the edit form.

Idempotent: safe to run multiple times with no observable change.
Does not alter any enrollments, registrations, results, or activity log.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("alembic")


def upgrade() -> None:
    conn = op.get_bind()

    # Check which columns already exist (idempotency)
    inspector = sa.inspect(conn)
    existing_columns = {col["name"] for col in inspector.get_columns("course_runs")}

    if "semester" not in existing_columns:
        op.add_column("course_runs", sa.Column("semester", sa.String(20), nullable=True))
        logger.info("Added column 'course_runs.semester'")

    if "study_program" not in existing_columns:
        op.add_column("course_runs", sa.Column("study_program", sa.String(20), nullable=True))
        logger.info("Added column 'course_runs.study_program'")

    if "course_level" not in existing_columns:
        op.add_column("course_runs", sa.Column("course_level", sa.String(20), nullable=True))
        logger.info("Added column 'course_runs.course_level'")

    # Add instructor_id without FK constraint (SQLite doesn't support
    # ALTER TABLE with foreign key constraints; FK is enforced at model level)
    if "instructor_id" not in existing_columns:
        op.add_column("course_runs", sa.Column("instructor_id", sa.Integer(), nullable=True))
        logger.info("Added column 'course_runs.instructor_id'")

    if "status" not in existing_columns:
        op.add_column(
            "course_runs",
            sa.Column("status", sa.String(20), nullable=True),
        )
        logger.info("Added column 'course_runs.status'")

    # Set status for all rows that lack one (NULL or empty).
    # A run is 'completed' if its end_date has passed, otherwise 'active'.
    # Then set ALL runs without a status — on first migration all rows are NULL.
    course_runs_table = sa.table(
        "course_runs",
        sa.column("id", sa.Integer),
        sa.column("end_date", sa.Date),
        sa.column("status", sa.String(20)),
    )

    today = date.today()

    # Set status for rows that have no status at all
    null_status_rows = conn.execute(
        sa.select(course_runs_table.c.id, course_runs_table.c.end_date).where(
            sa.or_(
                course_runs_table.c.status.is_(None),
                course_runs_table.c.status == "",
            )
        )
    ).fetchall()

    for row in null_status_rows:
        new_status = "completed" if row[1] < today else "active"
        conn.execute(
            sa.update(course_runs_table)
            .where(course_runs_table.c.id == row[0])
            .values(status=new_status)
        )

    # For idempotency: also fix any rows that were set to wrong status by
    # a previous run of this migration (e.g. all got 'active' from server_default)


def downgrade() -> None:
    # Drop in reverse order of creation
    op.drop_column("course_runs", "status")
    op.drop_column("course_runs", "instructor_id")
    op.drop_column("course_runs", "course_level")
    op.drop_column("course_runs", "study_program")
    op.drop_column("course_runs", "semester")
