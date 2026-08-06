"""Add identity attributes and status to course runs

Revision ID: 003
Revises: 002
Create Date: 2026-08-06 00:00:00.000000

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


def upgrade() -> None:
    # Add new columns to course_runs
    op.add_column("course_runs", sa.Column("semester", sa.String(50), nullable=True))
    op.add_column("course_runs", sa.Column("study_program", sa.String(20), nullable=True))
    op.add_column("course_runs", sa.Column("course_level", sa.String(20), nullable=True))
    op.add_column("course_runs", sa.Column("instructor_id", sa.Integer(), nullable=True))

    # The status column needs a server_default so new rows get 'active'
    op.add_column(
        "course_runs",
        sa.Column("status", sa.String(20), server_default="active", nullable=False),
    )

    # Migration data handling:
    # Set status to 'Completed' if the run's end_date has ended, otherwise keep 'Active'.
    conn = op.get_bind()
    today = date.today().isoformat()

    # Runs that have ended: set status to completed
    conn.execute(
        sa.text(
            "UPDATE course_runs SET status = :completed WHERE end_date < :today"
        ),
        {"completed": "completed", "today": today},
    )

    # Any remaining runs (where end_date >= today) keep 'active'
    conn.execute(
        sa.text(
            "UPDATE course_runs SET status = :active WHERE status IS NULL"
        ),
        {"active": "active"},
    )


def downgrade() -> None:
    op.drop_column("course_runs", "semester")
    op.drop_column("course_runs", "study_program")
    op.drop_column("course_runs", "course_level")
    op.drop_column("course_runs", "instructor_id")
    op.drop_column("course_runs", "status")
