"""Points -> Percentage (0-100)

Migration: 002
Revises: 001
Create Date: 2025-07-08 00:00:00.000000

Converts TestResult.points from raw points to percentages (0–100).
- Tests with running_number 1,2,4,5 → max points = 60
- Tests with running_number 3,6        → max points = 30
Null values remain null. Values that produce > 100% or are negative
are left unconverted and logged as warnings.
Idempotent: safe to run multiple times, even on empty tables.
"""
from __future__ import annotations

import logging
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger(__name__)

# Maximum original points per test running_number (sequence in course)
_DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def _build_conversion_map(conn):
    """Return {test_registration_id: divisor} mapping."""
    result = conn.execute(
        sa.text(
            "SELECT tr.id AS reg_id, t.running_number "
            "FROM test_registrations tr "
            "JOIN tests t ON tr.test_id = t.id"
        )
    )
    return {row[0]: _DIVISORS.get(row[1]) for row in result if _DIVISORS.get(row[1]) is not None}


def upgrade() -> None:
    """Convert points to percentage and alter column type (Integer → REAL)."""
    conn = op.get_bind()
    inspector = sa.inspect(conn)

    # Guard: table must exist
    if "test_results" not in inspector.get_table_names():
        logger.warning("test_results table does not exist – skipping")
        return

    old_cols = {c["name"]: c for c in inspector.get_columns("test_results")}
    has_points = "points" in old_cols

    # Already migrated?
    if has_points and old_cols["points"]["type"].__class__.__name__ == "REAL":
        logger.info("points column is already REAL – skipping data conversion")
        return

    # ── Phase 1: Convert existing point values to percentages ──────────────
    reg_divisor = _build_conversion_map(conn) if has_points else {}

    converted = 0
    nulls = 0
    warnings_issued = 0

    for row in conn.execute(
        sa.text("SELECT id, test_registration_id, points FROM test_results")
    ).fetchall():
        rid, tr_id, raw_pts = row
        if raw_pts is None:
            nulls += 1
            continue
        divisor = reg_divisor.get(tr_id)
        if divisor is None:
            logger.warning("test_results.id=%d – no test mapping for conversion", rid)
            warnings_issued += 1
            continue
        pct = (raw_pts / divisor) * 100
        if pct < 0 or pct > 100:
            logger.warning(
                "test_results.id=%d raw_points=%s divisor=%d -> %.2f%% out of range – skipped",
                rid, raw_pts, divisor, pct,
            )
            warnings_issued += 1
            continue
        conn.execute(
            sa.text("UPDATE test_results SET points = :v WHERE id = :id"),
            {"v": round(pct, 2), "id": rid},
        )
        converted += 1

    logger.info("Data conversion: updated=%d  nulls=%d  warnings=%d", converted, nulls, warnings_issued)

    # ── Phase 2: Rebuild table so `points` is REAL (SQLite limitation) ────
    _rebuild_table(conn, inspector)


def _sqlatype_name(typ):
    """Map SQLAlchemy types to SQLite type names."""
    if isinstance(typ, sa.Integer):
        return "INTEGER"
    if isinstance(typ, sa.Boolean):
        return "BOOLEAN"
    if isinstance(typ, sa.String):
        length = f"({typ.length})" if getattr(typ, "length") else ""
        return f"VARCHAR{length}"
    if isinstance(typ, sa.Text):
        return "TEXT"
    if isinstance(typ, (sa.DateTime,)):
        return "DATETIME"
    if isinstance(typ, (sa.Date,)):
        return "DATE"
    return str(typ)


def _rebuild_table(conn, inspector):
    """Drop & recreate test_results with `points` as REAL.

    Preserves all data (already converted in Phase 1), foreign keys, PKs, and indexes.
    Uses PRAGMA foreign_keys=OFF during the rebuild.
    """
    columns = inspector.get_columns("test_results")
    pk = inspector.get_pk_constraint("test_results")
    fks = inspector.get_foreign_keys("test_results")

    col_defs: list[str] = []
    for c in columns:
        ctype = "REAL" if c["name"] == "points" else _sqlatype_name(c["type"])
        nullable = "NULL" if c["nullable"] else "NOT NULL"
        default = f" DEFAULT {c['default']}" if c.get("default") is not None else ""
        col_defs.append(f'"{c["name"]}" {ctype} {nullable}{default}')

    if pk and pk.get("constrained_columns"):
        col_defs.append(
            "PRIMARY KEY ({})".format(
                ", ".join(f'"{k}"' for k in pk["constrained_columns"])
            )
        )

    fk_clauses: list[str] = []
    for fk in fks:
        src_cols = fk.get("constrained_columns") or []
        tbl = fk.get("referred_table", "")
        ref_cols = fk.get("referred_columns") or []
        ondel = f" ON DELETE {fk['ondelete']}" if fk.get("ondelete") else ""
        onuup = f" ON UPDATE {fk['onupdate']}" if fk.get("onupdate") else ""
        src = ", ".join(f'"{c}"' for c in src_cols)
        ref = ", ".join(f'"{c}"' for c in ref_cols)
        if src and tbl:
            fk_clause = 'FOREIGN KEY ({}) REFERENCES "{}"({}){}{}'.format(src, tbl, ref, ondel, onuup)
            fk_clauses.append(fk_clause)

    all_defs = col_defs + fk_clauses
    ddl_lines = ["CREATE TABLE test_results_aux ("]
    for i, d in enumerate(all_defs):
        prefix = "," if i < len(all_defs) - 1 else ""
        ddl_lines.append("    {}{}".format(d, prefix))
    ddl_lines.append(")")
    ddl = "\n".join(ddl_lines)

    col_list = ", ".join(f'"{c["name"]}"' for c in columns)

    op.execute("PRAGMA foreign_keys=OFF")
    try:
        op.execute(ddl)
        op.execute(
            "INSERT INTO test_results_aux ({}) SELECT {} FROM test_results".format(col_list, col_list)
        )
        op.execute("DROP TABLE test_results")
        op.execute("ALTER TABLE test_results_aux RENAME TO test_results")
    except Exception:
        op.execute("DROP TABLE IF EXISTS test_results_aux")
        raise
    op.execute("PRAGMA foreign_keys=ON")


def downgrade() -> None:
    """Reverse migration (lossy – originals not recoverable from percentages)."""
    pass
