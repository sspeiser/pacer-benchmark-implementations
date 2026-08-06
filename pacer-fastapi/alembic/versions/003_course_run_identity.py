"""Add identity-bearing fields to course runs

Revision ID: 003
Revises: 002
Create Date: 2026-08-01 00:00:00.000000

Adds semester, study_program, course_level, instructor_id, and status columns
to the course_runs table. Pre-existing runs get their status set (Completed if
end_date is in the past, Active otherwise) and identity attributes left NULL.
"""
from __future__ import annotations

from datetime import datetime
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NOW = datetime.utcnow()


def upgrade() -> None:
    # Add new columns to course_runs - all in one batch to handle SQLite renames correctly
    with op.batch_alter_table("course_runs") as batch:
        batch.add_column(sa.Column("semester", sa.String(9), nullable=True))
        batch.add_column(sa.Column("study_program", sa.String(10), nullable=True))
        batch.add_column(sa.Column("course_level", sa.String(10), nullable=True))
        batch.add_column(sa.Column("instructor_id", sa.Integer(), nullable=True, server_default=None))
        batch.add_column(sa.Column("status", sa.String(10), nullable=False, server_default="active"))

    # Add foreign key for instructor_id -> users.id (separate batch)
    with op.batch_alter_table("course_runs") as batch:
        batch.create_foreign_key(
            "fk_course_runs_instructor_id_users",
            local_cols=["instructor_id"],
            remote_table="users",
            remote_cols=["id"],
        )

    # Set status for pre-existing runs: Completed if end_date is in the past, else Active
    conn = op.get_bind()
    conn.execute(
        sa.text(
            "UPDATE course_runs SET status = 'completed' "
            "WHERE end_date < :today AND COALESCE(status, '') = ''"
        ),
        {"today": NOW.strftime("%Y-%m-%d")},
    )
    # Ensure any other runs have active status (already set via server_default)
    conn.execute(
        sa.text(
            "UPDATE course_runs SET status = 'active' WHERE COALESCE(status, '') = ''"
        ),
    )


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch:
        batch.drop_constraint("fk_course_runs_instructor_id_users", type_="foreignkey")
        batch.drop_column("status")
        batch.drop_column("instructor_id")
        batch.drop_column("course_level")
        batch.drop_column("study_program")
        batch.drop_column("semester")
