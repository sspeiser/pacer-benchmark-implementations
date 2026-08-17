"""Convert historical test-result points to percentage

Each pre-existing test result's points value is converted to a percentage by
dividing by the scale for its test's running number (its position within the
course) and multiplying by 100:

* running numbers 1, 2, 4, 5 -> scale 60
* running numbers 3, 6       -> scale 30

Results with no recorded score stay null. Results whose test number has no
known scale are left unconverted and surfaced for manual review. Converted
values outside 0-100 are NOT clamped -- the evidence that something is wrong
is kept and surfaced for review.

The column is renamed from ``points`` to ``percentage`` (and widened to
FLOAT) so that new values -- entered directly as a 0-100 percentage -- are
stored without any divisor lookup.

Idempotent: if the database already has the new shape (``percentage``
column), the migration is a no-op.

Revision ID: 002
Revises: 001
Create Date: 2026-01-02 00:00:00.000000

"""
from __future__ import annotations

import logging

from alembic import op
from sqlalchemy import text

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: str = "001"
branch_labels: list[str] = []
depends_on: list[str] = []

log = logging.getLogger(__name__)

SCALE_BY_RUNNING_NUMBER: dict[int, int] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def _columns_in_table(conn, table: str) -> set[str]:
    return {row[1] for row in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()}


def upgrade() -> None:
    conn = op.get_bind()
    columns = _columns_in_table(conn, "test_results")

    if "percentage" in columns:
        # Already converted -- nothing to do (idempotency guard).
        return

    rows = conn.execute(
        text(
            """
            SELECT r.id, r.points, t.running_number
            FROM test_results AS r
            JOIN test_registrations AS reg ON reg.id = r.test_registration_id
            JOIN tests AS t ON t.id = reg.test_id
            """
        )
    ).fetchall()

    # Surface data-quality problems before mutating anything.
    for result_id, points, running_number in rows:
        if points is None:
            continue  # no recorded score -> stays null
        scale = SCALE_BY_RUNNING_NUMBER.get(running_number)
        if scale is None:
            warning = (
                f"WARNING: test_results.id={result_id}: no known scale for test "
                f"running_number={running_number!r}; value {points!r} left "
                "UNCONVERTED for manual review"
            )
            log.warning(warning)
            print(warning)
            continue
        percentage = points / scale * 100
        if not (0 <= percentage <= 100):
            warning = (
                f"WARNING: test_results.id={result_id}: points={points!r} on test "
                f"running_number={running_number} converts to {percentage!r}, "
                "outside 0-100; stored AS-IS (not clamped) for manual review"
            )
            log.warning(warning)
            print(warning)

    # Add the new column, copy the converted values into it, then drop the
    # old one. The SQL mirrors the documented formula exactly:
    # divide by the scale, then multiply by 100 (unknown scales -> unchanged).
    conn.execute(text("ALTER TABLE test_results ADD COLUMN percentage FLOAT"))
    converted = conn.execute(
        text(
            """
            UPDATE test_results
            SET percentage = CASE
                    WHEN t.running_number IN (1, 2, 4, 5) THEN points / 60.0 * 100
                    WHEN t.running_number IN (3, 6) THEN points / 30.0 * 100
                    ELSE points
                END
            FROM test_registrations AS reg, tests AS t
            WHERE reg.id = test_results.test_registration_id
              AND t.id = reg.test_id
              AND test_results.points IS NOT NULL
            """
        )
    ).rowcount
    print(f"Converted {converted} historical test result(s) from points to percentage.")
    conn.execute(text("ALTER TABLE test_results DROP COLUMN points"))


def downgrade() -> None:
    conn = op.get_bind()
    columns = _columns_in_table(conn, "test_results")
    if "percentage" not in columns:
        return

    conn.execute(text("ALTER TABLE test_results ADD COLUMN points INTEGER"))
    conn.execute(
        text(
            """
            UPDATE test_results
            SET points = CASE
                    WHEN t.running_number IN (1, 2, 4, 5) THEN percentage * 60 / 100
                    WHEN t.running_number IN (3, 6) THEN percentage * 30 / 100
                    ELSE percentage
                END
            FROM test_registrations AS reg, tests AS t
            WHERE reg.id = test_results.test_registration_id
              AND t.id = reg.test_id
              AND test_results.percentage IS NOT NULL
            """
        )
    )
    conn.execute(text("ALTER TABLE test_results DROP COLUMN percentage"))
