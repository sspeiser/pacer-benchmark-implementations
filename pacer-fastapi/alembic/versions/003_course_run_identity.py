"""Course runs become identity-bearing entities

Revision ID: 003
Revises: 002
Create Date: 2026-01-03 00:00:00.000000

Adds semester, study_program, course_level, instructor_id and status
columns to course_runs. Pre-existing runs get their status set based on
end_date vs today; identity attributes remain unset (Needs review).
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
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.add_column(sa.Column("semester", sa.String(20), nullable=True))
        batch_op.add_column(sa.Column("study_program", sa.String(50), nullable=True))
        batch_op.add_column(sa.Column("course_level", sa.String(50), nullable=True))
        batch_op.add_column(sa.Column("instructor_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("status", sa.String(20), nullable=False, server_default="active"))

    # Add FK constraint for instructor_id -> users.id (nullable, so no ON DELETE action needed)
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.create_foreign_key(
            "fk_course_runs_instructor_id_users",
            "users",
            ["instructor_id"],
            ["id"],
            ondelete="SET NULL",
        )

    # Set status for pre-existing runs based on end_date
    bind = op.get_bind()
    today = date.today()

    course_runs_tbl = sa.table(
        "course_runs",
        sa.column("id"),
        sa.column("end_date"),
        sa.column("status"),
    )

    # For SQLite, we need to compare dates properly
    # Set status: Completed if end_date < today, else Active
    result = bind.execute(
        course_runs_tbl.update()
        .where(course_runs_tbl.c.end_date < sa.bindparam("today", value=today.isoformat()))
        .values(status="completed")
    )

    print(f"[migration 003] Updated status for course runs ending before {today}")


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.drop_constraint("fk_course_runs_instructor_id_users", type_="foreignkey")
        batch_op.drop_column("status")
        batch_op.drop_column("instructor_id")
        batch_op.drop_column("course_level")
        batch_op.drop_column("study_program")
        batch_op.drop_column("semester")
