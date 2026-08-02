"""add course run identity attributes and status

Revision ID: 003
Revises: 002
Create Date: 2026-08-02 00:00:00.000000

"""
from __future__ import annotations

from datetime import date

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: str | None = "002"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    connection = op.get_bind()

    # Check if columns already exist (idempotent)
    columns = [col["name"] for col in sa.inspect(connection).get_columns("course_runs")]
    existing_columns = set(columns)

    # Add identity attribute columns (all nullable — no fabricated values)
    if "semester" not in existing_columns:
        op.add_column(
            "course_runs",
            sa.Column("semester", sa.String(20), nullable=True),
        )

    if "study_program" not in existing_columns:
        op.add_column(
            "course_runs",
            sa.Column("study_program", sa.String(20), nullable=True),
        )

    if "course_level" not in existing_columns:
        op.add_column(
            "course_runs",
            sa.Column("course_level", sa.String(20), nullable=True),
        )

    if "instructor_id" not in existing_columns:
        op.add_column(
            "course_runs",
            sa.Column("instructor_id", sa.Integer(), nullable=True),
        )
        # Add foreign key constraint
        try:
            op.create_foreign_key(
                "fk_course_runs_instructor_id_users",
                "course_runs",
                "users",
                ["instructor_id"],
                ["id"],
            )
        except Exception:
            # FK may already exist or table structure prevents it; continue
            pass

    if "status" not in existing_columns:
        # Add status column — use server_default for SQLite compatibility
        op.add_column(
            "course_runs",
            sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        )

    # Set status for pre-existing runs based on end_date:
    # If the offering period has already ended -> "completed", else "active".
    # The identity attributes remain NULL (Needs review).
    today = date.today()
    course_runs_table = sa.table(
        "course_runs",
        sa.column("id"),
        sa.column("end_date"),
        sa.column("status"),
    )

    # Update runs whose end_date is before today to "completed"
    op.execute(
        course_runs_table.update()
        .where(course_runs_table.c.end_date < today)
        .values(status="completed")
    )

    # Ensure remaining runs are "active"
    op.execute(
        course_runs_table.update()
        .where(
            sa.and_(
                course_runs_table.c.end_date >= today,
                course_runs_table.c.status == "active",  # already the default
            )
        )
        .values(status="active")
    )


def downgrade() -> None:
    connection = op.get_bind()
    columns = [col["name"] for col in sa.inspect(connection).get_columns("course_runs")]
    existing_columns = set(columns)

    try:
        op.drop_constraint(
            "fk_course_runs_instructor_id_users", "course_runs", type_="foreignkey"
        )
    except Exception:
        pass

    if "status" in existing_columns:
        op.drop_column("course_runs", "status")

    if "instructor_id" in existing_columns:
        op.drop_column("course_runs", "instructor_id")

    if "course_level" in existing_columns:
        op.drop_column("course_runs", "course_level")

    if "study_program" in existing_columns:
        op.drop_column("course_runs", "study_program")

    if "semester" in existing_columns:
        op.drop_column("course_runs", "semester")
