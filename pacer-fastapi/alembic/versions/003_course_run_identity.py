"""Course runs become identity-bearing entities

Revision ID: 003
Revises: 002
Create Date: 2026-01-03 00:00:00.000000

Add semester, study_program, course_level, instructor_id and status
columns to course_runs. Determine status from existing start/end dates.
Leave identity attributes unset so they show as Needs review until
filled through the edit form.

Does NOT alter any enrollment, registration, result or participant data.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: str | None = "002"
branch_labels: None
depends_on: None


def upgrade() -> None:
    # --- 1. Add new identity columns (all nullable; status has server_default) ---

    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.add_column(
            sa.Column("semester", sa.String(20), nullable=True)
        )
        batch_op.add_column(
            sa.Column("study_program", sa.String(50), nullable=True)
        )
        batch_op.add_column(
            sa.Column("course_level", sa.String(50), nullable=True)
        )
        batch_op.add_column(
            sa.Column("instructor_id", sa.Integer(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("status", sa.String(20), nullable=False, server_default="active")
        )

    # --- 2. Foreign key for instructor_id -> users.id ---
    # Use batch for SQLite compatibility
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.create_foreign_key(
            "fk_course_runs_instructor_id_users",
            "users",
            ["instructor_id"],
            ["id"],
        )

    # --- 3. Set status for existing rows based on end_date vs current date ---
    course_runs_tbl = sa.table(
        "course_runs",
        sa.column("id"),
        sa.column("end_date"),
        sa.column("status"),
    )

    bind = op.get_bind()
    from datetime import date, datetime

    today_str = datetime.utcnow().strftime("%Y-%m-%d")

    # Set completed = end_date already passed
    bind.execute(
        course_runs_tbl.update()
        .where(course_runs_tbl.c.end_date < today_str)
        .values({course_runs_tbl.c.status: "completed"})
    )
    # Set active = still running or future
    bind.execute(
        course_runs_tbl.update()
        .where(course_runs_tbl.c.end_date >= today_str)
        .values({course_runs_tbl.c.status: "active"})
    )


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.drop_column("status")
        batch_op.drop_column("instructor_id")
        batch_op.drop_column("course_level")
        batch_op.drop_column("study_program")
        batch_op.drop_column("semester")
