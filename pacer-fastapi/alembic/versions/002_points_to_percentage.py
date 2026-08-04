"""Convert test results from points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-03-01 00:00:00.000000

One-time migration: converts the `points` column in `test_results` to a
`score` column (percentage, 0–100). Existing rows are converted using the
scale appropriate for the test they belong to:

    Tests 1, 2, 4, 5  →  divisor = 60
    Tests 3, 6        →  divisor = 30

Rows whose `points` is NULL stay NULL. Rows that refer to a test number
outside 1–6 are left unconverted (original integer value stored as float)
and a warning is printed so an operator can review them by hand.
"""
from __future__ import annotations

import logging
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

log = logging.getLogger("alembic")

# Divisor per test sequence number (running_number in the `tests` table).
_DIVER_MAP: dict[int, int] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def _get_table_columns(conn: sa.Connection) -> set[str]:
    """Return a set of column names on the test_results table."""
    inspector = sa.inspect(conn)
    return {col["name"] for col in inspector.get_columns("test_results")}


def upgrade() -> None:
    conn = op.get_bind()

    # ------------------------------------------------------------------
    # Step 1  –  Add the new `score` column (Float, nullable).
    #          Idempotent: if the column already exists we skip.
    # ------------------------------------------------------------------
    existing_columns = _get_table_columns(conn)

    if "score" not in existing_columns:
        op.add_column(
            "test_results",
            sa.Column("score", sa.Float(), nullable=True),
        )
        # Re-read columns after potential addition on SQLite
        existing_columns = _get_table_columns(conn)

    # ------------------------------------------------------------------
    # Step 2  –  Copy & convert data from `points` → `score`.
    # ------------------------------------------------------------------
    if "points" in existing_columns:
        query = sa.text("""
            SELECT tr.id, tr.points, t.running_number
            FROM test_results tr
            JOIN test_registrations trg ON trg.id = tr.test_registration_id
            LEFT OUTER JOIN tests t ON t.id = trg.test_id
        """)

        result_proxy = conn.execute(query)
        rows_to_update = result_proxy.fetchall()

        converted_count = 0
        skipped_null_count = 0
        warned_unknown_test_count = 0
        warned_out_of_bounds_count = 0
        warned_orphan_count = 0

        for row in rows_to_update:
            row_id = row[0]
            points_val = row[1]
            running_number = row[2]

            if points_val is None:
                # Null stays null — nothing to convert.
                conn.execute(
                    sa.text("UPDATE test_results SET score = NULL WHERE id = :id"),
                    {"id": row_id},
                )
                skipped_null_count += 1
                continue

            # Handle orphaned registrations (no matching test row).
            if running_number is None:
                conn.execute(
                    sa.text("UPDATE test_results SET score = :score WHERE id = :id"),
                    {"score": float(points_val), "id": row_id},
                )
                log.warning(
                    "test_results id=%d: no matching test found (orphaned registration) – value stored as-is (%.2f)",
                    row_id,
                    float(points_val),
                )
                warned_orphan_count += 1
                continue

            if running_number not in _DIVER_MAP:
                # Unknown test number — leave as-is (original integer → float).
                conn.execute(
                    sa.text("UPDATE test_results SET score = :score WHERE id = :id"),
                    {"score": float(points_val), "id": row_id},
                )
                log.warning(
                    "test_results id=%d: test running_number=%d has no known divisor – value stored as-is (%.2f)",
                    row_id,
                    running_number,
                    float(points_val),
                )
                warned_unknown_test_count += 1
                continue

            divisor = _DIVER_MAP[running_number]
            percentage = (points_val / divisor) * 100.0

            # Store even if out of bounds – spec says don't clamp, warn instead.
            conn.execute(
                sa.text("UPDATE test_results SET score = :score WHERE id = :id"),
                {"score": percentage, "id": row_id},
            )
            converted_count += 1

            if percentage < 0 or percentage > 100:
                log.warning(
                    "test_results id=%d: converted score %.2f%% is outside 0-100 (points=%d, divisor=%d) – stored as-is",
                    row_id,
                    percentage,
                    points_val,
                    divisor,
                )
                warned_out_of_bounds_count += 1

        log.info(
            "Migration complete: %d converted, %d null skipped, %d unknown test warned, %d out-of-bounds warned, %d orphaned warned",
            converted_count,
            skipped_null_count,
            warned_unknown_test_count,
            warned_out_of_bounds_count,
            warned_orphan_count,
        )

    # ------------------------------------------------------------------
    # Step 3  –  Drop the old `points` column (if it still exists).
    # ------------------------------------------------------------------
    if "points" in existing_columns:
        op.drop_column("test_results", "points")


def downgrade() -> None:
    conn = op.get_bind()
    existing_columns = _get_table_columns(conn)

    # Re-add the old column if it doesn't exist
    if "points" not in existing_columns:
        op.add_column(
            "test_results",
            sa.Column("points", sa.Integer(), nullable=True),
        )

    # Try to restore points from score (lossy conversion back).
    query = sa.text("""
        SELECT id, score FROM test_results
    """)

    result_proxy = conn.execute(query)
    for row_id, score_val in result_proxy.fetchall():
        if score_val is not None:
            try:
                # Heuristic: assume divisor 60 (majority), round to int.
                points_val = int(round(score_val / 100.0 * 60))
            except (TypeError, ValueError):
                points_val = None
        else:
            points_val = None

        conn.execute(
            sa.text("UPDATE test_results SET points = :points WHERE id = :id"),
            {"points": points_val, "id": row_id},
        )

    # Drop score column
    if "score" in existing_columns:
        op.drop_column("test_results", "score")
