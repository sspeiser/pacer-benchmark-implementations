"""Migrate test-result points column to percentage score column

Revision ID: 002
Revises: 001
Create Date: 2026-01-02 00:00:00.000000
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()

    # ---- Idempotent guard ----
    existing_cols = {row[1].lower() for row in conn.execute(
        sa.text("PRAGMA table_info(test_results)")
    ).fetchall()}
    if "score" in existing_cols:
        return  # already migrated (score column exists)

    # If no 'points' column, there's nothing to migrate – just create score.
    if "points" not in existing_cols:
        op.add_column("test_results", sa.Column("score", sa.Float(), nullable=True))
        return

    # ---- Identify rows with unknown test scales (outside running_number 1-6) ----
    unknown_rows = conn.execute(sa.text(
        r"""SELECT tr.id, t.running_number AS test_number, CAST(tr.points AS TEXT) AS pts_str
            FROM test_results tr
            JOIN test_registrations reg ON reg.id = tr.test_registration_id
            JOIN tests t       ON t.id     = reg.test_id
            WHERE t.running_number NOT IN (1, 2, 3, 4, 5, 6)
                  AND tr.points IS NOT NULL
        """
    )).fetchall()

    for row_id, test_number, pts_str in unknown_rows:
        print(
            f"WARNING: test_result id={row_id} on test running_number={test_number} "
            f'(score="{pts_str}") has no known scale -- leaving unconverted.'
        )

    # ---- Add the score column (nullable FLOAT) ----
    op.add_column("test_results", sa.Column("score", sa.Float(), nullable=True))

    # ---- Convert existing rows: points / divisor * 100 → percentage ----
    #   Tests 1,2,4,5 are out of 60; tests 3,6 are out of 30.
    divisors = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

    convert_rows = conn.execute(sa.text(
        r"""SELECT tr.id, t.running_number AS test_number, CAST(tr.points AS REAL) AS pts_val
            FROM test_results tr
            JOIN test_registrations reg ON reg.id = tr.test_registration_id
            JOIN tests t       ON t.id     = reg.test_id
            WHERE tr.points IS NOT NULL
              AND t.running_number IN (1, 2, 3, 4, 5, 6)
        """
    )).fetchall()

    for row_id, test_number, pts_val in convert_rows:
        divisor = divisors.get(int(test_number))
        if divisor is not None:
            new_score = float(pts_val) / divisor * 100.0
            conn.execute(
                sa.text("UPDATE test_results SET score = :score WHERE id = :rid"),
                {"score": new_score, "rid": int(row_id)},
            )

    # ---- Drop the old points column ----
    op.drop_column("test_results", "points")


def downgrade() -> None:
    """Reverse migration – best effort."""
    divisors: dict[int, int] = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

    conn = op.get_bind()
    # Try to round-score back to integer points for known scales.
    for row_id, test_number, score_val in conn.execute(sa.text(
        r"""SELECT tr.id, t.running_number AS test_number, CAST(tr.score AS REAL) AS s
            FROM test_results tr
            JOIN test_registrations reg ON reg.id = tr.test_registration_id
            JOIN tests t       ON t.id     = reg.test_id
            WHERE tr.score IS NOT NULL
              AND t.running_number IN (1, 2, 3, 4, 5, 6)
        """
    )).fetchall():
        divisor = divisors.get(int(test_number))
        if divisor is not None:
            original_points = round(float(score_val) / 100.0 * divisor)
            conn.execute(
                sa.text("UPDATE test_results SET points = :p WHERE id = :rid"),
                {"p": int(original_points), "rid": int(row_id)},
            )

    op.add_column("test_results", sa.Column("points", sa.Integer(), nullable=True))
    op.drop_column("test_results", "score")
