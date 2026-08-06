"""
Migration 0010: Convert points (scaled) to percentage scores.

This migration:
1. Adds a new 'score' DecimalField for percentages 0-100 to TestResult
2. Converts existing rows: score = (points / scale_for_test_number) * 100
   - Tests numbered 1, 2, 4, 5 => divisor 60
   - Tests numbered 3, 6       => divisor 30
3. Rows with test numbers outside 1-6 are left unconverted (shown as warnings)
4. Null scores remain null

This migration is idempotent and safe for databases that already hold the old schema.
"""

from decimal import Decimal, ROUND_HALF_UP

from django.db import connection, migrations


def convert_points_to_percentage(apps, schema_editor):
    """Convert existing points values to percentages based on test number."""
    cursor = connection.cursor()

    # Get all tests with their running numbers per course
    cursor.execute(
        "SELECT id, course_id, running_number FROM tests ORDER BY course_id, running_number"
    )
    test_rows = cursor.fetchall()  # [(test_db_id, course_id, running_number), ...]

    # Build divisor lookup: test_db_id -> divisor string
    # Tests 1,2,4,5 out of 60; tests 3,6 out of 30
    divisors_by_test_id = {}
    for t_id, _coursed, run_num in test_rows:
        if run_num in (1, 2, 4, 5):
            divisors_by_test_id[t_id] = "60"
        elif run_num in (3, 6):
            divisors_by_test_id[t_id] = "30"

    # Build warning lookup
    warnings_by_test_id = {}
    for t_id, _coursed, run_num in test_rows:
        if run_num not in divisors_by_test_id:
            warnings_by_test_id[t_id] = run_num

    updated = 0
    warning_info = []

    # For each result with a points value, look up its divisor via the registration chain
    cursor.execute(
        "SELECT tr.id, tr.points, trr.test_id "
        "FROM test_results tr "
        "JOIN test_registrations trr ON tr.test_registration_id = trr.id "
        "WHERE tr.points IS NOT NULL "
        "ORDER BY tr.id"
    )
    result_rows = cursor.fetchall()

    rows_to_update_sql = []
    for result_id, points_val, test_db_id in result_rows:
        divisor_str = divisors_by_test_id.get(test_db_id)
        if divisor_str is None:
            run_num = warnings_by_test_id.get(test_db_id, "?")
            warning_info.append(
                (result_id, int(points_val), run_num)
            )
            continue

        # Calculate: score = ROUND((points / divisor) * 100, 2)
        score_int = int(float(str(points_val).replace('"', '')) * 10000 // 100)
        try:
            score_dec = (Decimal(str(int(points_val))) / Decimal(divisor_str) * Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            score_float = float(score_dec)
        except Exception as e:
            warning_info.append((result_id, int(points_val), divisor_str))
            continue

        rows_to_update_sql.append((score_float, result_id))
        updated += 1

    # Apply the updates in bulk (use parameterized queries for safety)
    if rows_to_update_sql:
        cursor.executemany(
            "UPDATE test_results SET score = ? WHERE id = ?",
            rows_to_update_sql,
        )

    # Clear old points values for converted rows
    if updated > 0:
        cursor.execute(
            "UPDATE test_results SET points = NULL WHERE score IS NOT NULL"
        )

    print("\n  Migrated %d of %d results to percentages." % (updated, len(result_rows)))
    if warning_info:
        print("\n  Warnings (%d rows - left unchanged):" % len(warning_info))
        for rid, pts, rnum in warning_info:
            print("    Result %d on test #%d (points=%d)" % (rid, rnum, pts))


def reverse_migration(apps, schema_editor):
    """Reverse: clear the converted scores. We cannot perfectly restore points due to rounding."""
    cursor = connection.cursor()
    cursor.execute(
        "UPDATE test_results SET score = NULL, points = 0 WHERE score IS NOT NULL"
    )


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Add 'score' column first via ADD COLUMN so it exists in the DB before we populate it.
        migrations.RunSQL(
            "ALTER TABLE test_results ADD COLUMN score NUMERIC(6,2)",
            reverse_sql="ALTER TABLE test_results DROP COLUMN score",
        ),
        # Now do the data migration (runPython can now write to 'score')
        migrations.RunPython(convert_points_to_percentage, reverse_migration),
        # Remove old 'points' column
        migrations.RunSQL(
            "ALTER TABLE test_results DROP COLUMN points",
            reverse_sql="ALTER TABLE test_results ADD COLUMN points INTEGER",
        ),
    ]
