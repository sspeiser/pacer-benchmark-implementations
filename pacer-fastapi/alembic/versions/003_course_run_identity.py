"""Add identity attributes to course runs

Revision ID: 003
Revises: 002
Create Date: 2026-08-01 00:00:00.000000

Adds semester, study_program, course_level, instructor_id and status to
course_runs.  Sets existing runs' status based on their end date (Completed
if already passed, Active otherwise).  Leaves identity attributes NULL so
they start as "Needs review".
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
    with op.batch_alter_table("course_runs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("semester", sa.String(20), nullable=True))
        batch_op.add_column(sa.Column("study_program", sa.String(20), nullable=True))
        batch_op.add_column(sa.Column("course_level", sa.String(20), nullable=True))
        batch_op.add_column(sa.Column("instructor_id", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("status", sa.String(20), nullable=False, server_default="active")
        )

    # Backfill status for any row that ended before today.
    conn = op.get_bind()
    today = date.today()
    conn.execute(
        sa.text(
            """
            UPDATE course_runs
            SET status = CASE
                WHEN end_date < :today THEN 'completed'
                ELSE 'active'
            END
            WHERE (status IN ('', 'active') OR status IS NULL)
            """
        ),
        {"today": today.isoformat()},
    )


def downgrade() -> None:
    with op.batch_alter_table("course_runs", schema=None) as batch_op:
        batch_op.drop_column("status")
        batch_op.drop_column("instructor_id")
        batch_op.drop_column("course_level")
        batch_op.drop_column("study_program")
        batch_op.drop_column("semester")
