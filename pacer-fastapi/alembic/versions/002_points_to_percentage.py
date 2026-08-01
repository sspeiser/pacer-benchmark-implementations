"""Convert test-result points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-08-01

One-time migration: every existing TestResult's `points` integer column is
replaced by a `percentage` Float column.  Existing rows are converted using
the scale for their test's sequence number (tests 1,2,4,5 out of 60;
tests 3,6 out of 30).

Idempotent: safe to run against a database that already has the new shape
(percentage column) or the old shape (points column).
"""
from __future__ import annotations

import logging

import sqlalchemy as sa
from alembic import op

revision: str = "002"
down_revision: str = "001"
branch_labels = None
depends_on = None

logger = logging.getLogger("alembic_migration")

# Divisor for each test sequence number (running_number) within a course.
TEST_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def upgrade() -> None:
    connection = op.get_bind()
    dialect_name = connection.engine.url.get_backend_name() or "sqlite"

    # Check whether the migration has already been applied by looking for
    # the `percentage` column. If it exists we skip — idempotent.
    inspector = sa.inspect(connection.engine)
    columns = {col["name"] for col in inspector.get_columns("test_results")}

    if "percentage" in columns:
        # Already migrated (or never had `points`).
        return

    # --- Convert existing rows --------------------------------------------------
    # Build a mapping of test_registration_id -> divisor using the test's
    # running_number.  This join is:
    #   test_results -> test_registrations -> tests
    conversion_sql = sa.text("""
        SELECT
            tr.id AS registration_id,
            t.running_number AS test_seq
        FROM test_registrations tr
        JOIN tests t ON tr.test_id = t.id
    """)
    reg_to_seq: dict[int, int] = {}
    for row in connection.execute(conversion_sql):
        reg_to_seq[row[0]] = row[1]

    # Read existing test_results
    results_sql = sa.text("""
        SELECT id, test_registration_id, attended, points, passed, notes,
               recorded_at, recorded_by_id
        FROM test_results
    """)
    existing_rows = list(connection.execute(results_sql))

    if not existing_rows:
        # No data to convert; just rename the column.
        _rename_column_dialect(dialect_name)
        return

    warnings: list[str] = []
    converted_rows: list[tuple] = []

    for row in existing_rows:
        result_id, reg_id, attended, points, passed, notes, recorded_at, recorded_by_id = row

        if points is None:
            # Null stays null.
            converted_rows.append(
                (result_id, reg_id, attended, None, passed, notes, recorded_at, recorded_by_id)
            )
            continue

        test_seq = reg_to_seq.get(reg_id)
        divisor = TEST_DIVISORS.get(test_seq) if test_seq is not None else None

        if divisor is None:
            # Test number outside 1-6 — leave unconverted.
            warnings.append(
                f"TestResult id={result_id} (registration {reg_id}): "
                f"test_seq={test_seq} has no known divisor — left unconverted"
            )
            # Store the raw points value as-is (will look wrong but not destroyed).
            converted_rows.append(
                (result_id, reg_id, attended, float(points), passed, notes, recorded_at, recorded_by_id)
            )
            continue

        pct = points / divisor * 100

        if pct < 0 or pct > 100:
            warnings.append(
                f"TestResult id={result_id} (registration {reg_id}): "
                f"converted to {pct}% — outside 0-100 range"
            )

        converted_rows.append(
            (result_id, reg_id, attended, pct, passed, notes, recorded_at, recorded_by_id)
        )

    if warnings:
        for w in warnings:
            logger.warning(w)

    # --- Recreate table with new schema -----------------------------------------
    if dialect_name == "sqlite":
        _migrate_sqlite(connection, converted_rows)
    else:
        _migrate_generic(connection, converted_rows)


def _rename_column_dialect(dialect_name: str) -> None:
    """Rename `points` to `percentage` and change type when no data exists."""
    if dialect_name == "sqlite":
        with op.batch(table_name="test_results") as batch:
            batch.alter_column(
                "points",
                existing_type=sa.Integer(),
                existing_nullable=True,
                new_column_name="percentage",
                type_=sa.Float(),
                nullable=True,
            )
    else:
        op.alter_column(
            "test_results",
            "points",
            new_column_name="percentage",
            type_=sa.Float(),
            existing_type=sa.Integer(),
            existing_nullable=True,
        )


def _migrate_sqlite(connection: sa.Connection, converted_rows: list[tuple]) -> None:
    """SQLite requires table recreation for column renames + type changes."""

    # Drop all indexes that reference the old column names
    inspector = sa.inspect(connection.engine)

    # Create new table with the correct schema
    connection.execute(sa.text("""
        CREATE TABLE test_results_new (
            id INTEGER PRIMARY KEY,
            test_registration_id INTEGER NOT NULL UNIQUE REFERENCES test_registrations(id),
            attended BOOLEAN NOT NULL DEFAULT 0,
            percentage REAL,
            passed BOOLEAN,
            notes TEXT NOT NULL DEFAULT '',
            recorded_at DATETIME NOT NULL,
            recorded_by_id INTEGER NOT NULL REFERENCES users(id)
        )
    """))

    # Insert converted rows
    insert_sql = sa.text("""
        INSERT INTO test_results_new
            (id, test_registration_id, attended, percentage, passed, notes, recorded_at, recorded_by_id)
        VALUES (:id, :test_registration_id, :attended, :percentage, :passed, :notes, :recorded_at, :recorded_by_id)
    """)

    for row in converted_rows:
        connection.execute(insert_sql, {
            "id": row[0],
            "test_registration_id": row[1],
            "attended": row[2],
            "percentage": row[3],
            "passed": row[4],
            "notes": row[5],
            "recorded_at": row[6],
            "recorded_by_id": row[7],
        })

    # Drop old, rename new
    connection.execute(sa.text("DROP TABLE test_results"))
    connection.execute(sa.text("ALTER TABLE test_results_new RENAME TO test_results"))


def _migrate_generic(connection: sa.Connection, converted_rows: list[tuple]) -> None:
    """For non-SQLite dialects: alter column directly."""

    # Rename and change type
    op.alter_column(
        "test_results",
        "points",
        new_column_name="percentage",
        type_=sa.Float(),
        existing_type=sa.Integer(),
        existing_nullable=True,
    )

    # Now update the values using raw SQL with a CTE/join
    for row in converted_rows:
        connection.execute(
            sa.text("""
                UPDATE test_results SET percentage = :pct WHERE id = :rid
            """),
            {"pct": row[3], "rid": row[0]},
        )


def downgrade() -> None:
    # Reverse: rename percentage back to points and cast to Integer.
    # This is informational only — production data should not be rolled back.
    connection = op.get_bind()
    dialect_name = connection.engine.url.get_backend_name() or "sqlite"

    inspector = sa.inspect(connection.engine)
    columns = {col["name"] for col in inspector.get_columns("test_results")}

    if "points" in columns:
        return  # Already in old shape.

    if dialect_name == "sqlite":
        connection.execute(sa.text("""
            CREATE TABLE test_results_old (
                id INTEGER PRIMARY KEY,
                test_registration_id INTEGER NOT NULL UNIQUE REFERENCES test_registrations(id),
                attended BOOLEAN NOT NULL DEFAULT 0,
                points INTEGER,
                passed BOOLEAN,
                notes TEXT NOT NULL DEFAULT '',
                recorded_at DATETIME NOT NULL,
                recorded_by_id INTEGER NOT NULL REFERENCES users(id)
            )
        """))
        connection.execute(sa.text("""
            INSERT INTO test_results_old (id, test_registration_id, attended, points, passed, notes, recorded_at, recorded_by_id)
            SELECT id, test_registration_id, attended, CAST(percentage AS INTEGER), passed, notes, recorded_at, recorded_by_id
            FROM test_results
        """))
        connection.execute(sa.text("DROP TABLE test_results"))
        connection.execute(sa.text("ALTER TABLE test_results_old RENAME TO test_results"))
    else:
        op.alter_column(
            "test_results",
            "percentage",
            new_column_name="points",
            type_=sa.Integer(),
            existing_type=sa.Float(),
            existing_nullable=True,
        )
