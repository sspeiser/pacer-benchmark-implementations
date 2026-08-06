"""Course runs become identity-bearing entities

Revision ID: 003
Revises: 002
Create Date: 2026-07-24 00:00:00.000000

Add semester, study_program, course_level, instructor_id and status to course_runs.
Set status on existing runs: Completed if end_date has passed, Active otherwise.
Leave identity attributes unset (NULL) for pre-existing data.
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
    # Add identity columns to course_runs (all nullable — no fabrication)
    with op.batch_alter_table("course_runs") as batch:
        batch.add_column(sa.Column("semester", sa.String(10), nullable=True))
        batch.add_column(sa.Column("study_program", sa.String(20), nullable=True))
        batch.add_column(sa.Column("course_level", sa.String(20), nullable=True))
        batch.add_column(sa.Column("instructor_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("status", sa.String(20), nullable=True))

    # Add FK for instructor_id → users.id (idempotent if column already has it)
    try:
        with op.batch_alter_table("course_runs") as batch:
            batch.create_foreign_key(
                "fk_course_runs_instructor_id_users",
                "users",
                ["instructor_id"],
                ["id"],
            )
    except Exception:
        pass  # idempotent

    # Set status on existing runs: Completed if end_date < today, else Active
    conn = op.get_bind()
    today = date.today().isoformat()
    conn.execute(
        sa.text("""
            UPDATE course_runs
            SET status = CASE
                WHEN end_date < :today THEN 'completed'
                ELSE 'active'
            END
            WHERE status IS NULL
        """),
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
