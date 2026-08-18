"""One-time conversion of historical test-result points to percentages.

Scores were historically stored as bare points on an implicit per-test scale:
tests 1, 2, 4 and 5 were graded out of 60 points, tests 3 and 6 out of 30.
This module converts existing rows to a 0-100 percentage (points * 100 / scale)
and surfaces every row that could not be converted or that converts to a value
outside 0-100 for manual review. It is called from both the Alembic migration
and the app-startup safety net, so it must be safe to run on data that is
already in the old shape.
"""

from __future__ import annotations

import sys

from sqlalchemy import text
from sqlalchemy.engine import Connection

# Divisor by test running_number (position within the course).
POINTS_SCALE: dict[int, int] = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(conn: Connection) -> None:
    """Convert test_results.points to test_results.percentage in place.

    Rows must already have a `percentage` column; it is left NULL for ungraded
    results and for rows whose test number has no known scale.
    """
    rows = conn.execute(
        text(
            """
            SELECT tr.id AS result_id,
                   tr.points AS points,
                   t.running_number AS running_number
            FROM test_results tr
            JOIN test_registrations reg ON reg.id = tr.test_registration_id
            LEFT JOIN tests t ON t.id = reg.test_id
            """
        )
    ).all()

    for row in rows:
        if row.points is None:
            continue  # ungraded results stay null

        divisor = POINTS_SCALE.get(row.running_number)
        if divisor is None:
            print(
                f"WARNING: test result {row.result_id} has test running_number "
                f"{row.running_number}, which has no known points scale; leaving "
                "it unconverted (percentage stays NULL) for manual review.",
                file=sys.stderr,
            )
            continue

        percentage = row.points * 100.0 / divisor
        if not (0.0 <= percentage <= 100.0):
            print(
                f"WARNING: test result {row.result_id} (test running_number "
                f"{row.running_number}, points={row.points}, scale={divisor}) "
                f"converts to {percentage}, which is outside 0-100. Storing the "
                "raw converted value without clamping so the data problem stays "
                "visible for manual review.",
                file=sys.stderr,
            )

        conn.execute(
            text("UPDATE test_results SET percentage = :pct WHERE id = :id"),
            {"pct": percentage, "id": row.result_id},
        )
