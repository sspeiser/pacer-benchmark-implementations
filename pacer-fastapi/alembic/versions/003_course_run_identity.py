"""Add identity attributes to course runs

Revision ID: 003
Revises: 002
Create Date: 2026-08-02 00:00:00.000000

Adds semester, study_program, course_level, instructor_id, and status columns
to the course_runs table. Pre-existing runs get their status backfilled based
on end_date (completed if past, active otherwise). Identity attributes are left
unset to surface as "Needs review".
"""
from __future__ import annotations

from datetime import date

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: str = "002"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    connection = op.get_bind()

    # Check which columns already exist (idempotency)
    inspector = sa.inspect(connection)
    existing_columns = {col["name"] for col in inspector.get_columns("course_runs")}

    # Use batch_alter_table for SQLite compatibility with FK constraints
    with op.batch_alter_table("course_runs", schema=None) as batch_op:
        if "semester" not in existing_columns:
            batch_op.add_column(sa.Column("semester", sa.String(20), nullable=True))
        if "study_program" not in existing_columns:
            batch_op.add_column(sa.Column("study_program", sa.String(20), nullable=True))
        if "course_level" not in existing_columns:
            batch_op.add_column(sa.Column("course_level", sa.String(20), nullable=True))
        if "instructor_id" not in existing_columns:
            batch_op.add_column(
                sa.Column(
                    "instructor_id",
                    sa.Integer(),
                    sa.ForeignKey("users.id", name="fk_course_runs_instructor_id"),
                    nullable=True,
                )
            )
        if "status" not in existing_columns:
            batch_op.add_column(
                sa.Column("status", sa.String(20), nullable=False, server_default="active")
            )

    # Backfill status for existing runs:
    # - If end_date is before today, mark as 'completed'
    # - Otherwise keep default 'active'
    today = date.today()
    connection.execute(
        sa.text(
            "UPDATE course_runs SET status = 'completed' "
            "WHERE end_date < :today AND status = 'active'"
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
