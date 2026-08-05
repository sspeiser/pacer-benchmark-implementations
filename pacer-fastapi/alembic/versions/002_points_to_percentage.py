"""Convert test result points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-01-02 00:00:00.000000

One-time migration: renames the `points` column on test_results to `score`,
changes its type from INTEGER to FLOAT, and converts every existing value
from unscaled points into a 0–100 percentage using the per-test divisor table.

Divisor mapping (based on test running_number within its course):
    1 → 60, 2 → 60, 3 → 30, 4 → 60, 5 → 60, 6 → 30

Idempotent: safe to run against an already-migrated database.
"""
from __future__ import annotations

import logging
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger(__name__)

# Divisor lookup: test running_number → max points for that scale
DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def upgrade() -> None:
    """Convert test_results.points (integer) → test_results.score (float percentage)."""

    # Idempotency check
    columns = _get_column_names("test_results")
    if not columns:
        return  # Table doesn't exist yet

    if "score" in columns:
        logger.info("Migration 002 already applied (column 'score' exists)")
        return

    if "points" not in columns:
        logger.info("No 'points' column on test_results — nothing to migrate")
        return

    # Step 1: Convert existing points → percentage using raw SQL CASE expression
    _convert_existing_scores()

    logger.info("Starting migration 002: converting points → score")
    # Step 2: Rename and change type via table rebuild (required by SQLite)
    _rebuild_column_points_to_score()
    logger.info("Migration 002 complete")


def _get_column_names(table_name: str) -> list[str]:
    """Get column names for a table."""
    try:
        rows = op.execute(sa.text(f"PRAGMA table_info({table_name})")).fetchall()
        return [str(r[1]) for r in rows] if rows else []
    except Exception:
        return []


def _get_all_column_defs(table_name: str) -> list[tuple[str, str, bool, any, bool]]:
    """Get full column definitions from PRAGMA."""
    try:
        rows = op.execute(sa.text(f"PRAGMA table_info({table_name})")).fetchall()
        result = []
        for row in rows:
            cid = int(row[0])
            name = str(row[1])
            col_type = str(row[2])
            notnull = bool(int(row[3]))
            default_val = row[4]  # Python None if no default, string otherwise  
            pk = bool(int(row[5]))
            result.append((name, col_type, notnull, default_val, pk))
        return result
    except Exception:
        return []


def _get_foreign_keys(table_name: str) -> list[tuple[str, str, any, int, str]]:
    """Get foreign key info from PRAGMA."""
    try:
        rows = op.execute(sa.text(f"PRAGMA foreign_key_list({table_name})")).fetchall()
        result = []
        for row in rows:
            fk_id = int(row[0])
            seq = int(row[1]) if len(row) > 1 else None
            ref_table = str(row[2])
            from_col = str(row[3]) if len(row) > 3 else None
            to_col = str(row[4]) if len(row) > 4 else None
            result.append((from_col, ref_table, to_col, seq))
        return result
    except Exception:
        return []


def _convert_existing_scores() -> None:
    """Convert existing points values to percentages based on test running_number.
    
    For each test number (1-6) with a known divisor, update matching rows.
    Null scores stay null. Unknown test numbers are left unconverted and warned.
    """
    # Build CASE expression
    case_parts = []
    for test_num, divisor in DIVISORS.items():
        case_parts.append(
            f"When t.running_number = {test_num} Then tr.points * 100.0 / {divisor}"
        )

    # Update all rows that match a known test number  
    op.execute(sa.text(f"""
        UPDATE test_results
        SET points = (
            SELECT CASE 
                {chr(10).join('                ' + p for p in case_parts)}
                ELSE tr.points END
            FROM test_registrations tr
            JOIN tests t ON tr.test_id = t.id
            WHERE tr.id = test_results.test_registration_id
        )
        WHERE points IS NOT NULL AND 
              EXISTS (
                  SELECT 1 FROM test_registrations tr2
                  JOIN tests t2 ON tr2.test_id = t2.id
                  WHERE tr2.id = test_results.test_registration_id
                    AND t2.running_number IN ({', '.join(str(k) for k in DIVISORS)})
              )
    """))

    # Log out-of-range values (data quality issues)
    _log_out_of_range_warnings(before_rename=True)


def _log_out_of_range_warnings(before_rename: bool = False):
    """Warn about scores outside 0-100."""
    col = "points" if before_rename else "score"
    try:
        result = op.execute(sa.text(f"""
            SELECT test_results.id, {col}, tr.test_id
            FROM test_results
            JOIN test_registrations tr ON tr.id = test_results.test_registration_id
            JOIN tests t ON t.id = tr.test_id
            WHERE {col} IS NOT NULL AND ({col} < 0 OR {col} > 100)
        """)).fetchall()
        for row in result:
            logger.warning(
                "Data quality warning: test_result id=%s has out-of-range %s value %s "
                "(test_id=%s)",
                row[0], col, row[1], row[2] if len(row) > 2 else "?"
            )
    except Exception as e:
        logger.debug("Could not check for out-of-range values: %s", e)


def _rebuild_column_points_to_score() -> None:
    """Rebuild test_results table to rename 'points' → 'score' and change type to FLOAT.
    
    SQLite doesn't support ALTER COLUMN with both name change and type change in one step,
    so we must recreate the table.
    """
    # Get column definitions  
    old_col_defs = _get_all_column_defs("test_results")
    if not old_col_defs:
        return
    
    # Build new column list (points → score FLOAT)
    new_col_defs = []
    for name, col_type, notnull, default_val, pk in old_col_defs:
        if name == "points":
            new_name = "score"
            type_str = "FLOAT"
            nn_flag = False  # nullable (matches original which was nullable for points)
            def_val = None
        else:
            new_name = name
            type_str = col_type
            nn_flag = notnull
            def_val = default_val
        
        parts = [f"{new_name} {type_str}"]

        if pk:
            parts.append("PRIMARY KEY")
        elif nn_flag and def_val is None:
            parts.append("NOT NULL")
        elif def_val is not None:
            # Check if this is a text default that needs quoting
            type_upper = type_str.upper()
            if "TEXT" in type_upper or "STRING" in type_upper or "DATETIME" in type_upper:
                parts.append(f"DEFAULT '{def_val}'")
            else:
                parts.append(f"DEFAULT {def_val}")
        
        new_col_defs.append("    " + ", ".join(parts))
    
    # Get foreign key info to preserve
    fks = _get_foreign_keys("test_results")
    
    fk_defs = []
    seen_refs: set[tuple] = set()
    for from_col, ref_table, to_col, seq in fks:
        if (from_col, ref_table) not in seen_refs:
            # Rename the FK column reference too
            actual_from = "score" if from_col == "points" else from_col
            fk_defs.append(
                f"    FOREIGN KEY({actual_from}) REFERENCES {ref_table}({to_col})"
            )
            seen_refs.add((from_col, ref_table))

    # Get original unique constraints by reading the CREATE TABLE SQL
    create_sql = op.execute(
        sa.text("SELECT sql FROM sqlite_master WHERE type='table' AND name='test_results'")
    ).scalar()
    
    unique_cols: list[str] = []
    if create_sql:
        # Find UNIQUE constraints on non-primary-key columns
        import re
        unique_matches = re.findall(r"UNIQUE\s*\(([^)]+)\)", create_sql)
        for m in unique_matches:
            cols = [c.strip() for c in m.split(",")]
            # Update column names if points is involved
            updated = ["score" if c == "points" else c for c in cols]
            unique_cols.append(f"    UNIQUE ({', '.join(updated)})")

    all_defs = new_col_defs + fk_defs + [u for u in unique_cols]
    
    new_ddl = "CREATE TABLE test_results_new (\n" + ",\n".join(all_defs) + "\n)"
    
    # Track column mapping for data copy
    old_names = [name for name, _, _, _, _ in old_col_defs]
    new_names = []
    for name, _, _, _, _ in old_col_defs:
        new_names.append("score" if name == "points" else name)
    
    logger.info("Rebuilding test_results table (points → score)")
    
    op.execute(sa.text("PRAGMA foreign_keys=OFF"))
    try:
        # Create new schema
        op.execute(sa.text(new_ddl))
        
        # Copy the data
        op.execute(sa.text(
            f"INSERT INTO test_results_new ({', '.join(new_names)}) "
            f"SELECT {', '.join(old_names)} FROM test_results"
        ))
        
        # Drop old, rename new
        op.execute(sa.text("DROP TABLE test_results"))
        op.execute(sa.text("ALTER TABLE test_results_new RENAME TO test_results"))
    finally:
        op.execute(sa.text("PRAGMA foreign_keys=ON"))


def downgrade() -> None:
    """Reverse: rename score back to points as integer."""
    columns = _get_column_names("test_results")
    if "score" not in columns:
        logger.info("Downgrade skipped — no 'score' column found")
        return
    
    old_col_defs = _get_all_column_defs("test_results")
    if not old_col_defs:
        return
    
    new_col_defs = []
    for name, col_type, notnull, default_val, pk in old_col_defs:
        if name == "score":
            new_name = "points"
            type_str = "INTEGER"
            nn_flag = False
            def_val = None
        else:
            new_name = name
            type_str = col_type
            nn_flag = notnull
            def_val = default_val
        
        parts = [f"{new_name} {type_str}"]

        if pk:
            parts.append("PRIMARY KEY")
        elif nn_flag and def_val is None:
            parts.append("NOT NULL")
        elif def_val is not None:
            type_upper = type_str.upper()
            if "TEXT" in type_upper or "STRING" in type_upper or "DATETIME" in type_upper:
                parts.append(f"DEFAULT '{def_val}'")
            else:
                parts.append(f"DEFAULT {def_val}")
        
        new_col_defs.append("    " + ", ".join(parts))
    
    fks = _get_foreign_keys("test_results")
    fk_defs = []
    seen_refs: set[tuple] = set()
    for from_col, ref_table, to_col, seq in fks:
        if (from_col, ref_table) not in seen_refs:
            actual_from = "points" if from_col == "score" else from_col
            fk_defs.append(
                f"    FOREIGN KEY({actual_from}) REFERENCES {ref_table}({to_col})"
            )
            seen_refs.add((from_col, ref_table))

    old_names = [name for name, _, _, _, _ in old_col_defs]
    new_names = ["points" if n == "score" else n for n in old_names]

    create_sql = op.execute(
        sa.text("SELECT sql FROM sqlite_master WHERE type='table' AND name='test_results'")
    ).scalar()
    
    import re as _re
    unique_cols: list[str] = []
    if create_sql:
        unique_matches = _re.findall(r"UNIQUE\s*\(([^)]+)\)", create_sql)
        for m in unique_matches:
            cols = [c.strip() for c in m.split(",")]
            updated = ["points" if c == "score" else c for c in cols]
            unique_cols.append(f"    UNIQUE ({', '.join(updated)})")

    all_defs = new_col_defs + fk_defs + [u for u in unique_cols]
    
    new_ddl = "CREATE TABLE test_results_new (\n" + ",\n".join(all_defs) + "\n)"
    
    op.execute(sa.text("PRAGMA foreign_keys=OFF"))
    try:
        op.execute(sa.text(new_ddl))
        # Truncate to integer on downgrade
        cast_exprs = []
        for old in old_names:
            if old == "score":
                cast_exprs.append(f"CAST({old} AS INTEGER)")
            else:
                cast_exprs.append(old)
        
        op.execute(sa.text(
            f"INSERT INTO test_results_new ({', '.join(new_names)}) "
            f"SELECT {', '.join(cast_exprs)} FROM test_results"
        ))
        
        op.execute(sa.text("DROP TABLE test_results"))
        op.execute(sa.text("ALTER TABLE test_results_new RENAME TO test_results"))
    finally:
        op.execute(sa.text("PRAGMA foreign_keys=ON"))
