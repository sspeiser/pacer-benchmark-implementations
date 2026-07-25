"""Add course run identity attributes

Revision ID: 003
Revises: 002
Create Date: 2026-07-25 00:00:00.000000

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
    with op.batch_alter_table("course_runs") as batch:
        batch.add_column(sa.Column("semester", sa.String(20), nullable=True))
        batch.add_column(sa.Column("study_program", sa.String(50), nullable=True))
        batch.add_column(sa.Column("course_level", sa.String(50), nullable=True))
        batch.add_column(
            sa.Column("instructor_id", sa.Integer(), sa.ForeignKey("users.id", name="fk_course_runs_instructor_id"), nullable=True)
        )
        batch.add_column(sa.Column("status", sa.String(20), nullable=False, server_default="active"))

    # Set status based on end_date: if end_date has passed, mark as Completed
    conn = op.get_bind()
    today = date.today()

    # Update existing runs with status based on end_date
    conn.execute(
        sa.text(
            """
            UPDATE course_runs
            SET status = CASE
                WHEN end_date < :today THEN 'completed'
                ELSE 'active'
            END
            """
        ),
        {"today": today},
    )

    conn.commit()


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch:
        batch.drop_column("semester")
        batch.drop_column("study_program")
        batch.drop_column("course_level")
        batch.drop_column("instructor_id")
        batch.drop_column("status")
