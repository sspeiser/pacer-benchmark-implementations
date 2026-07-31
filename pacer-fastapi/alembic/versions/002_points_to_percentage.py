"""convert test points to percentage score

Revision ID: 002_points_to_percentage
Revises: 001
Create Date: 2026-07-31

One-time migration: converts the raw "points" integer on TestResult rows
into a percentage (0–100) stored as Float in a new column called "score".

Divisors are looked up by the test's running_number (position within its
course): tests 1, 2, 4, 5 → divisor 60; tests 3, 6 → divisor 30.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002_points_to_percentage"
down_revision: str | None = "001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

logger = logging.getLogger(__name__)

# ── Divisor lookup: test running_number → maximum points ──────────────
SCORE_DIVISORS: dict[int, float] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}

meta = sa.MetaData()


def upgrade() -> None:
    conn = op.get_bind()

    # ── Step 1: Discover the table shape ───────────────────────────────
    insp = sa.inspect(conn)
    if "test_results" not in insp.get_table_names():
        return  # nothing to do

    columns = {col["name"] for col in insp.get_columns("test_results")}

    # If the migration has already been applied, the column will be called
    # "score" and "points" won't exist.  Idempotent exit.
    if "score" in columns and "points" not in columns:
        return

    # ── Step 2: Build reflection so we can read existing rows ──────────
    test_results = sa.Table(
        "test_results", meta,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("test_registration_id", sa.Integer),
        sa.Column("points", sa.Integer),       # old column (may disappear)
        sa.Column("score", sa.Float),           # new column (may not exist yet)
    )

    test_registrations = sa.Table(
        "test_registrations", meta,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("test_id", sa.Integer),
    )

    tests = sa.Table(
        "tests", meta,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("running_number", sa.Integer),
    )

    # ── Step 3: Build a running_number map for every test_id ───────────
    test_map = {row["id"]: row["running_number"] for row in conn.execute(
        sa.select(tests.c.id, tests.c.running_number)
    ).mappings()}

    # ── Step 4: Add the "score" column (if it doesn't already exist) ───
    if "score" not in columns:
        op.add_column("test_results", sa.Column("score", sa.Float(), nullable=True))

    # ── Step 5: Migrate data from points → score ───────────────────────
    if "points" in columns:
        results = conn.execute(
            sa.select(test_results.c.id, test_results.c.test_registration_id,
                      test_results.c.points)
        ).mappings()

        registration_map = {row["id"]: row["test_id"]
                           for row in conn.execute(
                               sa.select(test_registrations.c.id,
                                         test_registrations.c.test_id)
                           ).mappings()}

        warnings: list[str] = []

        for row in results:
            result_id = row["id"]
            reg_id = row["test_registration_id"]
            points = row["points"]

            if points is None:
                # Null stays null — don't invent a value.
                continue

            test_id = registration_map.get(reg_id)
            if test_id is None:
                warnings.append(
                    f"TestResult {result_id} → registration {reg_id}: "
                    f"registration not found; leaving unconverted (points={points})"
                )
                continue

            running_number = test_map.get(test_id)
            if running_number is None:
                warnings.append(
                    f"TestResult {result_id} → test {test_id}: "
                    f"test not found; leaving unconverted (points={points})"
                )
                continue

            divisor = SCORE_DIVISORS.get(running_number)
            if divisor is None:
                warnings.append(
                    f"TestResult {result_id} → test #{running_number}: "
                    f"no known divisor; leaving unconverted (points={points})"
                )
                continue

            percentage = points / divisor * 100.0

            # Update the score column for this row.
            op.execute(
                sa.update(test_results)
                .where(test_results.c.id == result_id)
                .values(score=percentage)
            )

            # Surface out-of-range results so an operator can investigate.
            if percentage < 0 or percentage > 100:
                warnings.append(
                    f"TestResult {result_id} → test #{running_number}: "
                    f"converted to {percentage}% (points={points}, divisor={divisor}) — "
                    f"value outside 0-100%"
                )

        for w in warnings:
            logger.warning(w)
            print(f"[MIGRATION WARNING] {w}")

        # ── Step 6: Drop the old "points" column ───────────────────────
        op.drop_column("test_results", "points")


def downgrade() -> None:
    """Reverse the migration (for completeness; rarely used in practice)."""
    conn = op.get_bind()

    insp = sa.inspect(conn)
    columns = {col["name"] for col in insp.get_columns("test_results")}

    if "score" not in columns:
        return  # already in original state

    # Add back a points column; we can't reverse-engineer the exact original
    # integers, so we round-trip by rounding.
    op.add_column(
        "test_results",
        sa.Column("points", sa.Integer(), nullable=True),
    )

    test_results = sa.Table(
        "test_results", meta,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("score", sa.Float),
        sa.Column("points", sa.Integer),
    )

    # Copy score → points (rounded). This loses fractional precision but is
    # the best we can do for a downgrade.
    op.execute(
        sa.update(test_results)
        .where(test_results.c.score != None)  # noqa: E711
        .values(points=sa.cast(sa.func.round(test_results.c.score), sa.Integer))
    )

    op.drop_column("test_results", "score")
