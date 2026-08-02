"""Add staff_user_id and auto_enroll to course_runs

Revision ID: 003
Revises: 002
Create Date: 2026-07-23 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()

    # Add staff_user_id FK column
    conn.execute(
        sa.text(
            """
            ALTER TABLE course_runs
            ADD COLUMN staff_user_id INTEGER REFERENCES users(id)
            """
        )
    )

    # Add auto_enroll boolean column
    conn.execute(
        sa.text(
            """
            ALTER TABLE course_runs
            ADD COLUMN auto_enroll BOOLEAN DEFAULT 0 NOT NULL
            """
        )
    )

    # Add semester text column
    conn.execute(
        sa.text(
            """
            ALTER TABLE course_runs
            ADD COLUMN semester VARCHAR(20)
            """
        )
    )

    # Add needs_review boolean - existing rows get True so they need review
    conn.execute(
        sa.text(
            """
            ALTER TABLE course_runs
            ADD COLUMN needs_review BOOLEAN DEFAULT 1 NOT NULL
            """
        )
    )


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch:
        batch.drop_column("needs_review")
        batch.drop_column("semester")
        batch.drop_column("auto_enroll")
        batch.drop_column("staff_user_id")
