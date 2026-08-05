"""Add identity attributes to course runs

Revision ID: 003
Revises: 002
Create Date: 2026-03-15 00:00:00.000000

Adds semester, study_program, course_level, instructor_id and status columns
to the course_runs table. Existing runs get their status set based on whether
their end_date has passed (Completed if past, Active if future/present).
Identity attributes are left unset so they show as "Needs review".
"""
from __future__ import annotations

from datetime import date
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


NEW_COLUMNS = [
    sa.Column("semester", sa.String(20), nullable=True),
    sa.Column("study_program", sa.String(20), nullable=True),
    sa.Column("course_level", sa.String(20), nullable=True),
    sa.Column("instructor_id", sa.Integer(), nullable=True),
    sa.Column("status", sa.String(20), nullable=False, server_default="active"),
]


def _columns_exist(inspector: sa.inspect, table_name: str) -> set[str]:
    return {col["name"] for col in inspector.get_columns(table_name)}


def _add_column_safely(name: str, column: sa.Column) -> None:
    """Add a column only if it doesn't already exist."""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing = _columns_exist(inspector, "course_runs")
    if name not in existing:
        with op.batch_alter_table("course_runs", schema=None) as batch_op:
            batch_op.add_column(column)


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)

    if "course_runs" not in inspector.get_table_names():
        return

    existing_columns = _columns_exist(inspector, "course_runs")
    status_col_exists = "status" in existing_columns

    # Check if all new columns already exist (idempotent)
    all_present = all(
        col.name in existing_columns for col in NEW_COLUMNS
    )
    if all_present and status_col_exists:
        print("Migration 003 already applied. Skipping.")
        return

    # Add new columns
    _add_column_safely("semester", sa.Column("semester", sa.String(20), nullable=True))
    _add_column_safely("study_program", sa.Column("study_program", sa.String(20), nullable=True))
    _add_column_safely("course_level", sa.Column("course_level", sa.String(20), nullable=True))
    _add_column_safely("instructor_id", sa.Column("instructor_id", sa.Integer(), nullable=True))
    if not status_col_exists:
        _add_column_safely(
            "status", sa.Column("status", sa.String(20), nullable=False, server_default="active")
        )

    # Set FK for instructor_id (if table allows it)
    try:
        with op.batch_alter_table("course_runs", schema=None) as batch_op:
            batch_op.create_foreign_key(
                "fk_course_runs_instructor_id_users",
                "users", ["instructor_id"], ["id"],
                ondelete="SET NULL",
            )
    except Exception:
        pass  # FK may already exist

    # Set status for existing runs: Completed if end_date passed, Active otherwise
    today = date.today()
    results = conn.execute(
        sa.text("SELECT id, start_date, end_date FROM course_runs")
    ).fetchall()

    for row in results:
        run_id, start_dt, end_dt = row
        if isinstance(start_dt, str):
            start_dt = date.fromisoformat(start_dt)
        if isinstance(end_dt, str):
            end_dt = date.fromisoformat(end_dt)

        if end_dt <= today:
            new_status = "completed"
        else:
            new_status = "active"

        conn.execute(
            sa.text("UPDATE course_runs SET status = :status_val WHERE id = :run_id").bindparams(
                status_val=new_status, run_id=run_id
            )
        )


def downgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)

    if "course_runs" not in inspector.get_table_names():
        return

    existing_columns = _columns_exist(inspector, "course_runs")

    with op.batch_alter_table("course_runs", schema=None) as batch_op:
        for col_name in ["instructor_id", "course_level", "study_program", "semester"]:
            if col_name in existing_columns:
                try:
                    batch_op.drop_column(col_name)
                except Exception:
                    pass
