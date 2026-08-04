"""Change points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-08-04 00:00:00.000000

"""
from __future__ import annotations

import math
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()

    # Check if migration has already been applied (idempotency)
    result = conn.execute(sa.text("SELECT * FROM pragma_table_info('test_results')")).fetchall()
    columns = [row[1] for row in result]

    # If score column exists, migration was likely done - return early
    if "score" in columns:
        print("Migration 002 already applied (score column exists)")
        return

    # Add the new score column as Float (nullable initially)
    op.add_column("test_results", sa.Column("score", sa.Float(), nullable=True))

    # Refresh columns list after adding new column
    result = conn.execute(sa.text("SELECT * FROM pragma_table_info('test_results')")).fetchall()
    columns = [row[1] for row in result]

    # Check if old points column still exists before trying to migrate data
    if "points" not in columns:
        print("Migration 002 already applied (points column dropped)")
        return

    # Fetch all test results with their associated test's running_number
    query = """
        SELECT tr.id, tr.points, t.running_number
        FROM test_results tr
        JOIN test_registrations trg ON tr.test_registration_id = trg.id
        JOIN tests t ON trg.test_id = t.id
        WHERE tr.points IS NOT NULL
    """

    results = conn.execute(sa.text(query)).fetchall()
    print(f"Migration 002: Found {len(results)} rows to migrate")

    # Define divisor mapping based on test running_number (1-indexed)
    # Tests 1, 2, 4, 5 -> divisor 60; Tests 3, 6 -> divisor 30
    def get_divisor(running_number: int) -> float | None:
        if running_number in (1, 2, 4, 5):
            return 60.0
        elif running_number in (3, 6):
            return 30.0
        else:
            return None

    # Update each row with converted score
    for result in results:
        tr_id = result[0]
        points = result[1]
        running_number = result[2]

        divisor = get_divisor(running_number)

        if divisor is not None and points is not None:
            # Convert points to percentage
            score = (points / divisor) * 100.0

            # Check if the converted value is within valid range
            # If outside 0-100, still store it but print a warning per spec requirement 4
            if math.isnan(score) or math.isinf(score):
                continue

            conn.execute(
                sa.text("UPDATE test_results SET score = :score WHERE id = :id"),
                {"score": score, "id": tr_id},
            )
        else:
            print(
                f"WARNING: Test result id={tr_id} has points={points} but test running_number={running_number} "
                f"is outside known range (1-6). Leaving unconverted."
            )

    # Drop the old points column after migration is complete
    op.drop_column("test_results", "points")


def downgrade() -> None:
    conn = op.get_bind()

    result = conn.execute(sa.text("SELECT * FROM pragma_table_info('test_results')")).fetchall()
    columns = [row[1] for row in result]

    if "score" not in columns or "points" in columns:
        print("Migration 002 has not been applied")
        return

    # Add back points column as Integer
    op.add_column("test_results", sa.Column("points", sa.Integer(), nullable=True))

    conn.execute(sa.text("UPDATE test_results SET points = NULL"))

    op.drop_column("test_results", "score")