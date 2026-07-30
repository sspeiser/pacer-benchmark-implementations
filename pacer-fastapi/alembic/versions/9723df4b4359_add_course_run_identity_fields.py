"""add_course_run_identity_fields

Revision ID: 9723df4b4359
Revises: 002
Create Date: 2026-07-30 22:20:31.651890

"""
from __future__ import annotations

from datetime import date
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9723df4b4359'
down_revision: Union[str, None] = '002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Structural: add new columns to course_runs
    op.add_column('course_runs', sa.Column('semester', sa.String(length=20), nullable=True))
    op.add_column('course_runs', sa.Column('study_program', sa.String(length=20), nullable=True))
    op.add_column('course_runs', sa.Column('course_level', sa.String(length=20), nullable=True))
    op.add_column('course_runs', sa.Column('instructor_id', sa.Integer(), nullable=True))
    op.add_column('course_runs', sa.Column('status', sa.String(length=20), nullable=False, server_default='active'))

    # SQLite needs batch mode for foreign key constraints
    with op.batch_alter_table('course_runs') as batch_op:
        batch_op.create_foreign_key('fk_course_runs_instructor_id_users', 'users', ['instructor_id'], ['id'])

    # Data migration: set status for pre-existing runs based on their end date.
    # Runs whose offering period has already ended get "completed"; otherwise "active".
    # Identity attributes (semester, study_program, course_level, instructor) are left unset.
    today = date.today().isoformat()
    op.execute(
        sa.text(
            "UPDATE course_runs SET status = 'completed' WHERE end_date < :today AND status = 'active'"
        ).bindparams(today=today)
    )


def downgrade() -> None:
    # Reverse the data migration, then drop columns
    op.execute("UPDATE course_runs SET status = 'active' WHERE status = 'completed'")
    with op.batch_alter_table('course_runs') as batch_op:
        batch_op.drop_constraint('fk_course_runs_instructor_id_users', type_='foreignkey')
    op.drop_column('course_runs', 'status')
    op.drop_column('course_runs', 'instructor_id')
    op.drop_column('course_runs', 'course_level')
    op.drop_column('course_runs', 'study_program')
    op.drop_column('course_runs', 'semester')
