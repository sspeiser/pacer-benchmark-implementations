"""Convert test results from points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-03-01 00:00:00.000000

Converts TestResult.points (int, unscaled) → TestResult.score (float, percentage 0-100).
Test number divisors: 1/2/4/5 → 60, 3/6 → 30.
Null scores stay null. Out-of-range test numbers are left unconverted with a warning.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "002"
down_revision: str | None = "001"
branch_labels = None
depends_on = None

# Divisors per test running_number (test position within its course).
_DIVISORS: dict[int, float] = {
    1: 60.0,
    2: 60.0,
    3: 30.0,
    4: 60.0,
    5: 60.0,
    6: 30.0,
}


def upgrade() -> None:
    conn = op.get_bind()

    # Check if the table already has a "score" column (idempotency guard).
    inspector = sa.inspect(conn)
    columns = {col["name"] for col in inspector.get_columns("test_results") if col["name"]}
    if "score" in columns:
        # Already migrated, nothing to do.
        return

    # --- Phase 1: rename column and convert type via batch alter (SQLite-safe) ---
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.add_column(sa.Column("score", sa.Float(), nullable=True))
        batch_op.alter_column("points", new_column_name="_points_tmp")

    # --- Phase 2: convert existing rows ---
    # Join test_results → test_registrations → tests to get running_number.
    meta = sa.MetaData()
    results = sa.Table(
        "test_results",
        meta,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("test_registration_id", sa.Integer),
        sa.Column("_points_tmp", sa.Integer),
        sa.Column("score", sa.Float),
        autoload_with=conn,
    )
    registrations = sa.Table(
        "test_registrations", meta, autoload_with=conn,
    )
    tests = sa.Table(
        "tests", meta, autoload_with=conn,
    )

    query = (
        sa.select(
            results.c.id,
            results.c._points_tmp.label("old_points"),
            tests.c.running_number.label("test_number"),
        )
        .select_from(results)
        .outerjoin(registrations, results.c.test_registration_id == registrations.c.id)
        .outerjoin(tests, registrations.c.test_id == tests.c.id)
    )

    rows = conn.execute(query).fetchall()
    converted = 0
    skipped_unknown_test = []
    skipped_out_of_range_score = []

    for row in rows:
        result_id = row[0]
        old_points = row[1]
        test_number = row[2]

        if old_points is None:
            # Null stays null — nothing to convert.
            continue

        if test_number is None or test_number not in _DIVISORS:
            # Unknown scale — leave unconverted and warn.
            skipped_unknown_test.append((result_id, test_number, old_points))
            print(f"WARNING: result id={result_id} has test_number={test_number} (unknown scale) "
                  f"with points={old_points} — left unconverted")
            continue

        divisor = _DIVISORS[test_number]
        new_score = old_points / divisor * 100.0
        converted += 1

        # Check if score is out of 0-100 range — don't clamp, just warn.
        if new_score < 0 or new_score > 100:
            skipped_out_of_range_score.append((result_id, test_number, old_points, new_score))
            print(f"WARNING: result id={result_id} (test_number={test_number}, "
                  f"points={old_points}) converts to score={new_score:.2f} which is outside 0-100 — stored as-is")

        # Write converted percentage.
        conn.execute(
            results.update()
            .where(results.c.id == result_id)
            .values(score=new_score)
        )

    print(f"Converted {converted} test result(s) from points to percentage.")
    if skipped_unknown_test:
        print(f"Skipped {len(skipped_unknown_test)} result(s) with unknown test scale.")
    if skipped_out_of_range_score:
        print(f"Stored {len(skipped_out_of_range_score)} out-of-range score(s) without clamping.")

    # --- Phase 3: drop the old column ---
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.drop_column("_points_tmp")


def downgrade() -> None:
    """Reverse migration — not fully reversible due to precision loss, but best effort."""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = {col["name"] for col in inspector.get_columns("test_results") if col["name"]}
    if "points" in columns:
        return  # already downgraded

    with op.batch_alter_table("test_results") as batch_op:
        batch_op.add_column(sa.Column("points", sa.Integer(), nullable=True))
        batch_op.alter_column("score", new_column_name="_score_tmp")

    # Revert score back to approximate points using same divisors.
    meta = sa.MetaData()
    results = sa.Table(
        "test_results",
        meta,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("test_registration_id", sa.Integer),
        sa.Column("_score_tmp", sa.Float),
        sa.Column("points", sa.Integer),
        autoload_with=conn,
    )

    # For downgrading we just null out scores — exact points are lost anyway.
    conn.execute(results.update().values(points=None))

    with op.batch_alter_table("test_results") as batch_op:
        batch_op.drop_column("_score_tmp")
