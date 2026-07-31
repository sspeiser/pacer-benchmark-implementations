"""add course run identity attributes

Revision ID: 003
Revises: 002
Create Date: 2026-07-31 00:00:00.000000

"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: str | None = "002"
branch_labels: str | list[str] | None = None
depends_on: str | list[str] | None = None


def _column_exists(table_name: str, column_name: str) -> bool:
    """Check if a column exists in a table (SQLite)."""
    conn = op.get_bind()
    rows = conn.execute(sa.text(f"PRAGMA table_info({table_name})")).fetchall()
    return any(row[1] == column_name for row in rows)


def upgrade() -> None:
    # Add new identity columns to course_runs (skip if already present)
    cols_to_add = []
    for col_name, col_type, nullable in [
        ("semester", sa.String(20), True),
        ("study_program", sa.String(20), True),
        ("course_level", sa.String(20), True),
        ("instructor_id", sa.Integer(), True),
        ("status", sa.String(20), True),
    ]:
        if not _column_exists("course_runs", col_name):
            cols_to_add.append((col_name, col_type))

    if cols_to_add:
        with op.batch_alter_table("course_runs") as batch:
            for col_name, col_type in cols_to_add:
                batch.add_column(sa.Column(col_name, col_type, nullable=True))

    # Add FK constraint for instructor_id (SQLite needs batch)
    try:
        conn = op.get_bind()
        existing_fk = conn.execute(
            sa.text("PRAGMA foreign_key_list(course_runs)")
        ).fetchall()
        has_instructor_fk = any(row[2] == "users" for row in existing_fk)
        if not has_instructor_fk:
            with op.batch_alter_table("course_runs") as batch:
                batch.create_foreign_key(
                    "fk_course_runs_instructor_id_users",
                    "users", ["instructor_id"], ["id"]
                )
    except Exception:
        pass  # FK might already exist or SQLite limitation

    # Backfill status based on end_date (skip rows that already have status)
    conn = op.get_bind()
    rows = conn.execute(
        sa.text("SELECT id, end_date FROM course_runs WHERE status IS NULL")
    ).fetchall()

    from datetime import date

    today = date.today()
    for row in rows:
        run_id = row[0]
        end_date_val = row[1]
        # SQLite may return date as string via raw text execution
        if isinstance(end_date_val, str):
            try:
                end_date_val = date.fromisoformat(end_date_val)
            except (ValueError, TypeError):
                end_date_val = None
        if end_date_val is not None and end_date_val < today:
            new_status = "completed"
        else:
            new_status = "active"
        conn.execute(
            sa.text("UPDATE course_runs SET status = :status WHERE id = :id"),
            {"status": new_status, "id": run_id},
        )
    conn.commit()


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch:
        # Drop FK first
        try:
            batch.drop_constraint("fk_course_runs_instructor_id_users", type_="foreignkey")
        except Exception:
            pass

    cols_to_drop = [name for name in ["status", "instructor_id", "course_level", "study_program", "semester"]
                    if _column_exists("course_runs", name)]
    if cols_to_drop:
        with op.batch_alter_table("course_runs") as batch:
            for col_name in cols_to_drop:
                batch.drop_column(col_name)
