"""Convert historical test points to percentages.

Revision ID: 002
Revises: 001
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Keep the old rows while changing the meaning and type of the column.  A
    # batch operation is needed because SQLite cannot alter a column in place.
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column("points", new_column_name="percentage", type_=sa.Float())

    connection = op.get_bind()
    rows = connection.execute(
        sa.text(
            """
            SELECT tr.id, tr.percentage, t.running_number
            FROM test_results AS tr
            JOIN test_registrations AS reg ON reg.id = tr.test_registration_id
            JOIN tests AS t ON t.id = reg.test_id
            WHERE tr.percentage IS NOT NULL
            """
        )
    ).fetchall()
    divisors = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}
    for result_id, points, test_number in rows:
        divisor = divisors.get(test_number)
        if divisor is None:
            print(
                f"WARNING: test result {result_id} has unknown test number "
                f"{test_number}; percentage was not converted"
            )
            continue
        percentage = points / divisor * 100
        if not 0 <= percentage <= 100:
            print(
                f"WARNING: test result {result_id} converted to {percentage}%, "
                "outside the valid 0-100 range"
            )
        connection.execute(
            sa.text("UPDATE test_results SET percentage = :percentage WHERE id = :id"),
            {"percentage": percentage, "id": result_id},
        )


def downgrade() -> None:
    # The historical points cannot be reconstructed losslessly from a
    # percentage, so retain the numeric value when reverting the schema.
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column("percentage", new_column_name="points", type_=sa.Integer())
