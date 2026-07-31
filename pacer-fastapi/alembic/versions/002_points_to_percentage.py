"""Convert test result points to percentage scores

Revision ID: 002
Revises: 001
Create Date: 2026-07-31 00:00:00.000000

One-time historical migration: every existing test result's points value is
converted by dividing by the scale for its test's running_number, then
multiplying by 100 to produce a percentage (0–100).

Test number → divisor mapping:
    1, 2, 4, 5 → 60
    3, 6        → 30

Results whose test number falls outside 1–6 are left unconverted and warned.
Results that convert to a value outside 0–100 are stored as-is (not clamped)
and warned so the data-quality problem is visible.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Divisor map: test running_number → max points for that test scale
_DIVISORS: dict[int, int] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def upgrade() -> None:
    conn = op.get_bind()

    # Check if points column exists (idempotent guard)
    inspector = sa.inspect(conn)
    columns = {col["name"] for col in inspector.get_columns("test_results")}

    # If we already have 'score' and no 'points', migration already ran
    if "score" in columns and "points" not in columns:
        return

    # Step 1: Add new score column (Float, nullable)
    if "score" not in columns:
        op.add_column("test_results", sa.Column("score", sa.Float(), nullable=True))

    # Step 2: Convert existing points → score using test running_number divisors
    rows = conn.execute(
        sa.text("""
            SELECT tr.id, tr.points, t.running_number
            FROM test_results tr
            JOIN test_registrations trg ON trg.id = tr.test_registration_id
            JOIN tests t ON t.id = trg.test_id
        """)
    ).fetchall()

    for row in rows:
        result_id = row[0]
        points = row[1]
        running_number = row[2]

        # Null scores stay null — nothing to convert
        if points is None:
            continue

        divisor = _DIVISORS.get(running_number)
        if divisor is None:
            # Test number outside 1-6: no known scale, leave unconverted
            print(
                f"WARNING: TestResult id={result_id} references test "
                f"running_number={running_number} — no known scale. "
                f"Points value {points} left unconverted for manual review."
            )
            continue

        # Apply formula: percentage = points / divisor * 100
        percentage = points / divisor * 100

        if not (0 <= percentage <= 100):
            print(
                f"WARNING: TestResult id={result_id} converts to {percentage}% "
                f"(points={points}, test #{running_number}, divisor={divisor}) — "
                f"value outside 0-100 range, stored as-is for review."
            )

        # Update the score column
        conn.execute(
            sa.text(
                "UPDATE test_results SET score = :score WHERE id = :id"
            ).bindparams(score=percentage, id=result_id)
        )

    conn.commit()

    # Step 3: Drop old points column
    if "points" in columns:
        op.drop_column("test_results", "points")


def downgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = {col["name"] for col in inspector.get_columns("test_results")}

    # Restore points column from score if needed
    if "score" in columns and "points" not in columns:
        op.add_column("test_results", sa.Column("points", sa.Integer(), nullable=True))

        # Reverse conversion is lossy (float → int), but best effort
        rows = conn.execute(
            sa.text("SELECT id, score FROM test_results WHERE score IS NOT NULL")
        ).fetchall()
        for row in rows:
            result_id = row[0]
            score_val = row[1]
            conn.execute(
                sa.text(
                    "UPDATE test_results SET points = :points WHERE id = :id"
                ).bindparams(points=int(score_val), id=result_id)
            )
        conn.commit()

        op.drop_column("test_results", "score")
