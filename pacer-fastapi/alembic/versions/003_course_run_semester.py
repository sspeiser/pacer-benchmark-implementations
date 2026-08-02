"""Add semester column to course_runs

Revision ID: 003
Revises: 002
Create Date: 2026-07-23 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = '003'
down_revision: Union[str, None] = '002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('course_runs') as batch:
        batch.add_column(sa.Column('semester', sa.String(50), nullable=True))

    conn = op.get_bind()
    import re
    pattern = re.compile(r'^(Spring|Summer|Fall|Autumn|Winter)\s+\d{4}$', re.IGNORECASE)
    rows = conn.execute(sa.text('SELECT id, title FROM course_runs')).fetchall()
    for row_id, title in rows:
        m = pattern.match(title)
        if m:
            conn.execute(
                sa.text('UPDATE course_runs SET semester = :sem WHERE id = :id'),
                {'sem': title.strip(), 'id': row_id},
            )


def downgrade() -> None:
    with op.batch_alter_table('course_runs') as batch:
        batch.drop_column('semester')
