"""Convert test result points to percentage

Test results previously stored a raw integer ("points") whose scale depended on
the test's position within its course. From now on the score is stored as a
percentage (0-100, fractional allowed). This migration widens the column to a
float and converts every existing score by dividing by the test's historical
scale and multiplying by 100:

  test 1, 2, 4, 5 -> out of 60
  test 3, 6       -> out of 30

Results with no recorded score stay null. Results whose test number has no known
scale, or whose converted value lands outside 0-100, are not clamped or guessed:
they are stored as-is and printed for manual review.

Revision ID: 002
Revises: 001
Create Date: 2026-08-08 00:00:00.000000

"""
from __future__ import annotations

import sys
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: str | None = "001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Historical points scale per test number (1-based position within a course).
TEST_SCALES: dict[int, int] = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def upgrade() -> None:
    bind = op.get_bind()

    # Widen the column so fractional percentages can be stored. Batch mode is
    # required on SQLite (no ALTER COLUMN support).
    with op.batch_alter_table("test_results", schema=None) as batch_op:
        batch_op.alter_column(
            "points",
            existing_type=sa.Integer(),
            type_=sa.Float(),
            existing_nullable=True,
        )

    # Convert every existing score from points to percentage.
    rows = bind.execute(
        sa.text(
            "SELECT id, test_registration_id, points FROM test_results "
            "WHERE points IS NOT NULL"
        )
    ).fetchall()

    warnings: list[str] = []
    for row in rows:
        reg = bind.execute(
            sa.text("SELECT test_id FROM test_registrations WHERE id = :rid"),
            {"rid": row.test_registration_id},
        ).first()
        if reg is None:
            warnings.append(
                f"test_results id={row.id}: no test registration "
                f"(test_registration_id={row.test_registration_id}); "
                f"score left unconverted for manual review"
            )
            continue
        test = bind.execute(
            sa.text("SELECT running_number FROM tests WHERE id = :tid"),
            {"tid": reg.test_id},
        ).first()
        if test is None:
            warnings.append(
                f"test_results id={row.id}: registration {reg.test_id} has no "
                f"test; score left unconverted for manual review"
            )
            continue
        test_number = test.running_number
        divisor = TEST_SCALES.get(test_number)
        if divisor is None:
            warnings.append(
                f"test_results id={row.id}: test number {test_number} has no "
                f"known scale; score ({row.points} pts) left unconverted for "
                f"manual review"
            )
            continue

        percentage = row.points / divisor * 100
        if percentage < 0 or percentage > 100:
            warnings.append(
                f"test_results id={row.id}: converted {row.points} pts on test "
                f"{test_number} to {percentage}%, which is outside 0-100; "
                f"stored as-is (not clamped) for manual review"
            )
        bind.execute(
            sa.text("UPDATE test_results SET points = :pct WHERE id = :id"),
            {"pct": percentage, "id": row.id},
        )

    for warning in warnings:
        print(f"WARNING: {warning}", file=sys.stderr)


def downgrade() -> None:
    bind = op.get_bind()

    # Convert percentages back to points on the historical scale.
    rows = bind.execute(
        sa.text(
            "SELECT id, test_registration_id, points FROM test_results "
            "WHERE points IS NOT NULL"
        )
    ).fetchall()
    for row in rows:
        reg = bind.execute(
            sa.text("SELECT test_id FROM test_registrations WHERE id = :rid"),
            {"rid": row.test_registration_id},
        ).first()
        if reg is None:
            continue
        test = bind.execute(
            sa.text("SELECT running_number FROM tests WHERE id = :tid"),
            {"tid": reg.test_id},
        ).first()
        if test is None:
            continue
        divisor = TEST_SCALES.get(test.running_number)
        if divisor is None:
            continue
        points = row.points / 100 * divisor
        bind.execute(
            sa.text("UPDATE test_results SET points = :pts WHERE id = :id"),
            {"pts": points, "id": row.id},
        )

    with op.batch_alter_table("test_results", schema=None) as batch_op:
        batch_op.alter_column(
            "points",
            existing_type=sa.Float(),
            type_=sa.Integer(),
            existing_nullable=True,
        )
