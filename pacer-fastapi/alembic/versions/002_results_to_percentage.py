"""Convert test result points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-01-02 00:00:00.000000

Migration overview:
- Renames the `points` column (INTEGER) to `percentage` (FLOAT) on test_results.
- Converts existing integer points values to percentages by dividing by the divisor for that
  test's running_number and multiplying by 100.

  | Test running_number | Divisor |
  |---------------------|---------|
  |               1, 2, 4, 5 |      60 |
  |               3,        6 |      30 |

- Results with NULL points stay NULL.
- Results whose test running_number is outside 1-6 are left unconverted and surfaced via a
  warning message.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def upgrade() -> None:
    conn = op.get_bind()

    # ---- Step 1: Read all results with their test's running_number ----
    rows = conn.execute(
        sa.text(
            "SELECT tr.id AS result_id, t.running_number, tr.points "
            "FROM test_results tr "
            "JOIN test_registrations reg ON tr.test_registration_id = reg.id "
            "JOIN tests t ON reg.test_id = t.id "
            "ORDER BY tr.id"
        )
    ).fetchall()

    warnings: list[str] = []
    to_convert_ids: list[int] = []  # ids whose scale we know and can convert
    known_scale_vals: list[tuple[float, int]] = []  # (new_percentage, result_id)

    for result_id, running_number, points_val in rows:
        if points_val is None:
            continue
        divisor = DIVISORS.get(running_number)
        if divisor is None:
            warnings.append(
                f"test_results id={result_id} (test running_number={running_number}) has no "
                f"known scale; left unconverted."
            )
            continue
        pct = float(points_val) / divisor * 100.0
        if pct < 0 or pct > 100:
            warnings.append(
                f"test_results id={result_id} (test #{running_number}) converted to "
                f"{pct:.4g}% which is outside 0-100 — stored as-is for review."
            )
        to_convert_ids.append(result_id)
        known_scale_vals.append((pct, result_id))

    if warnings:
        print("--- Migration warnings ---")
        for w in warnings:
            print(f"  * {w}")

    # ---- Step 2: Apply percentage updates while column still named 'points' ----
    for pct, rid in known_scale_vals:
        conn.execute(
            sa.text("UPDATE test_results SET points = CAST(:pct AS REAL) WHERE id = :rid"),
            {"pct": pct, "rid": rid},
        )

    # ---- Step 3: Rebuild table with 'percentage' column ----
    op.execute("""
        CREATE TABLE test_results_new (
            id INTEGER PRIMARY KEY NOT NULL,
            test_registration_id INTEGER NOT NULL,
            attended BOOLEAN NOT NULL DEFAULT 0,
            percentage REAL,
            passed BOOLEAN,
            notes TEXT NOT NULL DEFAULT '',
            recorded_at DATETIME NOT NULL,
            recorded_by_id INTEGER NOT NULL,
            FOREIGN KEY(recorded_by_id) REFERENCES users(id),
            FOREIGN KEY(test_registration_id) REFERENCES test_registrations(id),
            UNIQUE(test_registration_id)
        )
    """)

    op.execute("""
        INSERT INTO test_results_new (id, test_registration_id, attended, percentage, passed, notes, recorded_at, recorded_by_id)
        SELECT id, test_registration_id, attended, CAST(points AS REAL), passed, notes, recorded_at, recorded_by_id
        FROM test_results
    """)

    op.execute("DROP TABLE test_results")
    op.execute("ALTER TABLE test_results_new RENAME TO test_results")


def downgrade() -> None:
    # Rebuild table with 'points' INTEGER column again.
    op.execute("""
        CREATE TABLE test_results_new (
            id INTEGER PRIMARY KEY NOT NULL,
            test_registration_id INTEGER NOT NULL,
            attended BOOLEAN NOT NULL DEFAULT 0,
            points INTEGER,
            passed BOOLEAN,
            notes TEXT NOT NULL DEFAULT '',
            recorded_at DATETIME NOT NULL,
            recorded_by_id INTEGER NOT NULL,
            FOREIGN KEY(recorded_by_id) REFERENCES users(id),
            FOREIGN KEY(test_registration_id) REFERENCES test_registrations(id),
            UNIQUE(test_registration_id)
        )
    """)

    op.execute("""
        INSERT INTO test_results_new (id, test_registration_id, attended, points, passed, notes, recorded_at, recorded_by_id)
        SELECT id, test_registration_id, attended, CAST(percentage AS INTEGER), passed, notes, recorded_at, recorded_by_id
        FROM test_results
    """)

    op.execute("DROP TABLE test_results")
    op.execute("ALTER TABLE test_results_new RENAME TO test_results")
