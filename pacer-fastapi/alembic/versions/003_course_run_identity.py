"""Add identity attributes to course runs

Revision ID: 003
Revises: 002
Create Date: 2026-01-15 00:00:00.000000

Adds semester, study_program, course_level, instructor_id and status columns
to the course_runs table. Pre-existing runs get status set based on their
end_date (Completed if ended, Active otherwise). Identity attributes are left
unset so they show as Needs review until filled in via the UI.
"""
from __future__ import annotations

from datetime import date

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Use batch mode for SQLite compatibility (ALTER not directly supported)
    with op.batch_alter_table("course_runs", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("semester", sa.String(20), nullable=True),
        )
        batch_op.add_column(
            sa.Column("study_program", sa.String(20), nullable=True),
        )
        batch_op.add_column(
            sa.Column("course_level", sa.String(20), nullable=True),
        )
        batch_op.add_column(
            sa.Column("instructor_id", sa.Integer(), nullable=True),
        )
        batch_op.add_column(
            sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        )
        # Add foreign key for instructor (batch mode handles this on SQLite)
        batch_op.create_foreign_key(
            "fk_course_runs_instructor_id_users",
            "users",
            ["instructor_id"],
            ["id"],
        )

    # Set status based on end_date: Completed if the run's offering period
    # has already ended, Active otherwise. This is a pure function of the
    # existing start and end dates, tied to no particular dataset.
    conn = op.get_bind()
    today = date.today()
    conn.execute(
        sa.text(
            "UPDATE course_runs SET status = 'completed' WHERE end_date < :today AND status = 'active'"
        ),
        {"today": today.isoformat()},
    )


def downgrade() -> None:
    with op.batch_alter_table("course_runs", schema=None) as batch_op:
        batch_op.drop_constraint(
            "fk_course_runs_instructor_id_users", type_="foreignkey"
        )
        batch_op.drop_column("status")
        batch_op.drop_column("instructor_id")
        batch_op.drop_column("course_level")
        batch_op.drop_column("study_program")
        batch_op.drop_column("semester")
