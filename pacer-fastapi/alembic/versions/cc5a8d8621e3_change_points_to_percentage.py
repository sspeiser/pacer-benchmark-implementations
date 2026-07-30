"""change points to percentage

Revision ID: cc5a8d8621e3
Revises: 001
Create Date: 2026-07-30 11:37:19.659322

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'cc5a8d8621e3'
down_revision: Union[str, None] = '001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Add percentage column
    op.add_column('test_results', sa.Column('percentage', sa.Float(), nullable=True))

    connection = op.get_bind()

    # Fetch data for conversion
    # Joining test_results -> test_registrations -> tests to get the running_number (test number)
    query = sa.text(
        "SELECT tr.id, t.running_number, tr.points "
        "FROM test_results tr "
        "JOIN test_registrations reg ON tr.test_registration_id = reg.id "
        "JOIN tests t ON reg.test_id = t.id"
    )
    results = connection.execute(query).fetchall()

    for row in results:
        res_id, run_num, points = row
        if points is None:
            continue

        divisor = None
        if run_num in (1, 2, 4, 5):
            divisor = 60.0
        elif run_num in (3, 6):
            divisor = 30.0

        if divisor is not None:
            percentage = (points / divisor) * 100.0
            connection.execute(
                sa.text("UPDATE test_results SET percentage = :perc WHERE id = :id"),
                {"perc": percentage, "id": res_id}
            )
        else:
            print(f"Warning: Test result {res_id} belongs to test number {run_num}, which has no known scale. Leaving unconverted.")

    # Surface results that convert to values outside 0-100
    out_of_range = connection.execute(
        sa.text("SELECT id, percentage FROM test_results WHERE percentage < 0 OR percentage > 100")
    ).fetchall()
    for row in out_of_range:
        print(f"Warning: Test result {row[0]} has a percentage value {row[1]} outside [0, 100].")

    # 2. Drop points column using batch operation for SQLite compatibility
    with op.batch_alter_table('test_results') as batch_op:
        batch_op.drop_column('points')


def downgrade() -> None:
    # Re-add points column
    op.add_column('test_results', sa.Column('points', sa.Integer(), nullable=True))

    # Since we can't easily reverse the floating point conversion perfectly,
    # this is a best effort or just leave it null.
    # But for a proper downgrade, we might try to convert back if possible.
    # However, usually percentage -> points is ambiguous without knowing the scale again.

    with op.batch_alter_table('test_results') as batch_op:
        batch_op.drop_column('percentage')
