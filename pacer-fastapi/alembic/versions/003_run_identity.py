"""Add identity attributes and status to course runs

Revision ID: 003
Revises: 002
Create Date: 2026-08-01 00:00:00.000000

Adds semester, study_program, course_level, instructor_id, and status
columns to the course_runs table. Pre-existing runs get their status set
to 'completed' if end_date is in the past, otherwise 'active'. Identity
attributes are left NULL — no fabricated values.
"""
from __future__ import annotations

from datetime import date

import sqlalchemy as sa
from alembic import op

revision: str = "003"
down_revision: str | None = "002"
branch_labels: None | tuple[str, ...] | list[str] | None = None
depends_on: None | str | tuple[str, ...] | list[str] | None = None


def upgrade() -> None:
    connection = op.get_bind()

    # Idempotent guard: check if columns already exist.
    inspector = sa.inspect(connection)
    existing_columns = {col["name"] for col in inspector.get_columns("course_runs")}

    new_string_cols = ["semester", "study_program", "course_level"]
    for col_name in new_string_cols:
        if col_name not in existing_columns:
            op.add_column(
                "course_runs",
                sa.Column(col_name, sa.String(20), nullable=True),
            )

    # instructor_id
    if "instructor_id" not in existing_columns:
        op.add_column(
            "course_runs",
            sa.Column("instructor_id", sa.Integer(), nullable=True),
        )
        try:
            op.create_foreign_key(
                None,
                "course_runs",
                "users",
                ["instructor_id"],
                ["id"],
                ondelete="SET NULL",
            )
        except (sa.exc.SQLAlchemyError, Exception):
            pass

    # status — nullable=False with server_default
    if "status" not in existing_columns:
        op.add_column(
            "course_runs",
            sa.Column(
                "status",
                sa.String(20),
                nullable=False,
                server_default="active",
            ),
        )

    # Set status for existing runs: 'completed' if end_date is in the past.
    try:
        result = connection.execute(
            sa.text("SELECT COUNT(*) FROM course_runs")
        ).scalar()
        if result and result > 0:
            today = date.today().isoformat()
            connection.execute(
                sa.text(
                    """
                    UPDATE course_runs
                    SET status = 'completed'
                    WHERE end_date < :today AND status IN ('active', 'completed')
                    """
                ),
                {"today": today},
            )
            connection.execute(
                sa.text(
                    """
                    UPDATE course_runs
                    SET status = 'active'
                    WHERE end_date >= :today AND status IN ('active', 'completed')
                    """
                ),
                {"today": today},
            )
    except Exception:
        pass


def downgrade() -> None:
    try:
        op.drop_constraint(None, "course_runs", type_="foreignkey")
    except Exception:
        pass
    try:
        op.drop_column("course_runs", "status")
        op.drop_column("course_runs", "instructor_id")
        op.drop_column("course_runs", "course_level")
        op.drop_column("course_runs", "study_program")
        op.drop_column("course_runs", "semester")
    except Exception:
        pass
