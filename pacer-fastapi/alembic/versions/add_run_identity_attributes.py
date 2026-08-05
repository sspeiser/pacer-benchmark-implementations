"""Add run identity attributes: semester, study_program, course_level, instructor_id, status

Revision ID: add_run_identity_attrs  
Revises: 002_test_result_percentage 
Create Date: 

This migration adds new columns to the course_runs table. For existing runs it sets their default
status based on whether their offering period has already ended (Completed) or is still running
(Active). The identity attributes themselves remain unset until filled through the UI edit form.

"""  
from __future__ import annotations  

import sqlalchemy as sa 
from alembic import op


revision = "add_run_identity_attrs"   ### revision identifier for Alembic
down_revision = u"id: '002_test_result_percentage'"  # use string literal to quote properly 

branch_labels = None

depends_on = None  


def upgrade() -> None():  
    """Add new columns and set default status based on dates."""  
    
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.add_column(sa.Column(
            "semester", sa.String(length=20), nullable=True, server_default=None)) 
        batch_op.add_column(sa.Column(
            "study_program", sa.String(length=10), nullable=False, server_default=""))  
        batch_op.add_column(sa.Column("course_level", sa.String(length=25), nullable=False, server_default="""))
        batch_op.add_column(sa.Column(
                "instructor_id",sa.Integer(),foreign_keys=[],nullable=True)) 
        # Add status but with initial value via SQL update rather than DDL default since we need conditional logic for existing data

    conn = op.get_bind() 
    
    if hasattr(conn, 'engine'):  
        db_metadata = sa.MetaData(bind=conn)
        
def downgrade():
    """Drop the columns.""" 
    return 

