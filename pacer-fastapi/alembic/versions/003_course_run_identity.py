"""Add identity-bearing attributes to course_run entity

Adds semester, study_program, course_level, instructor_id, and status columns.
Migration is idempotent: sets date-based status defaults while leaving other
identity fields NULL for review.

Revision ID: 003
Revises: 002
Create Date: 2026-09-20 00:00:00.000000

"""
from __future__ import annotations

import datetime
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table_column(table_name: str, column_name: str) -> bool:
    """Check if a table has a specific column."""
    import sqlalchemy as sa
    conn = op.get_bind()
    result = conn.execute(
        sa.text("SELECT 1 FROM pragma_table_info(:tbl) WHERE name = :col LIMIT 1"),
        {"tbl": table_name, "col": column_name},
    )
    return result.fetchone() is not None


def upgrade() -> None:
    conn = op.get_bind()

    # Check if migration already partially applied (e.g. after failure)
    status_exists = _has_table_column("course_runs", "status")

    # Add semester column if not exists
    if not _has_table_column("course_runs", "semester"):
        with op.batch_alter_table("course_runs") as batch:
            batch.add_column(sa.Column("semester", sa.String(length=9), nullable=True))

    # Add study_program column if not exists
    if not _has_table_column("course_runs", "study_program"):
        with op.batch_alter_table("course_runs") as batch:
            batch.add_column(
                sa.Column("study_program", sa.String(length=255), nullable=True)
            )

    # Add course_level column if not exists
    if not _has_table_column("course_runs", "course_level"):
        with op.batch_alter_table("course_runs") as batch:
            batch.add_column(sa.Column("course_level", sa.String(length=50), nullable=True))

    # Add instructor_id column if not exists
    if not _has_table_column("course_runs", "instructor_id"):
        with op.batch_alter_table("course_runs") as batch:
            batch.add_column(sa.Column("instructor_id", sa.Integer(), nullable=True))

    # Add FK for instructor_id in separate batch (SQLite requires batch mode)
    # Only add FK if there isn't already an FK on instructor_id
    conn = op.get_bind()
    fk_check = conn.execute(
        sa.text("SELECT count(*) FROM pragma_foreign_key_list('course_runs') WHERE `from` = 'instructor_id'"),
    )
    has_instructor_fk = fk_check.fetchone()[0] > 0
    if not has_instructor_fk:
        with op.batch_alter_table("course_runs") as batch:
            batch.create_foreign_key(
                "fk_course_runs_instructor_id_users",
                "users",
                ["instructor_id"],
                ["id"],
                ondelete="SET NULL",
            )

    # Add status column if not exists - use raw SQL to avoid batch issues
    if not _has_table_column("course_runs", "status"):
        op.execute(
            sa.text(
                "ALTER TABLE course_runs ADD COLUMN status VARCHAR(20) NOT NULL DEFAULT 'planned'"
            )
        )

    # Apply date-based status defaults for existing rows
    now = datetime.datetime.now(datetime.timezone.utc)
    today = now.date()

    result = conn.execute(
        sa.text("SELECT id, start_date, end_date FROM course_runs")
    ).fetchall()

    for row_id, start_date, end_date in result:
        # Handle both date and datetime objects from SQLite
        if isinstance(start_date, str):
            s_date = datetime.datetime.strptime(
                start_date, "%Y-%m-%d"
            ).date()
        elif hasattr(start_date, "date"):
            s_date = start_date.date()
        else:
            s_date = None

        if isinstance(end_date, str):
            e_date = datetime.datetime.strptime(
                end_date, "%Y-%m-%d"
            ).date()
        elif hasattr(end_date, "date"):
            e_date = end_date.date()
        else:
            e_date = None

        if e_date and e_date < today:
            # Run has ended -> completed
            status = "completed"
        elif s_date and s_date > today:
            # Run hasn't started yet -> planned
            status = "planned"
        else:
            # Run is ongoing (start <= today <= end, or one bound is missing) -> active
            status = "active"

        conn.execute(
            sa.text("UPDATE course_runs SET status = :status WHERE id = :id"),
            {"status": status, "id": row_id},
        )


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch:
        batch.drop_constraint(
            "fk_course_runs_instructor_id_users",
            type_="foreignkey",
        )
        batch.drop_column("status")
        batch.drop_column("instructor_id")
        batch.drop_column("course_level")
        batch.drop_column("study_program")
        batch.drop_column("semester")
