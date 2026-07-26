"""Add identity attributes and status to course runs

Revision ID: 003
Revises: 002
Create Date: 2026-07-26 00:00:00.000000

Adds semester, study_program, course_level, instructor_id, and status columns
to the course_runs table. Pre-existing runs get their status derived from dates
(completed if end_date has passed, active otherwise). Identity attributes are
left NULL so every pre-existing run shows "Needs review".
"""

from __future__ import annotations

from datetime import date

import sqlalchemy as sa
from alembic import op

revision = "003"
down_revision = "002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    dialect = conn.dialect.name

    # Check if columns already exist (idempotency)
    existing_columns = [col["name"] for col in sa.inspect(conn).get_columns("course_runs")]

    new_columns = [
        ("semester", sa.Column("semester", sa.String(length=20), nullable=True)),
        ("study_program", sa.Column("study_program", sa.String(length=20), nullable=True)),
        ("course_level", sa.Column("course_level", sa.String(length=20), nullable=True)),
        ("instructor_id", sa.Column("instructor_id", sa.Integer, nullable=True)),
    ]

    for col_name, col_def in new_columns:
        if col_name not in existing_columns:
            op.add_column("course_runs", col_def)

    # Status column is non-nullable and needs a server_default for SQLite
    if "status" not in existing_columns:
        op.add_column(
            "course_runs",
            sa.Column(
                "status",
                sa.String(length=20),
                nullable=False,
                server_default="active",
            ),
        )

    # For runs that existed before this migration, derive status from dates.
    # A run whose end_date has already passed is marked "completed";
    # everything else stays "active".
    metadata_obj = sa.MetaData()
    course_runs_tbl = sa.Table("course_runs", metadata_obj, autoload_with=conn)

    today = date.today()
    op.execute(
        course_runs_tbl.update()
        .where(course_runs_tbl.c.end_date < today)
        .values(status="completed")
    )


def downgrade() -> None:
    for col_name in ["semester", "study_program", "course_level", "instructor_id", "status"]:
        try:
            op.drop_column("course_runs", col_name)
        except Exception:
            pass
