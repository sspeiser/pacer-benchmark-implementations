"""Course runs become identity-bearing entities

Revision ID: 003
Revises: 002
Create Date: 2026-02-15 00:00:00.000000

Adds semester, study_program, course_level, instructor_id and status columns
to course_runs. Sets status for existing runs based on their end_date:
  - Completed if end_date is in the past
  - Active otherwise
Leaves identity attributes (semester, study_program, course_level, instructor_id)
unset for all existing runs.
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
    # Use batch mode for SQLite compatibility
    with op.batch_alter_table("course_runs") as batch_op:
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
        batch_op.create_foreign_key(
            "fk_course_runs_instructor_id_users",
            "users",
            ["instructor_id"],
            ["id"],
            ondelete="SET NULL",
        )

    # Set status for existing runs based on end_date
    conn = op.get_bind()
    if conn.dialect.name == "sqlite":
        result = conn.execute(
            sa.text(
                """
                UPDATE course_runs
                SET status = 'completed'
                WHERE end_date < date('now', '-0 days') AND status = 'active'
                """
            )
        )
    else:
        result = conn.execute(
            sa.text(
                """
                UPDATE course_runs
                SET status = 'completed'
                WHERE end_date < CURRENT_DATE AND status = 'active'
                """
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.drop_constraint(
            "fk_course_runs_instructor_id_users", type_="foreignkey"
        )
        batch_op.drop_column("status")
        batch_op.drop_column("instructor_id")
        batch_op.drop_column("course_level")
        batch_op.drop_column("study_program")
        batch_op.drop_column("semester")
