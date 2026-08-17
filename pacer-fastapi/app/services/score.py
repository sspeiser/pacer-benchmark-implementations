"""Percentage-score conversion.

Test scores were originally recorded as unscaled integer points; the grading
scale was tribal knowledge (tests 1, 2, 4, 5 out of 60; tests 3 and 6 out of
30). This module holds the one-time, idempotent conversion of legacy points to
a 0-100 percentage stored on ``TestResult.score``.
"""

from __future__ import annotations

from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection

# Legacy grading scale keyed by test running number (1 = first test of the course).
LEGACY_TEST_SCALES: dict[int, int] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def apply_points_to_score_migration(conn: Connection) -> None:
    """Convert ``test_results.points`` to a 0-100 ``test_results.score``.

    Idempotent and safe against any of the three column shapes the table may
    be found in: ``points`` only (old), both (partially applied), or neither
    (already migrated / freshly created). Rows without a score stay null.
    Rows whose test has no known legacy scale are left unconverted and printed
    for manual review; rows that convert outside 0-100 are stored as-is and
    printed — never clamped.
    """
    inspector = inspect(conn)
    if not inspector.has_table("test_results"):
        return

    columns = {column["name"] for column in inspector.get_columns("test_results")}
    has_points = "points" in columns
    has_score = "score" in columns

    if has_score and not has_points:
        return  # Already migrated.

    if has_points and not has_score:
        conn.execute(text("ALTER TABLE test_results ADD COLUMN score FLOAT"))

    case = " ".join(f"WHEN {num} THEN {scale}" for num, scale in LEGACY_TEST_SCALES.items())
    conn.execute(
        text(
            f"""
            UPDATE test_results
            SET score = points * 100.0 / (CASE tests.running_number {case} END)
            FROM test_registrations
            JOIN tests ON tests.id = test_registrations.test_id
            WHERE test_results.test_registration_id = test_registrations.id
              AND test_results.points IS NOT NULL
              AND test_results.score IS NULL
            """
        )
    )

    _surface_unconverted_rows(conn)
    _surface_out_of_range_rows(conn)

    if has_points:
        conn.execute(text("ALTER TABLE test_results DROP COLUMN points"))


def _surface_unconverted_rows(conn: Connection) -> None:
    rows = conn.execute(
        text(
            """
            SELECT tr.id AS result_id,
                   u.email AS email,
                   tests.running_number AS test_number,
                   tr.points AS points
            FROM test_results tr
            JOIN test_registrations reg ON reg.id = tr.test_registration_id
            LEFT JOIN tests ON tests.id = reg.test_id
            JOIN users u ON u.id = reg.user_id
            WHERE tr.points IS NOT NULL AND tr.score IS NULL
            """
        )
    ).fetchall()
    for row in rows:
        print(
            f"WARNING: test result {row.result_id} (user {row.email}, test #{row.test_number}) "
            f"left unconverted — {row.points} points has no known legacy scale. Review manually."
        )


def _surface_out_of_range_rows(conn: Connection) -> None:
    rows = conn.execute(
        text(
            """
            SELECT tr.id AS result_id,
                   u.email AS email,
                   tests.running_number AS test_number,
                   tr.score AS score
            FROM test_results tr
            JOIN test_registrations reg ON reg.id = tr.test_registration_id
            LEFT JOIN tests ON tests.id = reg.test_id
            JOIN users u ON u.id = reg.user_id
            WHERE tr.score IS NOT NULL AND tr.score NOT BETWEEN 0 AND 100
            """
        )
    ).fetchall()
    for row in rows:
        print(
            f"WARNING: test result {row.result_id} (user {row.email}, test #{row.test_number}) "
            f"converted to {row.score}, outside 0-100. Not clamped — review manually."
        )
