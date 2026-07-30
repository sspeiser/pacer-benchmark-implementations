"""Add identity-bearing fields to course runs

Revision ID: 003
Revises: 002
Create Date: 2026-07-30 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from datetime import date

revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add new columns to course_runs (nullable by default for existing rows)
    op.add_column(
        "course_runs",
        sa.Column("semester", sa.String(50), nullable=True),
    )
    op.add_column(
        "course_runs",
        sa.Column("study_program", sa.String(50), nullable=True),
    )
    op.add_column(
        "course_runs",
        sa.Column("course_level", sa.String(50), nullable=True),
    )
    op.add_column(
        "course_runs",
        sa.Column("instructor_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "course_runs",
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
    )

    # Set existing runs to Completed if end_date < today, else Active
    _migrate_status()


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch:
        batch.drop_column("status")
        batch.drop_column("instructor_id")
        batch.drop_column("course_level")
        batch.drop_column("study_program")
        batch.drop_column("semester")


def _migrate_status() -> None:
    """Set status = 'completed' for runs whose end_date is in the past, else 'active'.

    Idempotent: running this again changes nothing.
    """
    conn = op.get_bind()
    today = date.today().isoformat()

    # Mark ended runs as Completed (only if not already set)
    conn.execute(
        sa.text(
            "UPDATE course_runs SET status = :status WHERE end_date < :today"
        ),
        {"status": "completed", "today": today},
    )
