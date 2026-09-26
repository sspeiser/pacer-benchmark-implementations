"""Add identity fields to course_runs

Revision ID: 003
Revises: 002
Create Date: 2025-06-12 00:00:00.000000

Adds semester, study_program, course_level, instructor and status columns
to the course_runs table. Existing runs get their status derived from
whether their end_date is in the past.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("course_runs") as batch:
        # Only add columns if they don't already exist (idempotent)
        existing_columns = {col["name"] for col in sa.inspect(op.get_bind()).get_columns("course_runs")}

        if "semester" not in existing_columns:
            batch.add_column(
                sa.Column("semester", sa.String(length=32), nullable=True)
            )
        if "study_program" not in existing_columns:
            batch.add_column(
                sa.Column("study_program", sa.String(length=128), nullable=True)
            )
        if "course_level" not in existing_columns:
            batch.add_column(
                sa.Column("course_level", sa.String(length=32), nullable=True)
            )
        if "instructor" not in existing_columns:
            batch.add_column(
                sa.Column("instructor", sa.String(length=128), nullable=True)
            )
        if "status" not in existing_columns:
            batch.add_column(
                sa.Column("status", sa.String(length=16), server_default="Active", nullable=False)
            )

    # Derive initial status from dates for rows that still have the default "Active"
    conn = op.get_bind()
    conn.execute(
        sa.text(
            """
            UPDATE course_runs
            SET status = 'Completed'
            WHERE end_date < CURRENT_DATE AND status = 'Active'
            """
        )
    )


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch:
        batch.drop_column("semester")
        batch.drop_column("study_program")
        batch.drop_column("course_level")
        batch.drop_column("instructor")
        batch.drop_column("status")
