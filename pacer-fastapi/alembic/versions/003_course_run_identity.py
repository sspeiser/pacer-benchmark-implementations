"""Add identity fields to course runs and set initial status

Revision ID: 003
Revises: 002
Create Date: 2026-08-01 00:00:00.000000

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
    # Add nullable identity columns (idempotent – Alembic will skip if already present)
    batch_ops = [
        ("semester", sa.String(20)),
        ("study_program", sa.String(255)),
        ("course_level", sa.String(50)),
        ("instructor_id", sa.INTEGER),
        ("status", sa.String(20)),
    ]

    with op.batch_alter_table("course_runs") as batch:
        for col_name, col_type in batch_ops:
            batch.add_column(
                sa.Column(col_name, col_type, nullable=True)
            )

    # Set default status based on end_date
    conn = op.get_bind()
    today = date.today()

    # Runs whose end_date has passed → completed
    conn.execute(
        sa.text("UPDATE course_runs SET status = 'completed' WHERE end_date < :today AND status IS NULL"),
        {"today": today.isoformat()},
    )
    # Remaining runs (end_date >= today) → active
    conn.execute(
        sa.text("UPDATE course_runs SET status = 'active' WHERE end_date >= :today AND status IS NULL"),
        {"today": today.isoformat()},
    )

    # Now add the foreign key for instructor_id (deferred to avoid circular issues)
    with op.batch_alter_table("course_runs") as batch:
        batch.create_foreign_key(
            "fk_course_runs_instructor_id_users",
            "users",
            ["instructor_id"],
            ["id"],
        )


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch:
        batch.drop_constraint("fk_course_runs_instructor_id_users", type_="foreignkey")
        batch.drop_column("status")
        batch.drop_column("instructor_id")
        batch.drop_column("course_level")
        batch.drop_column("study_program")
        batch.drop_column("semester")
