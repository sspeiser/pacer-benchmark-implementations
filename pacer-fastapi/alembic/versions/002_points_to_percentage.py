"""Convert test result points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-08-01 00:00:00.000000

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

# Historical maximum points (scale) for each test's sequence number within a
# course. Tests beyond 6 have no known scale and are left unconverted.
SCALE_BY_TEST_NUMBER = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def upgrade() -> None:
    connection = op.get_bind()

    # Snapshot every result together with its test's position within the course.
    # The test number is reached via the registration -> test relationship; it is
    # not an attribute of the result itself.
    rows = connection.execute(
        sa.text(
            """
            SELECT r.id, r.points, t.running_number
            FROM test_results r
            JOIN test_registrations reg ON r.test_registration_id = reg.id
            JOIN tests t ON reg.test_id = t.id
            """
        )
    ).fetchall()

    # Rename the column and change its type. The batch table copy carries the old
    # integer points across; rows below are then converted to a percentage.
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column(
            "points",
            new_column_name="percentage",
            type_=sa.Float(),
            nullable=True,
            existing_type=sa.Integer(),
            existing_nullable=True,
        )

    warnings: list[str] = []
    for row in rows:
        result_id = row[0]
        points = row[1]
        test_number = row[2]

        # No recorded score stays null.
        if points is None:
            continue

        divisor = SCALE_BY_TEST_NUMBER.get(test_number)
        if divisor is None:
            # No known scale for this test number: leave the value unconverted so
            # the raw figure is preserved for review rather than guessed at.
            warnings.append(
                f"test_result {result_id}: test number {test_number} has no known "
                "scale; left unconverted for manual review"
            )
            continue

        percentage = points / divisor * 100
        connection.execute(
            sa.text("UPDATE test_results SET percentage = :pct WHERE id = :id"),
            {"pct": percentage, "id": result_id},
        )

        if percentage < 0 or percentage > 100:
            warnings.append(
                f"test_result {result_id}: converted percentage {percentage} "
                f"(points={points}, test number={test_number}, divisor={divisor}) "
                "is outside 0-100; stored as-is for manual review"
            )

    for warning in warnings:
        print(f"[migration 002] WARNING: {warning}")


def downgrade() -> None:
    # Converting back to integer points is inherently lossy and the original scale
    # cannot be recovered reliably, so the downgrade only restores the old shape.
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column(
            "percentage",
            new_column_name="points",
            type_=sa.Integer(),
            nullable=True,
            existing_type=sa.Float(),
            existing_nullable=True,
        )
