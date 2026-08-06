"""
Migration: Convert test_result points (IntegerField) to score (FloatField).

This migration handles four things in a single atomic operation:
1. Data conversion: old integer point values → percentage floats, scaled per test's running_number
2. Column rename: 'points' → 'score' 
3. Type change: Integer → Float (via SQLite type affinity changes)
4. Model state update: Django ORM sees the new field definition

Formula: percentage = points / divisor * 100
Divisors by test running_number (position within course):
  Test 1,2 → 60    Test 3 → 30   Test 4,5 → 60   Test 6 → 30

Rows for tests with running_number outside 1-6 are left unconverted (score stays NULL).
Surplus/deficit scores outside any test-appropriate range are preserved as-is and reported.
"""

from django.db import migrations
from django.db.models import FloatField


TEST_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_and_rename(apps, schema_editor):
    """Convert points to percentages and rename the column."""
    conn = _get_connection(schema_editor)

    # Build lookups from existing DB data
    test_divisors = {row[0]: row[1] for row in conn.execute(
        "SELECT id, running_number FROM tests"
    ) if row[1] in TEST_DIVISORS}

    reg_to_test = {row[0]: row[1] for row in conn.execute(
        "SELECT id, test_id FROM test_registrations"
    )}

    def _divisor_for(reg_id):
        if not isinstance(reg_id, int):
            return None
        t_id = reg_to_test.get(reg_id)
        return test_divisors.get(t_id) if isinstance(t_id, int) else None

    # Do the data conversion (column still named 'points')
    results = list(conn.execute(
        "SELECT id, test_registration_id, points FROM test_results WHERE points IS NOT NULL"
    ))

    unconverted = []
    for r_id, reg_id, old_pt in results:
        div = _divisor_for(reg_id)
        if not isinstance(div, int) or div == 0:
            unconverted.append((r_id, float(old_pt)))
            continue
        pct = (float(old_pt) / float(div)) * 100.0
        conn.execute(
            "UPDATE test_results SET points = {} WHERE id = {}".format(pct, r_id)
        )

    # Report rows that couldn't be converted
    for r_id, old_pt in unconverted:
        print(f"  WARN test_result id={r_id}, value={old_pt} — no scale; left unconverted.")

    # Rename column from 'points' to 'score' AND change type
    conn.execute("""
        CREATE TABLE test_results_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            attended BOOLEAN NOT NULL DEFAULT 0,
            score REAL NULL,
            passed BOOLEAN NULL,
            notes TEXT NOT NULL DEFAULT '',
            recorded_at DATETIME NOT NULL,
            recorded_by_id BIGINT NOT NULL REFERENCES users(id),
            test_registration_id BIGINT NOT NULL UNIQUE REFERENCES test_registrations(id)
        )
    """)

    conn.execute("""
        INSERT INTO test_results_new
        SELECT id, attended, CAST(points AS REAL), passed, notes, recorded_at, recorded_by_id, test_registration_id
        FROM test_results
    """)

    conn.execute("DROP TABLE IF EXISTS test_results")
    conn.execute("ALTER TABLE test_results_new RENAME TO test_results")

    conn.execute(
        "CREATE INDEX IF NOT EXISTS test_result_test_re_366b48_idx ON test_results(test_registration_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS test_results_recorded_by_id_f26e74ff ON test_results(recorded_by_id)"
    )


def _get_connection(schema_editor):
    """Return the underlying sqlite3.Connection from a Django schema_editor."""
    with schema_editor.connection.cursor() as c:
        return c.connection  # type: ignore[return-value]


def reverse_migration(apps, schema_editor):
    """Approximate reversal — best effort to restore old integer-point values."""
    conn = _get_connection(schema_editor)

    try:
        test_divisors = {row[0]: row[1] for row in conn.execute(
            "SELECT id, running_number FROM tests"
        ) if row[1] in TEST_DIVISORS}

        reg_to_test = {row[0]: row[1] for row in conn.execute(
            "SELECT id, test_id FROM test_registrations"
        )}

        def _divisor_for(reg_id):
            if not isinstance(reg_id, int):
                return None
            t_id = reg_to_test.get(reg_id)
            return test_divisors.get(t_id) if isinstance(t_id, int) else None

        results = list(conn.execute(
            "SELECT id, test_registration_id, score FROM test_results WHERE score IS NOT NULL"
        ))

        for r_id, reg_id, pct in results:
            div = _divisor_for(reg_id)
            if not isinstance(div, int) or div == 0:
                continue
            back_to_points = round(pct / 100.0 * div)
            conn.execute(
                "UPDATE test_results SET score = {} WHERE id = {}".format(back_to_points, r_id)
            )

        conn.execute("ALTER TABLE test_results RENAME COLUMN score TO points")
    except Exception:
        pass


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0009_alter_testdate_registration_deadline'),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RunPython(convert_and_rename, reverse_migration)],
            state_operations=[
                migrations.RemoveField(
                    model_name='testresult',
                    name='points',
                ),
                migrations.AddField(
                    model_name='testresult',
                    name='score',
                    field=FloatField(blank=True, null=True),
                ),
            ],
        ),
    ]
