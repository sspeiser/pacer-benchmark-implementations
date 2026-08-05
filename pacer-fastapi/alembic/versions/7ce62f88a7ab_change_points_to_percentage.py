"""change points to percentage

Revision ID: 7ce62f88a7ab
Revises: 001
Create Date: 2026-08-05 20:41:29.767457

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7ce62f88a7ab'
down_revision: Union[str, None] = '001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Use batch_alter_table for SQLite support
    with op.batch_alter_table('test_results') as batch_op:
        batch_op.add_column(sa.Column('percentage', sa.Float(), nullable=True))

    # Data migration: points -> percentage
    connection = op.get_bind()
    results = connection.execute(
        sa.text("SELECT tr.id, tr.points, t.running_number FROM test_results tr "
                "JOIN test_registrations reg ON tr.test_registration_id = reg.id "
                "JOIN tests t ON reg.test_id = t.id")
    ).fetchall()

    divisors = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

    for row in results:
        res_id, points, running_number = row
        if points is None:
            continue

        divisor = divisors.get(running_number)
        if divisor is None:
            print(f"WARNING: Test result {res_id} has test number {running_number}, which is outside 1-6. Leaving unconverted.")
            continue

        percentage = (points / divisor) * 100
        connection.execute(
            sa.text("UPDATE test_results SET percentage = :pct WHERE id = :id"),
            {"pct": percentage, "id": res_id}
        )

    # Now remove the old column
    with op.batch_alter_table('test_results') as batch_op:
        batch_op.drop_column('points')


def downgrade() -> None:
    with op.batch_alter_table('test_results') as batch_op:
        batch_op.add_column(sa.Column('points', sa.Integer(), nullable=True))
        batch_op.drop_column('percentage')
