"""One-time migration: test result points → percentage

Historical test results were stored as unscaled integer "points".  The scale
was tribal knowledge: tests 1, 2, 4 and 5 were graded out of 60 points, tests
3 and 6 out of 30.  This migration converts every existing result to a
percentage (points / scale * 100) and replaces the ``points`` column with a
``percentage`` (Float) column.

Rules (per spec):
* Results with no recorded score (NULL points) stay NULL.
* A test number outside 1-6 has no known scale: the row is left *unconverted*
  (the raw value is carried through unchanged) and loudly surfaced for review
  by hand.  We never guess a divisor.
* A value that converts outside the 0-100 range is a genuine data-quality
  problem.  It is NOT clamped: the formula is applied as written, the result
  stored, and the row surfaced for review.

The migration is idempotent by construction: it is an Alembic revision, so it
runs exactly once per database (the alembic_version table tracks it).

Revision ID: 002
Revises: 001
Create Date: 2026-03-15 00:00:00.000000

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

# Position of the test within its course → divisor, per the historical scale.
# Tests 1, 2, 4, 5 were out of 60; tests 3 and 6 out of 30.
_DIVISORS: dict[int, int] = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def _convert(bind: sa.engine.Engine | None) -> None:
    """Backfill the new ``percentage`` column from the old ``points`` column."""
    assert bind is not None

    rows = bind.execute(
        sa.text(
            """
            SELECT r.id AS result_id,
                   r.points AS points,
                   t.running_number AS running_number
            FROM test_results r
            JOIN test_registrations tr ON tr.id = r.test_registration_id
            LEFT JOIN tests t ON t.id = tr.test_id
            ORDER BY r.id
            """
        )
    ).fetchall()

    converted = 0
    for row in rows:
        if row.points is None:
            # No recorded score: leave NULL.  Never invent a value.
            continue

        if row.running_number in _DIVISORS:
            divisor = _DIVISORS[row.running_number]
            percentage = row.points * 100 / divisor
            if not (0 <= percentage <= 100):
                # Do NOT clamp — that would destroy the evidence.
                # Store what the formula produces and flag it for review.
                print(
                    f"WARNING: test_result id={row.result_id}: "
                    f"{row.points} points on test #{row.running_number} "
                    f"(scale {divisor}) converts to {percentage!r}%, "
                    f"outside the 0-100 range.  Stored unmodified; "
                    f"please review this row by hand."
                )
            bind.execute(
                sa.text("UPDATE test_results SET percentage = :p WHERE id = :i"),
                {"p": percentage, "i": row.result_id},
            )
            converted += 1
        else:
            # Unknown test number: no known scale.  Leave the value
            # unconverted (carried over, not a percentage) and surface it.
            print(
                f"WARNING: test_result id={row.result_id}: test number "
                f"{row.running_number!r} has no known scale.  The value "
                f"({row.points}) was left UNCONVERTED; please review by hand."
            )
            bind.execute(
                sa.text("UPDATE test_results SET percentage = :p WHERE id = :i"),
                {"p": row.points, "i": row.result_id},
            )

    print(f"points→percentage migration: {converted} result(s) converted.")


def upgrade() -> None:
    # 1. Add the new column; existing rows default to NULL.
    op.add_column("test_results", sa.Column("percentage", sa.Float(), nullable=True))
    # 2. Convert historical data (works on a DB that already holds results).
    _convert(op.get_bind())
    # 3. Drop the old column now that nothing references it.
    op.drop_column("test_results", "points")


def downgrade() -> None:
    op.add_column("test_results", sa.Column("points", sa.Integer(), nullable=True))

    bind = op.get_bind()
    assert bind is not None
    rows = bind.execute(
        sa.text(
            """
            SELECT r.id AS result_id,
                   r.percentage AS percentage,
                   t.running_number AS running_number
            FROM test_results r
            JOIN test_registrations tr ON tr.id = r.test_registration_id
            LEFT JOIN tests t ON t.id = tr.test_id
            """
        )
    ).fetchall()

    for row in rows:
        if row.percentage is None:
            continue
        divisor = _DIVISORS.get(row.running_number)
        if divisor is not None:
            points = row.percentage * divisor / 100
        else:
            points = row.percentage
        bound_points = int(points) if float(points).is_integer() else points
        bind.execute(
            sa.text("UPDATE test_results SET points = :p WHERE id = :i"),
            {"p": bound_points, "i": row.result_id},
        )

    op.drop_column("test_results", "percentage")
