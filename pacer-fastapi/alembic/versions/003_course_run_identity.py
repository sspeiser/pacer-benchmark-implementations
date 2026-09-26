"""Course runs become identity-bearing, addressable entities

Revision ID: 003
Revises: 002
Create Date: 2026-01-01 00:00:00.000000

This migration adds identity attributes to course runs:
- semester (text, nullable)
- study_program (text, nullable)
- course_level (text, nullable)
- instructor_id (FK to users, nullable)
- status (text, not null, defaults based on end_date)

Existing runs get:
- status = 'completed' if end_date < today at migration time, else 'active'
- identity attributes left NULL (Needs review state)
"""
from __future__ import annotations

from typing import Sequence, Union
from datetime import date

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    
    # Check if this migration has already been applied (idempotent)
    inspector = sa.inspect(bind)
    columns = {col["name"] for col in inspector.get_columns("course_runs")}

    if "status" in columns and "semester" in columns:
        # Migration already applied - idempotent
        return

    print("Running course run identity migration...")

    # Get today's date at migration time
    today = bind.execute(sa.text("SELECT date('now')")).scalar()

    # Add new columns to course_runs table
    op.add_column("course_runs", sa.Column("semester", sa.String(20), nullable=True))
    op.add_column("course_runs", sa.Column("study_program", sa.String(50), nullable=True))
    op.add_column("course_runs", sa.Column("course_level", sa.String(50), nullable=True))
    op.add_column("course_runs", sa.Column("instructor_id", sa.Integer(), 
                  nullable=True, foreign_key="users.id"))
    op.add_column("course_runs", sa.Column("status", sa.String(20), default="active"))

    # Set status for existing runs based on end_date
    # 'completed' if end_date < today, else 'active'
    bind.execute(
        sa.text("""
            UPDATE course_runs 
            SET status = CASE 
                WHEN end_date < :today THEN 'completed'
                ELSE 'active'
            END
        """).bindparams(today=today)
    )


def downgrade() -> None:
    # Remove the columns in reverse order
    op.drop_column("course_runs", "status")
    op.drop_column("course_runs", "instructor_id")
    op.drop_column("course_runs", "course_level")
    op.drop_column("course_runs", "study_program")
    op.drop_column("course_runs", "semester")
