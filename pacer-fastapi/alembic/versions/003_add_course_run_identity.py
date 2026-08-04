"""add identity attributes to course_runs

Revision ID: 003
Revises: 002
Create Date: 2026-08-04 11:20:50.982944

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
    # Use batch mode for SQLite compatibility (adds columns and FK in one operation)
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.add_column(sa.Column("semester", sa.String(length=10), nullable=True))
        batch_op.add_column(sa.Column("study_program", sa.String(length=10), nullable=True))
        batch_op.add_column(sa.Column("course_level", sa.String(length=10), nullable=True))
        batch_op.add_column(
            sa.Column("instructor_id", sa.Integer(), nullable=True),
        )
        # Foreign key needs a name in batch mode for SQLite
        batch_op.create_foreign_key(
            "fk_course_runs_instructor_id_users",
            "users",
            ["instructor_id"],
            ["id"],
        )

    # Add status column with default for new rows (also needs batch mode)
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.add_column(
            sa.Column("status", sa.String(length=20), nullable=False, server_default="Active"),
        )

    # Set status based on end_date for existing runs: Completed if past, Active otherwise
    conn = op.get_bind()
    today = date.today()
    conn.execute(
        sa.text(
            """
            UPDATE course_runs
            SET status = 'Completed'
            WHERE end_date < :today AND status = 'Active'
            """,
        ),
        {"today": today},
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_course_runs_instructor_id_users", "course_runs", type_="foreignkey"
    )
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.drop_column("status")
        batch_op.drop_column("instructor_id")
        batch_op.drop_column("course_level")
        batch_op.drop_column("study_program")
        batch_op.drop_column("semester")