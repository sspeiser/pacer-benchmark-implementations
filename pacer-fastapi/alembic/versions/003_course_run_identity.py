"""Course runs become identity-bearing, addressable entities

Revision ID: 003
Revises: 002
Create Date: 2026-01-02 00:00:00.000000

Adds semester, study_program, course_level, instructor_id and status to
course_runs. Pre-existing runs get their status set (Completed if end_date
has passed, Active otherwise) while identity attributes remain unset.
"""
from __future__ import annotations

from datetime import datetime
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Use batch_alter_table for SQLite compatibility (supports schema changes)
    with op.batch_alter_table("course_runs", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("semester", sa.String(20), nullable=True),
        )
        batch_op.add_column(
            sa.Column("study_program", sa.String(50), nullable=True),
        )
        batch_op.add_column(
            sa.Column("course_level", sa.String(50), nullable=True),
        )
        batch_op.add_column(
            sa.Column("instructor_id", sa.Integer(), nullable=True),
        )
        batch_op.add_column(
            sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        )
        # Add foreign key for instructor_id -> users.id
        batch_op.create_foreign_key(
            "fk_course_runs_instructor_id",
            "users",
            ["instructor_id"],
            ["id"],
        )

    # Set status for existing runs: Completed if end_date has passed, else Active
    conn = op.get_bind()
    now = datetime.utcnow().date()
    sql = """
        SELECT id, end_date FROM course_runs
    """
    rows = conn.execute(sa.text(sql)).fetchall()
    for row in rows:
        run_id = row[0]
        end_date_val = row[1]
        if end_date_val is not None:
            # SQLite may return date as string, parse it
            if isinstance(end_date_val, str):
                end_date_val = datetime.strptime(end_date_val, "%Y-%m-%d").date()
            if end_date_val <= now:
                status = "completed"
            else:
                status = "active"
        else:
            status = "active"
        conn.execute(
            sa.text("UPDATE course_runs SET status = :status WHERE id = :id"),
            {"status": status, "id": run_id},
        )


def downgrade() -> None:
    with op.batch_alter_table("course_runs", schema=None) as batch_op:
        batch_op.drop_constraint("fk_course_runs_instructor_id", type_="foreignkey")
        batch_op.drop_column("status")
        batch_op.drop_column("instructor_id")
        batch_op.drop_column("course_level")
        batch_op.drop_column("study_program")
        batch_op.drop_column("semester")
