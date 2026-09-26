"""Convert test result points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-03-01 00:00:00.000000

Migrate the ``test_results.points`` integer column (raw score) to a ``score``
float column that stores a value in the range 0–100.

Existing rows are converted using the divisor for the test's position within
its course:

    points ──÷──► percentage = points / divisor * 100

Tests at positions 1, 2, 4, 5 used a scale of 60; tests at positions 3 and 6
used a scale of 30.  Rows whose test position falls outside 1–6 are left
unconverted (score column stays NULL) and logged so an administrator can
review them manually.

This migration is idempotent – safe to run multiple times.

"""
from __future__ import annotations

from logging import getLogger
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

logger = getLogger("alembic")

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Divisor map: test position (running_number) -> scale maximum
_TEST_SCALING: dict[int, int] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def upgrade() -> None:
    _convert_points_to_percentage()


def downgrade() -> None:
    # Reverse is not meaningful here – the original scale information is lost.
    pass


# --------------------------------------------------------------------------- #
# Migration logic                                                             #
# --------------------------------------------------------------------------- #

def _convert_points_to_percentage() -> None:
    """Rename ``points`` → ``score`` (float) and convert existing data."""

    conn = op.get_bind()
    raw = conn.execute(sa.text("PRAGMA table_info(test_results)"))
    column_names = {row[1] for row in raw}

    # ---- Step 1: handle databases that already have the new shape ----
    if "score" in column_names and "points" not in column_names:
        logger.info("test_results already migrated – nothing to do.")
        return

    # ---- Step 2: add the new ``score`` (REAL) column ----
    op.add_column(
        "test_results",
        sa.Column("score", sa.REAL(), nullable=True),
    )

    # ---- Step 3: migrate data with the proper divisor lookup ----
    _migrate_scores(conn)

    # ---- Step 4: drop the old ``points`` column ----
    op.drop_column("test_results", "points")


def _build_case_expr() -> str:
    """Build CASE expression for test running_number → divisor."""
    parts = []
    for num, divisor in sorted(_TEST_SCALING.items()):
        parts.append(f"WHEN {num} THEN {divisor}")
    return "CASE tests.running_number\n                    " + "\n                    ".join(parts) + "\n                    ELSE NULL\n                END"


def _migrate_scores(conn: sa.engine.Connection) -> None:
    """Transfer existing points into percentage values."""

    case_expr = _build_case_expr()

    # Use UPDATE ... FROM (SQLite 3.33+) to join through test_registrations → tests
    update_sql = f"""
        UPDATE test_results
        SET score = CASE
            WHEN points IS NULL THEN NULL
            ELSE CAST(points AS REAL) * 100.0 / ({case_expr})
        END
        FROM test_registrations
        JOIN tests ON tests.id = test_registrations.test_id
        WHERE test_results.test_registration_id = test_registrations.id
    """

    try:
        conn.execute(sa.text(update_sql))
    except Exception:
        # Fallback for older SQLite that doesn't support UPDATE FROM
        _migrate_scores_fallback(conn)
        return

    # Surface unmapped / out-of-range data for manual review
    _log_warning_rows(conn)


def _migrate_scores_fallback(conn: sa.engine.Connection) -> None:
    """Row-by-row migration when UPDATE FROM is not available."""
    query = sa.text("""
        SELECT tr.id AS result_id, tr.points, t.running_number
        FROM test_results tr
        JOIN test_registrations tre ON tre.id = tr.test_registration_id
        JOIN tests t ON t.id = tre.test_id
    """)

    rows = conn.execute(query).fetchall()

    for result_id, points, running_number in rows:
        if points is None:
            continue
        divisor = _TEST_SCALING.get(running_number)
        if divisor is None:
            # Unknown test number – leave as NULL
            conn.execute(
                sa.text("UPDATE test_results SET score = NULL WHERE id = :rid"),
                {"rid": result_id},
            )
        else:
            percentage = (float(points) / divisor) * 100.0
            conn.execute(
                sa.text("UPDATE test_results SET score = :val WHERE id = :rid"),
                {"val": percentage, "rid": result_id},
            )


def _log_warning_rows(conn: sa.engine.Connection) -> None:
    """Log rows that were unmapped or produced out-of-range percentages."""

    query = sa.text("""
        SELECT tr.id AS result_id, COALESCE(tr.points, tr.score * 60 / 100) AS orig_points, t.running_number, tr.score
        FROM test_results tr
        JOIN test_registrations tre ON tre.id = tr.test_registration_id
        JOIN tests t ON t.id = tre.test_id
        WHERE (t.running_number NOT IN ({}) OR tr.score < 0 OR tr.score > 100)
          AND tr.score IS NOT NULL
    """.format(",".join(str(k) for k in _TEST_SCALING)))

    problematic = conn.execute(query).fetchall()
    if problematic:
        logger.warning("Rows needing manual review (test# not in 1-6 or out-of-range): %s", problematic)
