"""Convert test result points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-07-23 00:00:00.000000

Historically a test result's score was stored as a bare integer ("points") with
no stored notion of the scale it was out of. Tests 1, 2, 4 and 5 were graded out
of 60 points; tests 3 and 6 out of 30. This migration converts every existing
score to a percentage (0-100), independent of which test it belongs to.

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

# Divisor (max points) per test's running number.
DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def upgrade() -> None:
    bind = op.get_bind()

    # Add the new percentage column alongside the old points column.
    with op.batch_alter_table("test_results") as batch:
        batch.add_column(sa.Column("percentage", sa.Float(), nullable=True))

    # Convert every existing score. Test number is reached via the result's
    # registration -> test relationship (Test.running_number).
    rows = bind.execute(
        sa.text(
            """
            SELECT tr.id AS result_id, tr.points AS points, t.running_number AS running_number
            FROM test_results tr
            JOIN test_registrations reg ON tr.test_registration_id = reg.id
            JOIN tests t ON reg.test_id = t.id
            """
        )
    ).fetchall()

    for row in rows:
        # A result with no recorded score stays null; do not invent a value.
        if row.points is None:
            continue

        divisor = DIVISORS.get(row.running_number)
        if divisor is None:
            # Unknown scale: leave the value unconverted rather than guessing,
            # and surface it for manual review.
            print(
                f"WARNING: test_result id={row.result_id} belongs to test number "
                f"{row.running_number} (outside 1-6, no known scale); leaving its "
                f"points value {row.points} unconverted for manual review."
            )
            value = float(row.points)
        else:
            value = row.points / divisor * 100
            if value < 0 or value > 100:
                # The score was never on the scale it claims. Do not clamp;
                # store what the formula produces and surface it.
                print(
                    f"WARNING: test_result id={row.result_id} converts to {value} "
                    f"(outside 0-100) from points={row.points} on test number "
                    f"{row.running_number}; storing as-is for manual review."
                )

        bind.execute(
            sa.text("UPDATE test_results SET percentage = :value WHERE id = :id"),
            {"value": value, "id": row.result_id},
        )

    # Drop the now-obsolete points column.
    with op.batch_alter_table("test_results") as batch:
        batch.drop_column("points")


def downgrade() -> None:
    bind = op.get_bind()

    with op.batch_alter_table("test_results") as batch:
        batch.add_column(sa.Column("points", sa.Integer(), nullable=True))

    rows = bind.execute(
        sa.text(
            """
            SELECT tr.id AS result_id, tr.percentage AS percentage, t.running_number AS running_number
            FROM test_results tr
            JOIN test_registrations reg ON tr.test_registration_id = reg.id
            JOIN tests t ON reg.test_id = t.id
            """
        )
    ).fetchall()

    for row in rows:
        if row.percentage is None:
            continue
        divisor = DIVISORS.get(row.running_number)
        if divisor is None:
            value = int(round(row.percentage))
        else:
            value = int(round(row.percentage / 100 * divisor))
        bind.execute(
            sa.text("UPDATE test_results SET points = :value WHERE id = :id"),
            {"value": value, "id": row.result_id},
        )

    with op.batch_alter_table("test_results") as batch:
        batch.drop_column("percentage")
