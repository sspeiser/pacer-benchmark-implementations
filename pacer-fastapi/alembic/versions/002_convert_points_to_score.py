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
    # --- Step 1: Add new score column (skip if already exists) ---
    try:
        with op.batch_alter_table("test_results") as batch:
            batch.add_column(sa.Column("score", sa.Float(), nullable=True))
    except Exception:
        pass  # Column may already exist from a previous partial run

    # --- Step 2: Convert existing points to percentage scores ---
    conn = op.get_bind()

    # Check if points column still exists
    inspector = sa.inspect(conn)
    columns = {col["name"] for col in inspector.get_columns("test_results")}

    if "points" in columns:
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

        if unconverted:
            print(
                f"WARNING: {len(unconverted)} result(s) have unknown test number; "
                f"left unconverted: {unconverted}"
            )

        if out_of_range:
            for rid, val in out_of_range:
                print(f"WARNING: result id={rid} converted to score={val}, outside 0-100")

        # --- Step 3: Drop old points column ---
        try:
            with op.batch_alter_table("test_results") as batch:
                batch.drop_column("points")
        except Exception:
            pass  # Column may already be dropped


def downgrade() -> None:
    # Restore the points column (we cannot reverse the conversion losslessly)
    with op.batch_alter_table("test_results") as batch:
        batch.add_column("points", sa.Column(sa.Integer(), nullable=True))
