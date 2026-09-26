"""Course runs become identity-bearing entities

Revision ID: 003
Revises: 002
Create Date: 2026-08-01 00:00:00.000000

Add semester, study_program, course_level, instructor_id, and status columns
to course_runs. Set status for existing runs based on end_date.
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
    # Add new columns - all nullable except status which has a default
    with op.batch_alter_table("course_runs") as batch:
        batch.add_column(
            sa.Column("semester", sa.String(9), nullable=True)
        )
        batch.add_column(
            sa.Column("study_program", sa.String(10), nullable=True)
        )
        batch.add_column(
            sa.Column("course_level", sa.String(10), nullable=True)
        )
        batch.add_column(
            sa.Column("instructor_id", sa.Integer(), nullable=True)
        )
        # Status column with default 'active' but we'll set it based on dates
        batch.add_column(
            sa.Column("status", sa.String(10), nullable=False, server_default="active")
        )

    # Add foreign key for instructor
    with op.batch_alter_table("course_runs") as batch:
        batch.create_foreign_key(
            "fk_course_runs_instructor_id_users",
            "users",
            ["instructor_id"],
            ["id"],
            ondelete="SET NULL"
        )

    # Set status for existing runs: Completed if end_date has passed, Active otherwise
    # Using current date comparison - runs with end_date before today get 'completed'
    conn = op.get_bind()
    result = conn.execute(
        sa.text(
            """
            SELECT id, end_date FROM course_runs
            WHERE status = 'active'
            """
        )
    ).fetchall()

    from datetime import date
    today = date.today()

    for row_id, end_date in result:
        if isinstance(end_date, str):
            # Handle string dates from SQLite
            parts = end_date.split("-")
            end_dt = date(int(parts[0]), int(parts[1]), int(parts[2]))
        else:
            end_dt = end_date

        if end_dt < today:
            conn.execute(
                sa.text(
                    "UPDATE course_runs SET status = 'completed' WHERE id = :id"
                ),
                {"id": row_id},
            )


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch:
        batch.drop_constraint("fk_course_runs_instructor_id_users", type_="foreignkey")
        batch.drop_column("status")
        batch.drop_column("instructor_id")
        batch.drop_column("course_level")
        batch.drop_column("study_program")
        batch.drop_column("semester")
