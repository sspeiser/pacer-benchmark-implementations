"""Convert test results from points to percentage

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
    # Check if percentage column already exists (idempotency)
    inspector = sa.inspect(op.get_bind())
    columns = [col['name'] for col in inspector.get_columns('test_results')]

    if 'percentage' not in columns:
        # Add the percentage column
        op.add_column('test_results', sa.Column('percentage', sa.Float(), nullable=True))

        # Get a bound session for data migration
        bind = op.get_bind()
        session = Session(bind=bind)

        try:
            # Fetch all existing test results
            result_rows = bind.execute(
                sa.text("""
                    SELECT tr.id, tr.points, t.running_number
                    FROM test_results tr
                    JOIN test_registrations treg ON tr.test_registration_id = treg.id
                    JOIN tests t ON treg.test_id = t.id
                """)
            ).fetchall()

            # Mapping of test number to divisor
            divisors = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

            out_of_range_count = 0
            out_of_bounds_count = 0
            warnings = []

            # Convert each result
            for row in result_rows:
                result_id, points, test_number = row

                if points is None:
                    # Null scores stay null
                    bind.execute(
                        sa.text("UPDATE test_results SET percentage = NULL WHERE id = :id"),
                        {"id": result_id}
                    )
                elif test_number not in divisors:
                    # Out of range test number - leave unconverted but store the value
                    out_of_range_count += 1
                    # We still need to preserve the value, store it as-is for now
                    # and note it in the warning
                    bind.execute(
                        sa.text("UPDATE test_results SET percentage = :percentage WHERE id = :id"),
                        {"percentage": float(points), "id": result_id}
                    )
                    warnings.append(f"Result {result_id}: Test number {test_number} is outside 1-6 range. Value stored as {points} (not converted).")
                else:
                    divisor = divisors[test_number]
                    percentage = (points / divisor) * 100

                    if not (0 <= percentage <= 100):
                        out_of_bounds_count += 1
                        warnings.append(f"Result {result_id}: Test {test_number} - converted {points} to {percentage}% which is outside 0-100 range.")

                    bind.execute(
                        sa.text("UPDATE test_results SET percentage = :percentage WHERE id = :id"),
                        {"percentage": percentage, "id": result_id}
                    )

            if out_of_range_count > 0:
                print(f"\nWARNING: {out_of_range_count} test result(s) have test numbers outside 1-6:")
                for w in warnings[:out_of_range_count]:
                    print(f"  {w}")

            if out_of_bounds_count > 0:
                print(f"\nWARNING: {out_of_bounds_count} test result(s) converted to values outside 0-100 range:")
                for w in warnings[out_of_range_count:]:
                    print(f"  {w}")

        finally:
            session.close()

        # Drop the old points column
        op.drop_column('test_results', 'points')


def downgrade() -> None:
    # Add back the points column
    op.add_column('test_results', sa.Column('points', sa.Integer(), nullable=True))

    # Reverse the conversion (percentage -> points)
    bind = op.get_bind()
    session = Session(bind=bind)

    try:
        # Fetch all existing test results with percentage
        result_rows = bind.execute(
            sa.text("""
                SELECT tr.id, tr.percentage, t.running_number
                FROM test_results tr
                JOIN test_registrations treg ON tr.test_registration_id = treg.id
                JOIN tests t ON treg.test_id = t.id
            """)
        ).fetchall()

        # Mapping of test number to divisor
        divisors = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

        # Reverse conversion
        for row in result_rows:
            result_id, percentage, test_number = row

            if percentage is None:
                bind.execute(
                    sa.text("UPDATE test_results SET points = NULL WHERE id = :id"),
                    {"id": result_id}
                )
            elif test_number in divisors:
                divisor = divisors[test_number]
                points = int((percentage / 100) * divisor)
                bind.execute(
                    sa.text("UPDATE test_results SET points = :points WHERE id = :id"),
                    {"points": points, "id": result_id}
                )
            else:
                # For out-of-range test numbers, the percentage was stored as-is
                # so we just convert it back to int
                points = int(percentage)
                bind.execute(
                    sa.text("UPDATE test_results SET points = :points WHERE id = :id"),
                    {"points": points, "id": result_id}
                )

    finally:
        session.close()

    # Drop the percentage column
    op.drop_column('test_results', 'percentage')
