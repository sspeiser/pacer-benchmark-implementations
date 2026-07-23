"""Convert test result points to percentage scores

Revision ID: 002
Revises: 001
Create Date: 2026-07-23 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.orm import Session

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Get connection for raw SQL access
    conn = op.get_bind()

    # Try to add score column - if it exists, migration has already run (idempotency)
    try:
        op.add_column("test_results", sa.Column("score", sa.Float(), nullable=True))
    except Exception:
        # Column already exists, migration has already run
        return

    # Define divisors by test number
    divisors = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

    # Migrate existing points to percentages
    # We need to join with test_registrations -> test to get test.running_number
    query = """
    SELECT tr.id, tr.points, t.running_number
    FROM test_results tr
    JOIN test_registrations treg ON tr.test_registration_id = treg.id
    JOIN tests t ON treg.test_id = t.id
    WHERE tr.points IS NOT NULL
    """

    results = conn.execute(sa.text(query)).fetchall()

    warnings = []
    for result_id, points, test_number in results:
        # Get divisor for this test number
        divisor = divisors.get(test_number)

        if divisor is None:
            # Out-of-range test number
            warnings.append(f"Result ID {result_id}: test number {test_number} not in known scale (1-6), leaving unconverted")
            continue

        # Convert to percentage
        percentage = (points / divisor) * 100

        # Check if converted value is outside 0-100
        if percentage < 0 or percentage > 100:
            warnings.append(
                f"Result ID {result_id}: points {points} on test {test_number} converts to {percentage}%, outside 0-100 range"
            )

        # Store the percentage (even if out of range)
        conn.execute(
            sa.text("UPDATE test_results SET score = :score WHERE id = :id"),
            {"score": percentage, "id": result_id},
        )

    # Print warnings to stdout
    if warnings:
        print("\n=== Migration Warnings ===")
        for warning in warnings:
            print(f"WARNING: {warning}")
        print("=========================\n")

    # Drop old points column
    op.drop_column("test_results", "points")


def downgrade() -> None:
    # Add back points column
    op.add_column("test_results", sa.Column("points", sa.Integer(), nullable=True))

    # Reverse the migration: convert score back to points
    conn = op.get_bind()
    divisors = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

    query = """
    SELECT tr.id, tr.score, t.running_number
    FROM test_results tr
    JOIN test_registrations treg ON tr.test_registration_id = treg.id
    JOIN tests t ON treg.test_id = t.id
    WHERE tr.score IS NOT NULL
    """

    results = conn.execute(sa.text(query)).fetchall()

    for result_id, score, test_number in results:
        divisor = divisors.get(test_number, 60)  # Default to 60 if unknown
        points = int((score / 100) * divisor)
        conn.execute(
            sa.text("UPDATE test_results SET points = :points WHERE id = :id"),
            {"points": points, "id": result_id},
        )

    # Drop score column
    op.drop_column("test_results", "score")
