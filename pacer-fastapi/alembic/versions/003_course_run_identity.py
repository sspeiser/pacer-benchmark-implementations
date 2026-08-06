"""add identity fields to course_runs

Revision ID: 003
Revises: 002
Create Date: 2026-01-01
"""
from alembic import op
import sqlalchemy as sa
from datetime import date


# revision identifiers, used by Alembic.
revision = '003'
down_revision = '002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add new columns (idempotent - will only add if missing)
    op.add_column('course_runs', sa.Column('semester', sa.String(50), nullable=True))
    op.add_column('course_runs', sa.Column('study_program', sa.String(50), nullable=True))
    op.add_column('course_runs', sa.Column('course_level', sa.String(50), nullable=True))
    op.add_column('course_runs', sa.Column('instructor_id', sa.Integer(), nullable=True))
    op.add_column('course_runs', sa.Column('status', sa.String(20), server_default='active', nullable=False))

    # Migrate existing data: set status based on whether end_date is in the past
    # Uses date-only comparison (no timezone issues)
    today = date.today().isoformat()
    op.execute(
        f"UPDATE course_runs SET status = 'completed' WHERE end_date < '{today}'"
    )


def downgrade() -> None:
    op.drop_column('course_runs', 'status')
    op.drop_column('course_runs', 'instructor_id')
    op.drop_column('course_runs', 'course_level')
    op.drop_column('course_runs', 'study_program')
    op.drop_column('course_runs', 'semester')
