"""Convert test result points to a 0-100 percentage score

Revision ID: 002
Revises: 001
Create Date: 2026-08-10 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Historical grading scales: test number within its course -> maximum points.
DIVISOR_BY_TEST_NUMBER = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def upgrade() -> None:
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column(
            "points",
            new_column_name="score",
            type_=sa.Float(),
            existing_type=sa.Integer(),
            existing_nullable=True,
        )

    conn = op.get_bind()
    rows = conn.execute(
        sa.text(
            """
            SELECT tr.id, tr.score, t.running_number
            FROM test_results tr
            JOIN test_registrations reg ON reg.id = tr.test_registration_id
            JOIN tests t ON t.id = reg.test_id
            WHERE tr.score IS NOT NULL
            """
        )
    ).fetchall()

    for result_id, points, test_number in rows:
        divisor = DIVISOR_BY_TEST_NUMBER.get(test_number)
        if divisor is None:
            print(
                f"WARNING: test_results id={result_id} belongs to test number "
                f"{test_number}, which has no known points scale; value {points} "
                f"left unconverted — review by hand."
            )
            continue
        percentage = points / divisor * 100
        if percentage < 0 or percentage > 100:
            print(
                f"WARNING: test_results id={result_id}: {points} points on test "
                f"number {test_number} (scale {divisor}) converts to {percentage}, "
                f"outside 0-100 — stored unclamped, review by hand."
            )
        conn.execute(
            sa.text("UPDATE test_results SET score = :score WHERE id = :id"),
            {"score": percentage, "id": result_id},
        )


def downgrade() -> None:
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column(
            "score",
            new_column_name="points",
            type_=sa.Integer(),
            existing_type=sa.Float(),
            existing_nullable=True,
        )
