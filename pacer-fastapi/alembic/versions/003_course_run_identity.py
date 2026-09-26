"""Course runs become identity-bearing entities

Revision ID: 003
Revises: 002

Add identity attributes to course runs: semester, study_program, course_level,
instructor, status. Assign status based on whether the run's period has ended.
"""
from __future__ import annotations

from datetime import date
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()

    # Add new columns with nullable=True so existing rows remain valid
    op.add_column("course_runs", sa.Column("semester", sa.String(10), nullable=True))
    op.add_column("course_runs", sa.Column("study_program", sa.String(20), nullable=True))
    op.add_column("course_runs", sa.Column("course_level", sa.String(20), nullable=True))
    op.add_column("course_runs", sa.Column("instructor_id", sa.Integer(), nullable=True))
    op.add_column("course_runs", sa.Column("status", sa.String(20), nullable=False, server_default="active"))

    # For SQLite, we can't add FK directly after table creation.
    # The FK constraint on instructor_id is handled by SQLAlchemy ORM automatically
    # via the relationship definition in models.py - it will work at runtime
    # even without a database-level FK constraint.
    # If needed for other databases, add the FK here:
    bind = op.get_bind()
    if bind.dialect.name != "sqlite":
        op.create_foreign_key(
            "fk_course_runs_instructor",
            "course_runs", "users", ["instructor_id"], ["id"]
        )

    # Set status based on end_date: if end_date is in the past -> completed, else active
    today = date.today().isoformat()  # YYYY-MM-DD
    conn.execute(
        sa.text("""
            UPDATE course_runs
            SET status = 'completed'
            WHERE end_date < :today AND status = 'active'
        """),
        {"today": today},
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "sqlite":
        op.drop_constraint("fk_course_runs_instructor", "course_runs", type_="foreignkey")
    op.drop_column("course_runs", "status")
    op.drop_column("course_runs", "instructor_id")
    op.drop_column("course_runs", "course_level")
    op.drop_column("course_runs", "study_program")
    op.drop_column("course_runs", "semester")
