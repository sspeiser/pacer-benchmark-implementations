"""Convert test result points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-01-02 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text, insert, select, Table, Column, Integer, ForeignKey, MetaData

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add the new percentage column
    op.add_column("test_results", sa.Column("percentage", sa.Float(), nullable=True))

    # Get a connection to execute raw SQL
    conn = op.get_bind()

    # Define the divisor map based on test running_number
    divisor_map = {
        1: 60,
        2: 60,
        3: 30,
        4: 60,
        5: 60,
        6: 30,
    }

    # Query to get all test results with their test numbers
    # Use a JOIN to get the test number from the test_registrations -> tests relationship
    query_str = """
        SELECT tr.id, tr.points, t.running_number
        FROM test_results tr
        JOIN test_registrations treg ON tr.test_registration_id = treg.id
        JOIN tests t ON treg.test_id = t.id
        WHERE tr.points IS NOT NULL
    """

    results = list(conn.execute(text(query_str)))

    out_of_range_results = []
    unconverted_results = []

    # Process each result and update it with the converted percentage
    for row in results:
        result_id = row[0]
        points = row[1]
        test_number = row[2]

        # Check if test number is in the known range (1-6)
        if test_number not in divisor_map:
            unconverted_results.append((result_id, points, test_number))
            # Update with NULL percentage (leave unconverted)
            update_stmt = text(
                "UPDATE test_results SET percentage = NULL WHERE id = :id"
            )
            conn.execute(update_stmt, {"id": result_id})
            continue

        divisor = divisor_map[test_number]
        percentage = (points / divisor) * 100

        # Check if the resulting percentage is outside 0-100
        if percentage < 0 or percentage > 100:
            out_of_range_results.append((result_id, points, test_number, percentage))

        # Update the test result with the converted percentage
        update_stmt = text(
            "UPDATE test_results SET percentage = :percentage WHERE id = :id"
        )
        conn.execute(update_stmt, {"percentage": percentage, "id": result_id})

    conn.commit()

    # Print warnings for edge cases
    if unconverted_results:
        print(
            f"\nWARNING: {len(unconverted_results)} test results have test numbers outside 1-6 "
            "and were not converted. These rows were left with NULL percentage:"
        )
        for result_id, points, test_number in unconverted_results:
            print(f"  - test_results.id={result_id}: points={points}, test_number={test_number}")

    if out_of_range_results:
        print(
            f"\nWARNING: {len(out_of_range_results)} test results converted to percentages outside 0-100. "
            "This indicates the score was never on its test's scale:"
        )
        for result_id, points, test_number, percentage in out_of_range_results:
            print(
                f"  - test_results.id={result_id}: points={points}, test_number={test_number}, "
                f"converted_percentage={percentage}"
            )

    # Drop the old points column
    op.drop_column("test_results", "points")


def downgrade() -> None:
    # Add back the points column
    op.add_column("test_results", sa.Column("points", sa.Integer(), nullable=True))

    # Reverse the conversion (percentage / 100 * divisor)
    conn = op.get_bind()

    divisor_map = {
        1: 60,
        2: 60,
        3: 30,
        4: 60,
        5: 60,
        6: 30,
    }

    query_str = """
        SELECT tr.id, tr.percentage, t.running_number
        FROM test_results tr
        JOIN test_registrations treg ON tr.test_registration_id = treg.id
        JOIN tests t ON treg.test_id = t.id
        WHERE tr.percentage IS NOT NULL
    """

    results = list(conn.execute(text(query_str)))

    for row in results:
        result_id = row[0]
        percentage = row[1]
        test_number = row[2]

        if test_number in divisor_map:
            divisor = divisor_map[test_number]
            points = int((percentage / 100) * divisor)
            update_stmt = text(
                "UPDATE test_results SET points = :points WHERE id = :id"
            )
            conn.execute(update_stmt, {"points": points, "id": result_id})

    conn.commit()

    # Drop the percentage column
    op.drop_column("test_results", "percentage")
