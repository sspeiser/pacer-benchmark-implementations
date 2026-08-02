"""add identity fields to course runs

Revision ID: 003
Revises: 002
Create Date: 2026-08-01 00:00:00.000000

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

    # Check which columns already exist (idempotent)
    columns = [col["name"] for col in sa.inspect(connection).get_columns("course_runs")]

    if "semester" not in columns:
        op.add_column(
            "course_runs",
            sa.Column("semester", sa.String(10), nullable=True),
        )

    if "study_program" not in columns:
        op.add_column(
            "course_runs",
            sa.Column("study_program", sa.String(20), nullable=True),
        )

    if "course_level" not in columns:
        op.add_column(
            "course_runs",
            sa.Column("course_level", sa.String(20), nullable=True),
        )

    if "instructor_id" not in columns:
        # Use batch mode for SQLite (foreign key on existing table)
        with op.batch_alter_table("course_runs", schema=None) as batch_op:
            batch_op.add_column(
                sa.Column("instructor_id", sa.Integer(), nullable=True),
            )
            batch_op.create_foreign_key(
                "fk_course_runs_instructor_id_users",
                "users",
                ["instructor_id"],
                ["id"],
            )

    if "status" not in columns:
        op.add_column(
            "course_runs",
            sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        )

    # Set status for existing runs: Completed if end_date has passed, else Active
    today = date.today().isoformat()
    course_runs_table = sa.table(
        "course_runs",
        sa.column("id"),
        sa.column("end_date"),
        sa.column("status"),
    )
    op.execute(
        sa.update(course_runs_table)
        .where(course_runs_table.c.end_date < today)
        .where(course_runs_table.c.status == "active")
        .values(status="completed")
    )


def downgrade() -> None:
    op.drop_column("course_runs", "status")
    with op.batch_alter_table("course_runs", schema=None) as batch_op:
        try:
            batch_op.drop_constraint(
                "fk_course_runs_instructor_id_users", type_="foreignkey"
            )
        except Exception:
            pass
        batch_op.drop_column("instructor_id")
    op.drop_column("course_runs", "course_level")
    op.drop_column("course_runs", "study_program")
    op.drop_column("course_runs", "semester")
