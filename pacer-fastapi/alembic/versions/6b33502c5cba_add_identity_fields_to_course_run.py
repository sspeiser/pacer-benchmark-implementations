"""add_identity_fields_to_course_run

Revision ID: 6b33502c5cba
Revises: 002
Create Date: 2026-07-30 18:37:05.408187

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '6b33502c5cba'
down_revision: Union[str, None] = '002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add new columns one at a time (SQLite-friendly)
    op.add_column(
        "course_runs",
        sa.Column("semester", sa.String(50), nullable=True),
    )
    op.add_column(
        "course_runs",
        sa.Column("study_program", sa.String(20), nullable=True),
    )
    op.add_column(
        "course_runs",
        sa.Column("course_level", sa.String(20), nullable=True),
    )
    op.add_column(
        "course_runs",
        sa.Column("instructor_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "course_runs",
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
    )

    # Backfill status for existing runs:
    # Completed if end_date has passed, Active otherwise.
    # This is a pure function of the run's dates — tied to no particular dataset.
    conn = op.get_bind()
    from datetime import date as _date

    today = _date.today()
    result = conn.execute(
        sa.text("SELECT id, end_date FROM course_runs")
    )
    rows = result.fetchall()
    for row in rows:
        run_id, end_date_str = row
        if end_date_str:
            try:
                end_d = _date.fromisoformat(end_date_str)
                if end_d < today:
                    conn.execute(
                        sa.text("UPDATE course_runs SET status = 'completed' WHERE id = :id"),
                        {"id": run_id},
                    )
            except (ValueError, TypeError):
                pass


def downgrade() -> None:
    op.drop_column("course_runs", "status")
    op.drop_column("course_runs", "instructor_id")
    op.drop_column("course_runs", "course_level")
    op.drop_column("course_runs", "study_program")
    op.drop_column("course_runs", "semester")
