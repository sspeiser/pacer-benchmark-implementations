"""Add identity attributes and status to course runs

Revision ID: 003
Revises: 002
Create Date: 2026-08-01 00:00:00.000000

"""
from __future__ import annotations

import os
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
    # Add new columns to course_runs (batch mode for SQLite)
    with op.batch_alter_table("course_runs") as batch:
        batch.add_column(sa.Column("semester", sa.String(20), nullable=True))
        batch.add_column(sa.Column("study_program", sa.String(20), nullable=True))
        batch.add_column(sa.Column("course_level", sa.String(20), nullable=True))
        batch.add_column(sa.Column("instructor_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("status", sa.String(20), server_default="active", nullable=False))

    # date-fence migration: mark runs completed if end_date is in the past.
    today = date.today().isoformat()

    conn = op.get_bind()
    conn.execute(
        sa.text(
            """
            UPDATE course_runs
            SET status = 'completed'
            WHERE end_date < :today
            """
        ),
        {"today": today},
    )


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch:
        batch.drop_column("status")
        batch.drop_column("instructor_id")
        batch.drop_column("course_level")
        batch.drop_column("study_program")
        batch.drop_column("semester")
