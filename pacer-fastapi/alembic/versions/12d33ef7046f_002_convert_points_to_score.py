"""002_convert_points_to_score

Revision ID: 12d33ef7046f
Revises: 001
Create Date: 2026-08-06 08:06:15.377115

Migrate test_results.points (integer, out-of-scale) to score (float, percentage).

Divisors by Test running_number:
    tests 1, 2, 4, 5 → /60
    tests 3, 6         → /30

Results with unknown scale (running_number outside 1-6 or no associated test)
are left unchanged with a warning.  Null scores stay null.  The migration is
idempotent.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import text

# revision identifiers
revision: str = "12d33ef7046f"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def _already_migrated(sa_conn) -> bool:
    """Check whether the 'score' column already exists as float-like."""
    cols = sa.inspect(sa_conn).get_columns("test_results")
    col_names = {c["name"] for c in cols}
    if "score" not in col_names:
        return False
    for c in cols:
        if c["name"] == "score":
            t = str(c["type"]).upper()
            if any(k in t for k in ("REAL", "FLOAT", "NUMERIC")):
                return True
    return False


def upgrade() -> None:
    bind = op.get_bind()

    # --- Idempotency guard ---
    if _already_migrated(bind):
        print("Score column already exists – migrating nothing (idempotent).")
        return

    # --- Step 1: read every row with its test running_number and points ---
    rows = bind.execute(
        text(
            "SELECT tr.id, t.running_number, tr.points"
            " FROM test_results tr"
            "   LEFT JOIN test_registrations tre ON tre.id = tr.test_registration_id"
            "   LEFT JOIN tests                 t ON t.id = tre.test_id"
        )
    ).fetchall()

    data_by_rid: dict[int, tuple] = {}
    for row in rows:
        rid, rn, pts = int(row[0]), row[1], row[2]
        data_by_rid[rid] = (pts, rn)

    warned_ids: list[int] = []
    total_converted = 0
    skipped_null = 0

    for rid, (pts, rn) in data_by_rid.items():
        if pts is None or rn is None:
            skipped_null += 1
            continue
        divisor = DIVISORS.get(int(rn))
        if divisor is None:
            warned_ids.append(rid)
            total_converted += 1  # unconverted but still migrated (raw value kept)
            continue
        total_converted += 1

    if warned_ids:
        print(
            "WARNING: these test_result rows could not be converted "
            "(no known scale): %s" % ", ".join(str(i) for i in warned_ids)
        )
    if skipped_null > 0 and total_converted == 0:
        # Nothing to migrate at all? Skip.
        print("No scores to convert (all null).")
        return

    # --- Step 2: Recreate table using a single bulk SQL INSERT ---
    # Build the CASE expression for converting points → score.
    case_parts = ["CASE"]
    for rn, divisor in sorted(DIVISORS.items()):
        case_parts.append("WHEN t.running_number = %d THEN CAST(tr.points AS REAL) / %d * 100.0" % (rn, divisor))
    # Fallback: unknown scale → keep original points as-is (for review).
    case_parts.append("ELSE CAST(tr.points AS REAL)")
    case_expr = " %s END" % "\n          ".join(case_parts)

    bind.execute(sa.text(
        """CREATE TABLE test_results_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            test_registration_id INTEGER NOT NULL UNIQUE REFERENCES test_registrations(id),
            attended BOOLEAN NOT NULL DEFAULT 0,
            score REAL,
            passed BOOLEAN,
            notes TEXT NOT NULL DEFAULT '',
            recorded_at DATETIME NOT NULL,
            recorded_by_id INTEGER NOT NULL REFERENCES users(id)
        )"""
    ))

    # Bulk copy with computed score.
    bind.execute(sa.text(
        """INSERT INTO test_results_new
             (id, test_registration_id, attended, score, passed, notes, recorded_at, recorded_by_id)
          SELECT tr.id,
                 tr.test_registration_id,
                 tr.attended,
                 %s,
                 tr.passed,
                 tr.notes,
                 tr.recorded_at,
                 tr.recorded_by_id
            FROM test_results tr
            LEFT JOIN test_registrations tre ON tre.id = tr.test_registration_id
            LEFT JOIN tests                 t ON t.id = tre.test_id""" % case_expr
    ))

    # Swap tables.
    op.execute("DROP TABLE test_results")
    op.execute("ALTER TABLE test_results_new RENAME TO test_results")

    # Print summary.
    if total_converted > 0:
        print(f"Migrated {total_converted} row(s) from points → score (%).")
    if skipped_null > 0:
        print(f"Preserved {skipped_null} row(s) with null score (unchanged).")


def downgrade() -> None:
    bind = op.get_bind()

    # Recreate old table with integer 'points' column.
    bind.execute(sa.text(
        """CREATE TABLE test_results_old (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            test_registration_id INTEGER NOT NULL UNIQUE REFERENCES test_registrations(id),
            attended BOOLEAN NOT NULL DEFAULT 0,
            points INTEGER,
            passed BOOLEAN,
            notes TEXT NOT NULL DEFAULT '',
            recorded_at DATETIME NOT NULL,
            recorded_by_id INTEGER NOT NULL REFERENCES users(id)
        )"""
    ))

    bind.execute(sa.text(
        "INSERT INTO test_results_old "
        "(id, test_registration_id, attended, points, passed, notes, recorded_at, recorded_by_id) "
        "SELECT id, test_registration_id, attended, CAST(COALESCE(score, 0) AS INTEGER), "
        "passed, notes, recorded_at, recorded_by_id FROM test_results"
    ))

    op.execute("DROP TABLE test_results")
    op.execute("ALTER TABLE test_results_old RENAME TO test_results")

