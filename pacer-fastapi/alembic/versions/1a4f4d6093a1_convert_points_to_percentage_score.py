"""convert points to percentage score

Revision ID: 1a4f4d6093a1
Revises: 001
Create Date: 2026-07-31 08:47:38.694826

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = '1a4f4d6093a1'
down_revision: Union[str, None] = '001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Divisor mapping: test running_number -> max points
# Tests 1, 2, 4, 5 are out of 60; tests 3, 6 are out of 30.
DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def upgrade() -> None:
    # Step 1: Add the new 'score' column (nullable Float)
    op.add_column('test_results', sa.Column('score', sa.Float(), nullable=True))

    # Step 2: Convert existing points data to percentage scores.
    # We do this via raw SQL so we can join through test_registrations -> tests
    # to look up the running_number for each result.
    conn = op.get_bind()

    results = conn.execute(sa.text("""
        SELECT tr.id AS result_id, tr.points, t.running_number
        FROM test_results tr
        JOIN test_registrations teg ON tr.test_registration_id = teg.id
        JOIN tests t ON teg.test_id = t.id
        WHERE tr.points IS NOT NULL
    """))

    warnings: list[str] = []

    for row in results:
        result_id: int = row[0]
        points: int = row[1]
        running_number: int = row[2]

        if running_number not in DIVISORS:
            # Unknown test number — cannot convert; leave score as NULL
            warnings.append(
                f"Test result id={result_id} belongs to test "
                f"running_number={running_number} which has no known divisor. "
                f"Left unconverted (score=NULL)."
            )
            continue

        divisor = DIVISORS[running_number]
        percentage = (points / divisor) * 100.0

        # If the converted value is outside 0-100, it indicates data quality
        # issues — do NOT clamp, store what comes out and warn.
        if not (0 <= percentage <= 100):
            warnings.append(
                f"Test result id={result_id}: points={points} on test "
                f"running_number={running_number} converts to {percentage}% "
                f"(outside 0-100 range — data may be incorrect)."
            )

        conn.execute(
            sa.text("UPDATE test_results SET score = :score WHERE id = :id"),
            {"score": percentage, "id": result_id},
        )

    # Print warnings (these appear in migration logs)
    for warning in warnings:
        print(f"WARNING: {warning}")

    # Step 3: Drop the old 'points' column
    op.drop_column('test_results', 'points')


def downgrade() -> None:
    # Add back the points column; we cannot reliably reverse the conversion
    # because the original integer is lost (percentage was rounded).
    op.add_column('test_results', sa.Column('points', sa.INTEGER(), nullable=True))
    op.drop_column('test_results', 'score')
