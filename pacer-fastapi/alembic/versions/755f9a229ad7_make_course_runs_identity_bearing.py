"""make course runs identity-bearing

Revision ID: 755f9a229ad7
Revises: 002
Create Date: 2026-07-30 19:19:31.993543

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '755f9a229ad7'
down_revision: Union[str, None] = '002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add columns as nullable first to avoid issues with existing data in SQLite
    op.add_column('course_runs', sa.Column('semester', sa.String(length=20), nullable=True))
    op.add_column('course_runs', sa.Column('study_program', sa.String(length=50), nullable=True))
    op.add_column('course_runs', sa.Column('course_level', sa.String(length=50), nullable=True))
    op.add_column('course_runs', sa.Column('instructor_id', sa.Integer(), nullable=True))
    op.add_column('course_runs', sa.Column('status', sa.String(length=20), nullable=True))

    # Data migration for existing runs:
    op.execute(sa.text("UPDATE course_runs SET status = 'completed' WHERE end_date < date('now')"))
    op.execute(sa.text("UPDATE course_runs SET status = 'active' WHERE status IS NULL"))

    # Now add the foreign key using batch mode because SQLite doesn't support ALTER TABLE ADD CONSTRAINT
    with op.batch_alter_table('course_runs') as batch_op:
        batch_op.create_foreign_key('fk_course_runs_instructor', 'users', ['instructor_id'], ['id'])

def downgrade() -> None:
    with op.batch_alter_table('course_runs') as batch_op:
        batch_op.drop_constraint('fk_course_runs_instructor', type_='foreignkey')
        batch_op.drop_column('status')
        batch_op.drop_column('instructor_id')
        batch_op.drop_column('course_level')
        batch_op.drop_column('study_program')
        batch_op.drop_column('semester')
