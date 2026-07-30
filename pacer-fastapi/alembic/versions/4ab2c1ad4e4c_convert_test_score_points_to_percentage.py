"""convert test score points to percentage

Revision ID: 4ab2c1ad4e4c
Revises: 001
Create Date: 2026-07-30 17:47:15.783063

This migration replaces the ``points`` column on ``test_results`` with a
new ``percentage`` column (REAL / FLOAT).  Existing rows are converted by
looking up the test's running_number to find the divisor:

    Test 1, 2, 4, 5 → divisor 60
    Test 3, 6        → divisor 30

Rows whose test number falls outside 1-6 are left as-is and reported.

The migration is safe to re-run: if ``percentage`` already exists on the
table it skips conversion (idempotent).
"""
from __future__ import annotations

import logging
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

logger = logging.getLogger(__name__)

# revision identifiers, used by Alembic.
revision: str = '4ab2c1ad4e4c'
down_revision: Union[str, None] = '001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Test-number → divisor mapping per the spec.
_DIVISORS: dict[int, int] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def _has_percentage_column(conn: sa.Connection) -> bool:
    """Return True if the test_results table already has a ``percentage`` column."""
    inspector = sa.inspect(conn)
    cols = {c['name'] for c in inspector.get_columns('test_results')}
    return 'percentage' in cols


def _sql_escape(val: object) -> str:
    """Escape a value for safe inclusion in raw SQL."""
    if val is None:
        return "NULL"
    if isinstance(val, bool):
        return "1" if val else "0"
    if isinstance(val, int | float):
        return str(val)
    s = str(val).replace("'", "''")
    return f"'{s}'"


def upgrade() -> None:
    conn = op.get_bind()

    # Idempotent guard.
    if _has_percentage_column(conn):
        logger.info("test_results.percentage already exists – migration skipped.")
        return

    # --- Read helper data ----------------------------------------------------

    reg_to_test: dict[int, int | None] = {}
    for r in conn.execute(sa.text("SELECT id, test_id FROM test_registrations")).fetchall():
        reg_to_test[r[0]] = r[1]

    test_num_by_id: dict[int, int] = {}
    for r in conn.execute(sa.text("SELECT id, running_number FROM tests")).fetchall():
        test_num_by_id[r[0]] = r[1]

    # --- Read existing result rows and compute conversion --------------------

    result_rows = conn.execute(sa.text(
        "SELECT id, test_registration_id, attended, points, passed, notes, recorded_at, recorded_by_id FROM test_results"
    )).fetchall()

    converted: int = 0
    unchanged_null: int = 0
    warned_out_of_range: list[tuple[int, int]] = []

    for row in result_rows:
        rid, reg_id, _, points_val, _, _, _, _ = row
        test_id = reg_to_test.get(reg_id) if reg_id else None
        test_num = test_num_by_id.get(test_id) if test_id else None

        if points_val is None:
            unchanged_null += 1
            continue

        if test_num is None or test_num not in _DIVISORS:
            warned_out_of_range.append((rid, test_num))
            continue

        converted += 1

    # --- Recreate table with new schema --------------------------------------

    conn.execute(sa.text("""
        CREATE TABLE test_results_new (
            id INTEGER PRIMARY KEY,
            test_registration_id INTEGER UNIQUE NOT NULL REFERENCES test_registrations(id),
            attended BOOLEAN DEFAULT 0 NOT NULL,
            percentage REAL,
            passed BOOLEAN,
            notes TEXT DEFAULT '' NOT NULL,
            recorded_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
            recorded_by_id INTEGER NOT NULL REFERENCES users(id)
        )
    """))

    for row in result_rows:
        rid, reg_id, attended, points_val, passed, notes_val, recorded_at, recorded_by_id = row
        test_id = reg_to_test.get(reg_id) if reg_id else None
        test_num = test_num_by_id.get(test_id) if test_id else None

        pct_str = _sql_escape(points_val / _DIVISORS[test_num] * 100.0) if points_val is not None and test_num in _DIVISORS else "NULL"

        sql = (
            f"INSERT INTO test_results_new "
            f"(id, test_registration_id, attended, percentage, passed, notes, recorded_at, recorded_by_id) "
            f"VALUES ({_sql_escape(rid)}, {_sql_escape(reg_id)}, {_sql_escape(attended)}, {pct_str}, {_sql_escape(passed)}, {_sql_escape(notes_val)}, {_sql_escape(recorded_at)}, {_sql_escape(recorded_by_id)})"
        )
        conn.execute(sa.text(sql))

    # Swap tables.
    conn.execute(sa.text("DROP TABLE test_results"))
    conn.execute(sa.text("ALTER TABLE test_results_new RENAME TO test_results"))

    # --- Log summary ---------------------------------------------------------

    logger.info(
        "test_results migration: %d converted, %d unchanged (null), "
        "%d warned (out-of-range test numbers)",
        converted, unchanged_null, len(warned_out_of_range),
    )
    for rid, tn in warned_out_of_range:
        logger.warning(
            "  result id=%d, test running_number=%s – left unconverted", rid, tn
        )


def downgrade() -> None:
    """Re-create the ``points`` column and round percentages back to points.

    Lossy (percentages that were not exact multiples of the divisor lose
    precision on reversal), but sufficient for undoing in development.
    """
    conn = op.get_bind()
    if not _has_percentage_column(conn):
        return

    reg_to_test: dict[int, int | None] = {}
    for r in conn.execute(sa.text("SELECT id, test_id FROM test_registrations")).fetchall():
        reg_to_test[r[0]] = r[1]

    test_num_map: dict[int, int] = {}
    for r in conn.execute(sa.text("SELECT id, running_number FROM tests")).fetchall():
        test_num_map[r[0]] = r[1]

    rows = conn.execute(sa.text(
        "SELECT id, test_registration_id, attended, percentage, passed, notes, recorded_at, recorded_by_id FROM test_results"
    )).fetchall()

    pts_rows: list[tuple] = []
    for rid, reg_id, attended, pct, passed, notes_val, recorded_at, recorded_by_id in rows:
        test_id = reg_to_test.get(reg_id) if reg_id else None
        test_num = test_num_map.get(test_id) if test_id else None

        old_points: int | None = None
        if pct is not None and test_num in _DIVISORS:
            old_points = round(pct * _DIVISORS[test_num] / 100.0)
        pts_rows.append((rid, reg_id, attended, old_points, passed, notes_val or '', recorded_at, recorded_by_id))

    conn.execute(sa.text("DROP TABLE test_results"))

    conn.execute(sa.text("""
        CREATE TABLE test_results (
            id INTEGER PRIMARY KEY,
            test_registration_id INTEGER UNIQUE NOT NULL REFERENCES test_registrations(id),
            attended BOOLEAN DEFAULT 0 NOT NULL,
            points INTEGER,
            passed BOOLEAN,
            notes TEXT DEFAULT '' NOT NULL,
            recorded_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
            recorded_by_id INTEGER NOT NULL REFERENCES users(id)
        )
    """))

    for row in pts_rows:
        conn.execute(sa.text(
            "INSERT INTO test_results VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
        ), list(row))
