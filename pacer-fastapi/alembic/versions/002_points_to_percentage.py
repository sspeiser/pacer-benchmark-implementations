"""Convert test-result points to percentage score

Revision ID: 002_points_to_percentage
Revises: 001
Create Date: 2026-08-01 00:00:00.000000

One-time migration: every existing test result's points value is converted
by dividing by the scale for its test's sequence number, then multiplying
by 100. Tests 1,2,4,5 use divisor 60; tests 3,6 use divisor 30.

Null scores stay null. Test numbers outside 1-6 are left unconverted with
a printed warning. Values that convert outside 0-100 are stored as-is and
surfaced in a warning (no clamping).
"""
from __future__ import annotations

import logging
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

logger = logging.getLogger(__name__)

# revision identifiers, used by Alembic.
revision: str = "002_points_to_percentage"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Divisor mapping: test running_number -> max points
POINT_SCALE: dict[int, int] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def upgrade() -> None:
    conn = op.get_bind()

    # Check if 'points' column still exists (idempotency guard)
    has_points = False
    try:
        result = conn.execute(
            sa.text("SELECT points FROM test_results LIMIT 0")
        )
        has_points = True
    except (sa.exc.OperationalError, sa.exc.ProgrammingError):
        pass

    # Check if 'score' column already exists (idempotency guard)
    has_score = False
    try:
        result = conn.execute(
            sa.text("SELECT score FROM test_results LIMIT 0")
        )
        has_score = True
    except (sa.exc.OperationalError, sa.exc.ProgrammingError):
        pass

    if not has_points and has_score:
        logger.info("Migration already applied — 'score' column exists, skipping.")
        return

    if not has_points and not has_score:
        logger.warning("Neither 'points' nor 'score' column found. Nothing to migrate.")
        return

    # --- Step 2: Add 'score' Float column if it doesn't exist ---
    if not has_score:
        op.add_column("test_results", sa.Column("score", sa.Float(), nullable=True))

    # --- Step 3: Convert existing points to percentage ---
    # We join test_results -> test_registrations -> tests to get running_number
    results = conn.execute(
        sa.text("""
            SELECT tr.id AS result_id, tr.points, t.running_number
            FROM test_results tr
            JOIN test_registrations tre ON tre.id = tr.test_registration_id
            JOIN tests t ON t.id = tre.test_id
            WHERE tr.points IS NOT NULL
        """)
    ).fetchall()

    converted = 0
    skipped_unknown = []
    out_of_range = []

    for result_id, points, running_number in results:
        if running_number not in POINT_SCALE:
            skipped_unknown.append((result_id, points, running_number))
            continue

        divisor = POINT_SCALE[running_number]
        percentage = (points / divisor) * 100.0

        conn.execute(
            sa.text("UPDATE test_results SET score = :score WHERE id = :id"),
            {"score": percentage, "id": result_id},
        )
        converted += 1

        if percentage < 0 or percentage > 100:
            out_of_range.append((result_id, points, running_number, percentage))

    # Rows with null points stay null in score — nothing to do.

    if skipped_unknown:
        for rid, pts, rn in skipped_unknown:
            logger.warning(
                f"Unconverted result id={rid}: points={pts}, "
                f"test running_number={rn} (no known scale)"
            )

    if out_of_range:
        for rid, pts, rn, pct in out_of_range:
            logger.warning(
                f"Out-of-range conversion result id={rid}: "
                f"points={pts}, test #{rn} -> {pct}% (not clamped)"
            )

    logger.info(f"Converted {converted} row(s).")

    # --- Step 4: Drop old 'points' column ---
    op.drop_column("test_results", "points")


def downgrade() -> None:
    # Reverse: rename score back to points, truncate floats to ints
    conn = op.get_bind()

    has_score = False
    try:
        conn.execute(sa.text("SELECT score FROM test_results LIMIT 0"))
        has_score = True
    except (sa.exc.OperationalError, sa.exc.ProgrammingError):
        pass

    if not has_score:
        return

    # Add points column back
    op.add_column(
        "test_results",
        sa.Column("points", sa.Integer(), nullable=True),
    )

    # Copy score values as integers (reverse is lossy — that's expected)
    conn.execute(
        sa.text("""
            UPDATE test_results
            SET points = CAST(score AS INTEGER)
            WHERE score IS NOT NULL
        """)
    )

    op.drop_column("test_results", "score")
