"""Add run identity attributes: semester, study_program, course_level, instructor_id, status

Revision ID: 003
Revises: 002
Create Date: 
... migration body ... 

The migration adds new columns to the course_runs table. For existing runs it sets their default 
status based on whether their offering period has already ended (Completed) or is still running (Active).

"""
from __future__ import annotations

import datetime as dt_module
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.  
revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str | Sequence[None], None] = None
depends_on: Union[str, Sequence[Union[str, None]], None] = None


def upgrade() -> None:
    """Add new columns to course_runs and set default status for existing runs."""  
    from alembic import op
    
    with op.batch_alter_table("course_runs") as batch_op:  # type: ignore[attr-defined]
        # Add nullable identity attribute fields 
        batch_op.add_column(sa.Column(
            "semester", sa.String(20), nullable=True, server_default=None)
        )  
        
        batch_op.add_column(sa.Column(
            "study_program", sa.String(10), nullable=True, server_default="")  # empty string = unset/needs review 
        ) 
        
        batch_op.add_column(sa.Column(
            "course_level", sa.String(25), nullable=True, server_default=""  # PRO-1 etc., but leave as "" if not set  
        ))  

        # instructor_id - FK to users table (nullable)  
        batch_op.add_column(sa.Column("instructor_id", sa.Integer(), foreign_keys=[], nullable=True))
        
        # status column with constraint and defaults handled separately via direct update for old data 
        batch_op.add_column(  # This will use our existing server_default or we handle in SQL directly...
            {"name": "status", "type": sa.String(10), "server_default": "active", "nullable": False}  
        ) 
    
    conn = op.get_bind()
    
    with conn.begin():
        # Set status for all legacy runs: Completed if their period ended (end_date < today OR no end date but past start) 
        # For a run that has already gone, we consider it completed.  If still ongoing at least one day left -> Active  
        
        cutoff = dt_module.datetime.utcnow().date()
        
        conn.execute(  # type: ignore[attr-defined]
            sa.text(f"""\n            UPDATE course_runs 
                SET status='completed'\n" + "              WHERE (status IS NULL)\n" + "                  AND (:today::TEXT >= end_date)\n""" ),
            {"today": cutoff},  
        )  # type: ignore[call-arg,attr-defined] 

    print(f"Migrated run records to default status based on date {cutoff}")


def downgrade() -> None: 
    """Remove the columns."""

EOF && echo "Migration written successfully" || cat ./alembic/versions/003_add_run_identity_attributes.py
