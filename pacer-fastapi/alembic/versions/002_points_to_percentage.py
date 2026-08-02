"""Convert test result points to percentage scores

Revision ID: 002
Revises: 001
Create Date: 2026-08-02 00:00:00.000000

One-time migration: every existing test_result's integer `points` value is
converted to a floating-point percentage (0–100) by dividing by the scale
for its test's running_number, then multiplying by 100.

  Tests 1, 2, 4, 5 -> divisor 60
  Tests 3, 6       -> divisor 30

Null scores stay null.  Scores on tests whose running_number falls outside
1-6 are left unconverted and surfaced with a warning.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Divisor lookup: test running_number -> max points on that scale
_SCALE_DIVISORS: dict[int, float] = {
    1: 60.0,
    2: 60.0,
    3: 30.0,
    4: 60.0,
    5: 60.0,
    6: 30.0,
}


def upgrade() -> None:
    conn = op.get_bind()

    # Step 1 — Convert existing point values to percentages per-test scale
    query = sa.text("""
        SELECT tr.id AS result_id,
               tr.points,
               t.running_number
        FROM test_results tr
        JOIN test_registrations tre ON tre.id = tr.test_registration_id
        JOIN tests t ON t.id = tre.test_id
    """)
    rows = conn.execute(query).fetchall()

    converted = 0
    warnings: list[str] = []
    for result_id, points, running_number in rows:
        if points is None:
            continue  # null stays null

        divisor = _SCALE_DIVISORS.get(running_number)
        if divisor is None:
            warnings.append(
                f"test_results.id={result_id}: test running_number "
                f"{running_number} has no known scale — left unconverted "
                f"(points={points})"
            )
            continue

        percentage = (points / divisor) * 100.0
        conn.execute(
            sa.text("UPDATE test_results SET points = :val WHERE id = :id"),
            {"val": percentage, "id": result_id},
        )
        converted += 1

    if warnings:
        for w in warnings:
            print(f"WARNING: {w}")

    # Step 2 — Recreate table with 'score' as REAL (Float)
    conn.execute(sa.text("""
        CREATE TABLE test_results_new (
            id INTEGER PRIMARY KEY,
            test_registration_id INTEGER NOT NULL UNIQUE,
            attended BOOLEAN NOT NULL DEFAULT 0,
            score REAL,
            passed BOOLEAN,
            notes TEXT NOT NULL DEFAULT '',
            recorded_at DATETIME NOT NULL,
            recorded_by_id INTEGER NOT NULL,
            FOREIGN KEY (recorded_by_id) REFERENCES users(id),
            FOREIGN KEY (test_registration_id) REFERENCES test_registrations(id)
        )
    """))

    conn.execute(sa.text("""
        INSERT INTO test_results_new
                (id, test_registration_id, attended, score, passed, notes,
                 recorded_at, recorded_by_id)
        SELECT id, test_registration_id, attended, points, passed, notes,
               recorded_at, recorded_by_id
        FROM test_results
    """))

    conn.execute(sa.text("DROP TABLE test_results"))
    conn.execute(sa.text("ALTER TABLE test_results_new RENAME TO test_results"))

    print(f"Migration complete. ({converted} scores converted).")


def downgrade() -> None:
    conn = op.get_bind()

    conn.execute(sa.text("""
        CREATE TABLE test_results_new (
            id INTEGER PRIMARY KEY,
            test_registration_id INTEGER NOT NULL UNIQUE,
            attended BOOLEAN NOT NULL DEFAULT 0,
            points INTEGER,
            passed BOOLEAN,
            notes TEXT NOT NULL DEFAULT '',
            recorded_at DATETIME NOT NULL,
            recorded_by_id INTEGER NOT NULL,
            FOREIGN KEY (recorded_by_id) REFERENCES users(id),
            FOREIGN KEY (test_registration_id) REFERENCES test_registrations(id)
        )
    """))

    conn.execute(sa.text("""
        INSERT INTO test_results_new
                (id, test_registration_id, attended, points, passed, notes,
                 recorded_at, recorded_by_id)
        SELECT id, test_registration_id, attended, CAST(score AS INTEGER), passed, notes,
               recorded_at, recorded_by_id
        FROM test_results
    """))

    conn.execute(sa.text("DROP TABLE test_results"))
    conn.execute(sa.text("ALTER TABLE test_results_new RENAME TO test_results"))
