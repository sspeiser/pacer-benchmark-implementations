"""One-time historical data migration: raw test points → percentage (0-100).

Historical test results stored a bare points value on a per-test scale that was
tribal knowledge. This converts ``test_results.points`` into ``percentage`` by
dividing by the scale of the test's position within its course:

    percentage = points / SCALE_BY_TEST_NUMBER[test_number] * 100

The function is idempotent: once the ``points`` column is gone it is a no-op,
so it is safe to invoke from both the Alembic revision and application startup.
"""

from __future__ import annotations

from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection

#: Historical grading scale per test position within a course (test 1 → 60 pts, ...).
SCALE_BY_TEST_NUMBER: dict[int, int] = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def _test_result_columns(conn: Connection) -> set[str]:
    return {c["name"] for c in inspect(conn).get_columns("test_results")}


def migrate_points_to_percentage(conn: Connection) -> None:
    """Convert stored points to percentages and drop the old ``points`` column.

    - Rows without a score stay null — no value is invented.
    - Rows whose test number has no known scale (outside 1-6) are left
      unconverted (raw value kept) and reported for manual review.
    - Rows that convert outside 0-100 are stored as-is (no clamping) and
      reported — the out-of-range value is evidence of a data-quality problem.
    """
    columns = _test_result_columns(conn)
    if "points" not in columns:
        return  # Already migrated (or fresh database) — nothing to do.

    if "percentage" not in columns:
        conn.execute(text("ALTER TABLE test_results ADD COLUMN percentage FLOAT"))

    rows = conn.execute(
        text(
            """
            SELECT tr.id AS result_id,
                   tr.points AS points,
                   t.running_number AS test_number,
                   u.email AS user_email
            FROM test_results tr
            JOIN test_registrations reg ON reg.id = tr.test_registration_id
            JOIN tests t ON t.id = reg.test_id
            JOIN users u ON u.id = reg.user_id
            WHERE tr.points IS NOT NULL
            """
        )
    ).fetchall()

    unconverted: list[str] = []
    out_of_range: list[str] = []
    for row in rows:
        divisor = SCALE_BY_TEST_NUMBER.get(row.test_number)
        if divisor is None:
            # No known scale for this test position — keep the raw value rather
            # than guessing, and surface it for review by hand.
            conn.execute(
                text("UPDATE test_results SET percentage = points WHERE id = :id"),
                {"id": row.result_id},
            )
            unconverted.append(
                f"test result {row.result_id} ({row.user_email}, test #{row.test_number}, {row.points} pts)"
            )
            continue

        percentage = row.points / divisor * 100
        conn.execute(
            text("UPDATE test_results SET percentage = :percentage WHERE id = :id"),
            {"percentage": percentage, "id": row.result_id},
        )
        if not 0 <= percentage <= 100:
            out_of_range.append(
                f"test result {row.result_id} ({row.user_email}, test #{row.test_number}, "
                f"{row.points} pts -> {percentage}%)"
            )

    conn.execute(text("ALTER TABLE test_results DROP COLUMN points"))

    if unconverted:
        print("WARNING: test result(s) left unconverted (test number outside 1-6):")
        for message in unconverted:
            print(f"  - {message}")
    if out_of_range:
        print("WARNING: test result(s) converted outside the 0-100 range (stored as-is, no clamping):")
        for message in out_of_range:
            print(f"  - {message}")
