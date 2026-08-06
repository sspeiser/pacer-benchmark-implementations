"""Course runs become identity-bearing entities

Revision ID: 003
Revises: 002
Create Date: 2026-08-01 00:00:00.000000

Adds semester, study_program, course_level, instructor_id, and status columns
to course_runs table. Pre-existing runs get their status set based on whether
the end_date has passed; identity attributes are left unset (NULL).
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
    with op.batch_alter_table("course_runs") as batch:
        batch.add_column(sa.Column("semester", sa.String(20), nullable=True))
        batch.add_column(sa.Column("study_program", sa.String(20), nullable=True))
        batch.add_column(sa.Column("course_level", sa.String(20), nullable=True))
        batch.add_column(sa.Column("instructor_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("status", sa.String(20), nullable=False, server_default="active"))

    # Add foreign key for instructor_id -> users.id
    with op.batch_alter_table("course_runs") as batch:
        batch.create_foreign_key(
            "fk_course_runs_instructor_id_users",
            "users",
            ["instructor_id"],
            ["id"],
        )

    # Set status based on end_date for existing runs
    conn = op.get_bind()
    today = date.today().isoformat()
    # Completed: end_date < today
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
    # Active: end_date >= today (default is already 'active', but be explicit)
    conn.execute(
        sa.text(
            """
            UPDATE course_runs
            SET status = 'active'
            WHERE end_date >= :today AND status = 'active'
            """
        ),
        {"today": today},
    )


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch:
        batch.drop_constraint("fk_course_runs_instructor_id_users", type_="foreignkey")
        batch.drop_column("status")
        batch.drop_column("instructor_id")
        batch.drop_column("course_level")
        batch.drop_column("study_program")
        batch.drop_column("semester")
