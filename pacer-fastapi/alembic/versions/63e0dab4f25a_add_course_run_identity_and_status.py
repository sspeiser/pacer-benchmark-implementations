"""add course run identity and status

Revision ID: 63e0dab4f25a
Revises: 002
Create Date: 2026-07-30 13:49:46.086103

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '63e0dab4f25a'
down_revision: Union[str, None] = '002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Use batch mode to avoid SQLite issues with adding columns (though simple add should work)
    with op.batch_alter_table('course_runs') as batch:
        batch.add_column(sa.Column('semester', sa.String(length=50), nullable=True))
        batch.add_column(sa.Column('study_program', sa.String(length=50), nullable=True))
        batch.add_column(sa.Column('course_level', sa.String(length=50), nullable=True))
        batch.add_column(sa.Column('instructor_id', sa.Integer(), nullable=True))
        batch.add_column(sa.Column('status', sa.String(length=20), nullable=True))

    # Data migration: Set status based on whether the run has ended
    op.execute("UPDATE course_runs SET status = CASE WHEN end_date < date('now') THEN 'completed' ELSE 'active' END")


def downgrade() -> None:
    with op.batch_alter_table('course_runs') as batch:
        batch.drop_constraint('fk_course_runs_instructor', type_='foreignkey')
        batch.drop_column('status')
        batch.drop_column('instructor_id')
        batch.drop_column('course_level')
        batch.drop_column('study_program')
        batch.drop_column('semester')
