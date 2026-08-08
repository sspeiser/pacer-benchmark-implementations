"""One-time data migration: test_results points -> percentage.

The old schema stored test scores as a bare integer of "points" whose scale
depended on the test's position within its course (tests 1, 2, 4 and 5 were
graded out of 60; tests 3 and 6 out of 30). The new schema stores the score
directly as a percentage (0-100), independent of the test.

This module is shared by the Alembic migration
(``alembic/versions/002_points_to_percentage.py``) and the application-startup
hook (``app/main.py``) so both entry points behave identically. Every function
here is idempotent: running it against a database that already has the new
schema is a no-op.
"""
from __future__ import annotations

import sys
from typing import Any

import sqlalchemy as sa

# Historical scale, keyed by the test's running number within its course.
# Tests 1, 2, 4 and 5 were out of 60; tests 3 and 6 out of 30.
TEST_SCALES: dict[int, int] = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def get_test_results_columns(bind: Any) -> set[str] | None:
    """Return the column names of ``test_results``, or None if the table is absent."""
    inspector = sa.inspect(bind)
    if "test_results" not in inspector.get_table_names():
        return None
    return {col["name"] for col in inspector.get_columns("test_results")}


def convert_points_to_percentage(conn: Any) -> None:
    """Convert legacy points values in place (the column keeps its name for now).

    Rules:
    - A result with no recorded score stays null.
    - A result on a test number without a known scale (not 1-6) is left
      unconverted and reported for manual review.
    - A result that converts to a value outside 0-100 is stored as computed
      (never clamped) and reported for manual review.
    """
    rows = conn.execute(
        sa.text(
            """
            SELECT tr.id, tr.points, t.running_number
            FROM test_results AS tr
            JOIN test_registrations AS reg ON reg.id = tr.test_registration_id
            JOIN tests AS t ON t.id = reg.test_id
            """
        )
    ).fetchall()

    for result_id, points, running_number in rows:
        if points is None:
            continue  # not yet graded — stays null

        divisor = TEST_SCALES.get(running_number)
        if divisor is None:
            print(
                f"WARNING: test result #{result_id} belongs to test number "
                f"{running_number}, which has no known points scale; its value "
                f"({points}) was left unconverted for manual review.",
                file=sys.stderr,
            )
            continue

        percentage = points / divisor * 100
        if not 0 <= percentage <= 100:
            print(
                f"WARNING: test result #{result_id} on test number {running_number} "
                f"with {points} points converts to {percentage}%, which is outside "
                f"0-100; stored as computed (not clamped) for manual review.",
                file=sys.stderr,
            )

        conn.execute(
            sa.text("UPDATE test_results SET points = :percentage WHERE id = :id"),
            {"percentage": percentage, "id": result_id},
        )


def migrate_test_results_to_percentage(engine: Any) -> None:
    """Application-startup entry point; idempotent.

    If the database still has the legacy ``points`` column, run the Alembic
    migration head so the schema/data change is applied by exactly the same
    code path as the deployment-time ``alembic upgrade head`` command.
    """
    columns = get_test_results_columns(engine)
    if columns is None or "points" not in columns:
        return  # already migrated (or table absent)

    from pathlib import Path

    from alembic.config import Config

    from alembic import command

    project_root = Path(__file__).resolve().parents[2]
    cfg = Config(str(project_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(project_root / "alembic"))
    command.upgrade(cfg, "head")
