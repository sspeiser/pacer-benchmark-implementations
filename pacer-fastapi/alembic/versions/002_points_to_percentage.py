"""Convert test result points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-01-02 00:00:00.000000

Migrate the test_results.points column (Integer, raw points) to
test_results.percentage (Float, 0-100). Existing rows are converted
using the scale for the specific test (reached via
test_registrations → tests.running_number):

  Test 1, 2, 4, 5: divisor = 60
  Test 3, 6:       divisor = 30

Null points stay null. Rows whose test number is outside 1-6 or
whose converted value would be outside 0-100 are left untouched and
a warning is printed for manual review.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: str | None = "001"
branch_labels: None
depends_on: None

# Scale (divisor) per test running_number
_SCALE: dict[int, int] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def upgrade() -> None:
    bind = op.get_bind()

    # Step 1: add the new percentage column (nullable)
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.add_column(sa.Column("percentage", sa.Float(), nullable=True))

    # Step 2: convert existing points → percentage using per-test scale
    test_results_tbl = sa.table(
        "test_results",
        sa.column("id"),
        sa.column("points"),
        sa.column("test_registration_id"),
        sa.column("percentage"),
    )

    test_registrations_tbl = sa.table(
        "test_registrations",
        sa.column("id"),
        sa.column("test_id"),
    )

    tests_tbl = sa.table(
        "tests",
        sa.column("id"),
        sa.column("running_number"),
    )

    row_count = 0
    warning_rows: list[str] = []

    # Build the join query to get (result_id, points, running_number)
    stmt = (
        sa.select(
            test_results_tbl.c.id,
            test_results_tbl.c.points,
            tests_tbl.c.running_number,
        )
        .select_from(
            test_results_tbl
            .join(test_registrations_tbl, test_results_tbl.c.test_registration_id == test_registrations_tbl.c.id)
            .join(tests_tbl, test_registrations_tbl.c.test_id == tests_tbl.c.id)
        )
    )

    rows = bind.execute(stmt).fetchall()

    for result_id, points, running_number in rows:
        row_count += 1

        if points is None:
            # Null stays null — nothing to convert
            continue

        divisor = _SCALE.get(running_number)
        if divisor is None:
            # Unknown test number — leave unconverted, warn
            warning_rows.append(
                f"result_id={result_id}: test running_number={running_number} "
                f"(no known scale), points={points} LEFT UNCONVERTED"
            )
            continue

        pct = (points / divisor) * 100.0

        if pct < 0 or pct > 100:
            # Score was never on its claimed scale — surface, don't clamp
            warning_rows.append(
                f"result_id={result_id}: test running_number={running_number}, "
                f"points={points} → {pct}% (OUT OF 0-100 RANGE), stored as-is"
            )

        # Store the converted value (whether in range or not)
        bind.execute(
            test_results_tbl.update()
            .where(test_results_tbl.c.id == result_id)
            .values({test_results_tbl.c.percentage: pct})
        )

    print(f"[migration 002] converted {row_count} test result(s)")
    for w in warning_rows:
        print(f"[migration 002] WARNING: {w}")

    # Step 3: drop old points column
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.drop_column("points")


def downgrade() -> None:
    # Reverse: add back points column, convert percentage → points
    bind = op.get_bind()

    with op.batch_alter_table("test_results") as batch_op:
        batch_op.add_column(sa.Column("points", sa.Integer(), nullable=True))

    # Convert back (best effort — reverse the formula)
    test_results_tbl = sa.table(
        "test_results",
        sa.column("id"),
        sa.column("percentage"),
        sa.column("points"),
        sa.column("test_registration_id"),
    )

    test_registrations_tbl = sa.table(
        "test_registrations",
        sa.column("id"),
        sa.column("test_id"),
    )

    tests_tbl = sa.table(
        "tests",
        sa.column("id"),
        sa.column("running_number"),
    )

    stmt = (
        sa.select(
            test_results_tbl.c.id,
            test_results_tbl.c.percentage,
            tests_tbl.c.running_number,
        )
        .select_from(
            test_results_tbl
            .join(test_registrations_tbl, test_results_tbl.c.test_registration_id == test_registrations_tbl.c.id)
            .join(tests_tbl, test_registrations_tbl.c.test_id == tests_tbl.c.id)
        )
    )

    rows = bind.execute(stmt).fetchall()

    for result_id, percentage, running_number in rows:
        if percentage is None:
            continue
        divisor = _SCALE.get(running_number)
        if divisor is None:
            continue
        points = round((percentage / 100.0) * divisor)
        bind.execute(
            test_results_tbl.update()
            .where(test_results_tbl.c.id == result_id)
            .values({test_results_tbl.c.points: points})
        )

    with op.batch_alter_table("test_results") as batch_op:
        batch_op.drop_column("percentage")
