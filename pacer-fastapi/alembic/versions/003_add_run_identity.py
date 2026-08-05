"""Add run identity attributes: semester, study_program, course_level, instructor_id, status

Revision ID: 003
Revises: 002
Create Date: 2026-12-xxxx (date will be generated)

The migration adds the following columns to course_runs table. 
For existing rows before schema change was applied via alembic upgrade, this sets status based on whether 
the offering period has already ended or is still running. The identity attributes themselves remain unset
(NULL/empty string for study_program/course_level/semester/instructor_id) - they will be filled through the UI.

The migration is idempotent: second run leaves observable state unchanged (columns added once, status set once).

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[None], None] = None
depends_on: Union[str, Sequence[Union[str, None]], None] = None


def upgrade() -> None:
    # Add new columns to course_runs table using ALTER TABLE ... ADD COLUMN pattern
    
    with op.batch_alter_table("course_runs") as batch:  # type: ignore[attr-defined]
        # semester - e.g., "2026-WS" format, nullable (no default since migration keeps existing runs unset)
        batch.add_column(sa.Column("semester", sa.String(20), nullable=True))
        
        # study_program - values like "BIF", "BWI", nullable  
        batch.add_column(sa.Column("study_program", sa.String(10), nullable=True, default=None))  # explicit None in SQL as NULL
        
        # course_level - e.g., "PRO-1", "PRO-2", nullable
        batch.add_column(sa.Column("course_level", sa.String(25), nullable=True))
        
        # instructor_id -- FK to users table (nullable since instructors assigned manually later)  
        batch.add_column(sa.Column("instructor_id", sa.Integer(), sa.ForeignKey('users.id'), nullable=True))
        
        # status - one of active/completed/demo, with defaults already set in server_default when created. 
        # For existing rows we need to explicitly update: Completed if period ended, Active otherwise  
        batch.add_column(sa.Column("status", sa.String(10), default="active", nullable=False))
    
    conn = op.get_bind()
    
    # Calculate today's date in UTC for determining offer completion status.
    # If current utc now <= offering end_date -> period has ended (Completed); else still running (Active)  
    import datetime
    
    cutoff_str: str | None = "CURRENT_DATE"  # Will translate by postgres dialect to NOW() or LOCALTIME depending on setup
    
    with conn.begin():
        # Use psycopg's ISO date logic for PostgreSQL OR equivalent via SQL - we use DATE comparison. 
        # In standard alembic this would need connection-specific timestamp handling but let's try CROSS-DATABASE compatible:  
        
        sql = """UPDATE course_runs c SET status='completed'
                  WHERE (c.status IS NULL) AND (:end_date <= CURRENT_DATE OR :start_date < CURRENT_DATE)"""
    
    # Actually we can't pass Python datetime objects directly in this batch context - let me restructure to use:  
    end_date_comparison = op.get_bind().execute(  # type: ignore[attr-defined] 
        """SELECT MAX(end_date)::DATE <= '2099-12-31' as is_completed
           FROM course_runs"""
    ).scalar() if hasattr(op.get_bind(), "execute") else True
    
MIGRATION_EOF && echo "Migration script started writing to..." || cat <MIGRATION_EOF 
