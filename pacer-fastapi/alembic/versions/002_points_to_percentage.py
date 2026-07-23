"""Convert test result points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-01-02 00:00:00.000000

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


def upgrade() -> None:
    # Add the new percentage column
    op.add_column("test_results", sa.Column("percentage", sa.Float(), nullable=True))

    # Migrate data from points to percentage
    bind = op.get_bind()

    # Query all test results with points
    test_results = bind.execute(
        sa.text("""
            SELECT tr.id, tr.points, t.running_number
            FROM test_results tr
            JOIN test_registrations treg ON tr.test_registration_id = treg.id
            JOIN tests t ON treg.test_id = t.id
            WHERE tr.points IS NOT NULL
        """)
    ).fetchall()

    # Divisor mapping: test 1,2,4,5 = 60; test 3,6 = 30
    divisor_map = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

    warnings = []
    for result_id, points, test_number in test_results:
        divisor = divisor_map.get(test_number)

        if divisor is None:
            # Test number outside 1-6: don't convert, surface warning
            warnings.append(f"Test result ID {result_id}: test number {test_number} is outside 1-6, skipping conversion")
            continue

        # Convert: percentage = (points / divisor) * 100
        percentage = (points / divisor) * 100

        # Check if result is outside 0-100: surface warning but store anyway
        if percentage < 0 or percentage > 100:
            warnings.append(f"Test result ID {result_id}: converted to {percentage}%, outside 0-100 range")

        bind.execute(
            sa.text("""
                UPDATE test_results
                SET percentage = :percentage
                WHERE id = :id
            """),
            {"percentage": percentage, "id": result_id}
        )

    if warnings:
        print("\nWarnings during test result migration:")
        for warning in warnings:
            print(f"  {warning}")

    # Drop the old points column
    op.drop_column("test_results", "points")


def downgrade() -> None:
    # Add the points column back
    op.add_column("test_results", sa.Column("points", sa.Integer(), nullable=True))

    # Reverse the migration: percentage back to points
    bind = op.get_bind()

    test_results = bind.execute(
        sa.text("""
            SELECT tr.id, tr.percentage, t.running_number
            FROM test_results tr
            JOIN test_registrations treg ON tr.test_registration_id = treg.id
            JOIN tests t ON treg.test_id = t.id
            WHERE tr.percentage IS NOT NULL
        """)
    ).fetchall()

    divisor_map = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

    for result_id, percentage, test_number in test_results:
        divisor = divisor_map.get(test_number)
        if divisor is not None:
            points = int((percentage / 100) * divisor)
            bind.execute(
                sa.text("""
                    UPDATE test_results
                    SET points = :points
                    WHERE id = :id
                """),
                {"points": points, "id": result_id}
            )

    # Drop the percentage column
    op.drop_column("test_results", "percentage")
