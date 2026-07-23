"""Convert test_results.points to test_results.percentage

The old ``points`` value was a bare integer with no stored scale. Historically
tests 1, 2, 4 and 5 were graded out of 60 points and tests 3 and 6 out of 30.
This migration converts every existing result to a 0-100 percentage:

    percentage = points / divisor * 100

The divisor is looked up from the test's running number (its position within the
course), reached via result -> registration -> test. Rows that cannot be safely
converted (null score, unknown test number, or a converted value outside 0-100)
are handled per spec and surfaced as warnings rather than guessed or clamped.

Revision ID: 002
Revises: 001
Create Date: 2026-07-23 00:00:00.000000

"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: str | None = "001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Divisor per test running number (position within its course).
DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def _has_column(bind: sa.engine.Connection, table: str, column: str) -> bool:
    inspector = sa.inspect(bind)
    return column in {col["name"] for col in inspector.get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()

    # Idempotency guard: if a previous (partial) run already produced the new
    # shape, there is nothing to do.
    if _has_column(bind, "test_results", "percentage"):
        return

    op.add_column("test_results", sa.Column("percentage", sa.Float(), nullable=True))

    rows = bind.execute(
        sa.text(
            "SELECT tr.id AS result_id, tr.points AS points, t.running_number AS running_number "
            "FROM test_results tr "
            "JOIN test_registrations reg ON tr.test_registration_id = reg.id "
            "JOIN tests t ON reg.test_id = t.id"
        )
    ).fetchall()

    unconverted: list[tuple[int, int, int]] = []
    out_of_range: list[tuple[int, int, int, float]] = []

    for row in rows:
        # A result with no recorded score stays null; do not invent a value.
        if row.points is None:
            continue

        rn = row.running_number
        if rn in DIVISORS:
            value = row.points / DIVISORS[rn] * 100
            # Do not clamp: a value outside 0-100 is a genuine data problem worth
            # surfacing, not hiding.
            if value < 0 or value > 100:
                out_of_range.append((row.result_id, row.points, rn, value))
        else:
            # Unknown scale for this test number: leave the value unconverted
            # (store the raw points, untransformed) and surface it for review.
            value = float(row.points)
            unconverted.append((row.result_id, row.points, rn))

        bind.execute(
            sa.text("UPDATE test_results SET percentage = :val WHERE id = :id"),
            {"val": value, "id": row.result_id},
        )

    for result_id, points, rn in unconverted:
        print(
            f"WARNING: test_result id={result_id} belongs to test number {rn}, which is "
            f"outside the known range 1-6 and has no scale; left points value {points} "
            f"unconverted for manual review."
        )
    for result_id, points, rn, value in out_of_range:
        print(
            f"WARNING: test_result id={result_id} (test number {rn}) converted from points "
            f"{points} to {value}, which is outside 0-100; stored unclamped for manual review."
        )

    with op.batch_alter_table("test_results") as batch_op:
        batch_op.drop_column("points")


def downgrade() -> None:
    bind = op.get_bind()
    if _has_column(bind, "test_results", "points"):
        return

    op.add_column("test_results", sa.Column("points", sa.Integer(), nullable=True))

    rows = bind.execute(
        sa.text(
            "SELECT tr.id AS result_id, tr.percentage AS percentage, t.running_number AS running_number "
            "FROM test_results tr "
            "JOIN test_registrations reg ON tr.test_registration_id = reg.id "
            "JOIN tests t ON reg.test_id = t.id"
        )
    ).fetchall()

    for row in rows:
        if row.percentage is None:
            continue
        rn = row.running_number
        if rn in DIVISORS:
            value = round(row.percentage / 100 * DIVISORS[rn])
        else:
            value = round(row.percentage)
        bind.execute(
            sa.text("UPDATE test_results SET points = :val WHERE id = :id"),
            {"val": value, "id": row.result_id},
        )

    with op.batch_alter_table("test_results") as batch_op:
        batch_op.drop_column("percentage")
