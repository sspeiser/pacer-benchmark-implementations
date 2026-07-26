"""Add identity attributes and status to course runs

Revision ID: 003
Revises: 002
Create Date: 2026-07-26 00:00:00.000000

Adds semester, study_program, course_level, instructor_id, and status
columns to course_runs. Pre-existing runs get their status set based on
whether their end_date has passed (Completed if past, Active otherwise).
Identity attributes are left unset (NULL) — they will be filled via the UI.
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
    """Add identity columns and status to course_runs."""
    conn = op.get_bind()

    # Check which columns already exist — makes the migration idempotent
    inspector = sa.inspect(conn)
    existing_columns = {col["name"] for col in inspector.get_columns("course_runs")}

    new_cols: list[tuple[str, sa.Column]] = []

    if "semester" not in existing_columns:
        new_cols.append(("semester", sa.Column("semester", sa.String(20), nullable=True)))

    if "study_program" not in existing_columns:
        new_cols.append(("study_program", sa.Column("study_program", sa.String(20), nullable=True)))

    if "course_level" not in existing_columns:
        new_cols.append(("course_level", sa.Column("course_level", sa.String(20), nullable=True)))

    if "instructor_id" not in existing_columns:
        new_cols.append(("instructor_id", sa.Column("instructor_id", sa.Integer(), nullable=True)))

    if "status" not in existing_columns:
        # Determine status for existing runs: Completed if end_date < today, else Active
        now = date.today()
        course_runs_table = sa.table(
            "course_runs",
            sa.column("id", sa.Integer),
            sa.column("end_date", sa.Date),
        )
        rows = conn.execute(sa.select(course_runs_table)).fetchall()

        # Build a map of run_id -> status for existing data
        default_status_values: dict[int, str] = {}
        for row in rows:
            end_date_val = row[1]
            if end_date_val is None:
                status_val = "active"
            elif isinstance(end_date_val, datetime):
                end_d = end_date_val.date() if hasattr(end_date_val, "date") else end_date_val
            else:
                end_d = end_date_val
            if end_d < now:
                status_val = "completed"
            else:
                status_val = "active"
            default_status_values[row[0]] = status_val

        new_cols.append(("status", sa.Column("status", sa.String(20), nullable=False, server_default="active")))

    # On SQLite we can't add multiple non-nullable columns in one ALTER TABLE.
    # Strategy: add nullable columns first, then update rows, then alter to non-nullable if needed.
    # Actually, simpler: just add the columns and set values.

    for col_name, col_def in new_cols:
        try:
            op.add_column("course_runs", col_def)
        except Exception:
            pass  # Column may already exist from a prior partial run

    # Set status for existing runs: Completed if end_date < today, else Active.
    # server_default already set all rows to "active", so we only need to flip
    # those whose offering period has ended. This is idempotent — running again
    # flips the same rows to the same value.
    now = date.today()
    course_runs_table = sa.table(
        "course_runs",
        sa.column("id", sa.Integer),
        sa.column("end_date", sa.Date),
        sa.column("status", sa.String(20)),
    )
    rows = conn.execute(sa.select(course_runs_table)).fetchall()

    for row in rows:
        end_date_val = row[1]
        if end_date_val is None:
            continue  # No end date — keep default "active"

        if isinstance(end_date_val, datetime):
            end_d = end_date_val.date() if hasattr(end_date_val, "date") else end_date_val
        else:
            end_d = end_date_val

        if end_d < now:
            conn.execute(
                sa.update(course_runs_table)
                .where(course_runs_table.c.id == row[0])
                .values(status="completed")
            )

    # Add foreign key for instructor_id if not present
    existing_fks = inspector.get_foreign_keys("course_runs")
    fk_cols = [fk["constrained_columns"][0] for fk in existing_fks if "users" in str(fk.get("referred_table", ""))]
    if "instructor_id" not in fk_cols:
        try:
            op.create_foreign_key(
                "course_runs_instructor_id_fkey",
                "course_runs",
                "users",
                ["instructor_id"],
                ["id"],
            )
        except Exception:
            pass  # FK may already exist


def downgrade() -> None:
    """Remove identity columns and status from course_runs."""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_columns = {col["name"] for col in inspector.get_columns("course_runs")}

    # Drop foreign key first
    try:
        op.drop_constraint("course_runs_instructor_id_fkey", "course_runs", type_="foreignkey")
    except Exception:
        pass

    for col_name in ["semester", "study_program", "course_level", "instructor_id", "status"]:
        if col_name in existing_columns:
            op.drop_column("course_runs", col_name)
