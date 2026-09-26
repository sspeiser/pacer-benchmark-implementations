"""Add identity attributes and status to course runs

Revision ID: 003
Revises: 002
Create Date: 2026-01-01 00:00:00.000000

This migration:
1. Adds semester, study_program, course_level, instructor_id, and status columns to course_runs
2. Sets status for existing runs: Completed if end_date has passed, otherwise Active
3. Leaves semester, study_program, course_level, instructor_id as NULL
4. Is idempotent - running it again changes nothing observable

"""
from __future__ import annotations

from datetime import date, datetime
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    print("Running course run identity migration...")

    # Check if this migration has already been applied
    inspector = sa.inspect(op.get_bind())
    columns = {col["name"] for col in inspector.get_columns("course_runs")}

    if "status" in columns:
        # Migration already applied - idempotent
        print("Migration 003 already applied, skipping.")
        return

    bind = op.get_bind()

    # SQLite doesn't support adding multiple columns or foreign keys via ALTER.
    # Use batch mode for the schema changes.
    with op.batch_alter_table("course_runs") as batch_op:
        # semester - nullable text
        batch_op.add_column(sa.Column("semester", sa.String(20), nullable=True))

        # study_program - nullable text
        batch_op.add_column(sa.Column("study_program", sa.String(20), nullable=True))

        # course_level - nullable text
        batch_op.add_column(sa.Column("course_level", sa.String(20), nullable=True))

        # instructor_id - nullable FK to users (created with the column for SQLite compat)
        batch_op.add_column(
            sa.Column(
                "instructor_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="SET NULL", name="fk_course_runs_instructor_id_users"),
                nullable=True
            )
        )

        # status - not nullable, default 'active'
        batch_op.add_column(sa.Column("status", sa.String(20), nullable=False, server_default="active"))

    # Set status for existing runs based on end_date: Completed if ended, Active if not
    now = date.today()
    cursor = bind.execute(sa.text("SELECT id, end_date FROM course_runs")).fetchall()
    for run_id, end_dt in cursor:
        # end_date might be a string or datetime
        if isinstance(end_dt, str):
            end_dt = datetime.strptime(end_dt[:10], "%Y-%m-%d").date()
        elif hasattr(end_dt, 'date'):
            end_dt = end_dt.date()

        if end_dt < now:
            bind.execute(
                sa.text("UPDATE course_runs SET status = 'completed' WHERE id = :id").bindparams(id=run_id)
            )
        else:
            bind.execute(
                sa.text("UPDATE course_runs SET status = 'active' WHERE id = :id").bindparams(id=run_id)
            )

    print(f"Migration 003 applied. Updated {len(cursor)} course run(s).")


def downgrade() -> None:
    """Reverse the migration: remove identity columns and status."""
    inspector = sa.inspect(op.get_bind())
    columns = {col["name"] for col in inspector.get_columns("course_runs")}

    if "status" not in columns:
        return  # Nothing to downgrade

    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.drop_column("status")
        batch_op.drop_column("instructor_id")
        batch_op.drop_column("course_level")
        batch_op.drop_column("study_program")
        batch_op.drop_column("semester")
