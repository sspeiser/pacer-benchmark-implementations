"""Course runs become identity-bearing, addressable entities

Revision ID: 003
Revises: 002
Create Date: 2026-01-02 00:00:00.000000

Adds identity attributes (semester, study_program, course_level, instructor_id, status)
to the course_runs table. Pre-existing runs get status assigned based on whether
their scheduled offering period has ended; identity attributes are left unset (NULL).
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

# Columns to add with their SQL types
COLUMNS_TO_ADD = [
    ("semester", "VARCHAR(10)"),
    ("study_program", "VARCHAR(20)"),
    ("course_level", "VARCHAR(20)"),
    ("instructor_id", "INTEGER"),
]


def upgrade() -> None:
    conn = op.get_bind()

    # Check if columns already exist (for idempotency)
    inspector = sa.inspect(conn)
    existing_columns = {col["name"] for col in inspector.get_columns("course_runs")}

    # Add identity attribute columns
    for col_name, sql_type in COLUMNS_TO_ADD:
        if col_name not in existing_columns:
            conn.execute(sa.text(f"ALTER TABLE course_runs ADD COLUMN {col_name} {sql_type}"))

    # Add status column with default 'active'
    if "status" not in existing_columns:
        conn.execute(sa.text("ALTER TABLE course_runs ADD COLUMN status VARCHAR(20) NOT NULL DEFAULT 'active'"))

    # Set status for pre-existing runs: if end_date < now, set to 'completed'
    now = datetime.utcnow().date()
    conn.execute(
        sa.text(
            "UPDATE course_runs SET status = 'completed' WHERE end_date < :now AND status = 'active'"
        ),
        {"now": now},
    )


def downgrade() -> None:
    # SQLite batch mode for dropping columns
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.drop_column("semester")
        batch_op.drop_column("study_program")
        batch_op.drop_column("course_level")
        batch_op.drop_column("instructor_id")
        batch_op.drop_column("status")
