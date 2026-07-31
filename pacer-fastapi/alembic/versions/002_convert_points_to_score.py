"""convert test points to percentage scores

Revision ID: 002
Revises: 001
Create Date: 2026-07-31 00:00:00.000000

"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: str | None = "001"
branch_labels: str | list[str] | None = None
depends_on: str | list[str] | None = None


def _column_exists(table_name: str, column_name: str) -> bool:
    """Check if a column exists in a table (SQLite)."""
    conn = op.get_bind()
    rows = conn.execute(sa.text(f"PRAGMA table_info({table_name})")).fetchall()
    return any(row[1] == column_name for row in rows)


# Divisors: test running_number -> max points scale
_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def upgrade() -> None:
    # Skip if score column already exists (idempotent)
    if _column_exists("test_results", "score"):
        return

    # --- Step 1: Add new score column ---
    with op.batch_alter_table("test_results") as batch:
        batch.add_column(sa.Column("score", sa.Float(), nullable=True))

    # --- Step 2: Convert existing points to percentage scores ---
    conn = op.get_bind()
    results = conn.execute(
        sa.text(
            "SELECT tr.id, t.running_number, tr.points "
            "FROM test_results tr "
            "JOIN test_registrations reg ON reg.id = tr.test_registration_id "
            "JOIN tests t ON t.id = reg.test_id "
            "WHERE tr.points IS NOT NULL"
        )
    ).fetchall()

    unconverted: list[int] = []
    out_of_range: list[tuple[int, float]] = []

    for row in results:
        result_id = row[0]
        running_number = row[1]
        points = row[2]

        divisor = _DIVISORS.get(running_number)
        if divisor is None:
            unconverted.append(result_id)
            continue

        score = (points / divisor) * 100.0

        if not (0 <= score <= 100):
            out_of_range.append((result_id, score))

        conn.execute(
            sa.text("UPDATE test_results SET score = :score WHERE id = :id"),
            {"score": score, "id": result_id},
        )

    conn.commit()

    if unconverted:
        print(
            f"WARNING: {len(unconverted)} result(s) have unknown test number; "
            f"left unconverted: {unconverted}"
        )

    if out_of_range:
        for rid, val in out_of_range:
            print(f"WARNING: result id={rid} converted to score={val}, outside 0-100")

    # --- Step 3: Drop old points column (if exists) ---
    if _column_exists("test_results", "points"):
        with op.batch_alter_table("test_results") as batch:
            batch.drop_column("points")


def downgrade() -> None:
    # Restore the points column (we cannot reverse the conversion losslessly)
    if not _column_exists("test_results", "points"):
        with op.batch_alter_table("test_results") as batch:
            batch.add_column("points", sa.Column(sa.Integer(), nullable=True))
