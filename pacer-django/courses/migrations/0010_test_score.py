"""Rename TestResult.points (IntegerField) to score (FloatField, percentage 0-100).

Data conversion: score = points / divisor[running_number] * 100
Divisors by test number: 1→60, 2→60, 3→30, 4→60, 5→60, 6→30.

The data conversion happens FIRST in RunPython before the schema changes,
so the 'points' column is still available for reading.
"""

from django.db import migrations, models


DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_score(apps, schema_editor):
    """Convert existing points values to percentages using raw SQL."""
    from django.db import connection

    try:
        cursor = connection.cursor()
        # The DB still has 'points' column at this point (before RenameField).
        cursor.execute("""
            SELECT tr.id, t.running_number, tr.points AS raw_points
            FROM courses_testresult tr
            JOIN courses_test_registrations reg ON reg.id = tr.test_registration_id
            JOIN courses_tests t ON t.id = reg.test_id
        """)
    except Exception:
        # Table doesn't exist (fresh DB) — nothing to migrate.
        return

    rows = cursor.fetchall()
    if not rows:
        return

    converted = 0
    with connection.cursor() as cursor:
        for result_id, running_number, raw_points in rows:
            if raw_points is None:
                continue
            divisor = DIVISORS.get(running_number)
            if divisor is None:
                print(
                    f"Unconverted TestResult {result_id}: "
                    f"running_number={running_number} (no known scale)"
                )
                continue
            score = float(raw_points) / divisor * 100
            cursor.execute(
                "UPDATE courses_testresult SET score = %s WHERE id = %s",
                [score, result_id],
            )
            converted += 1

    if converted > 0:
        print(f"Migrated {converted} TestResult points to percentages.")


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Data conversion FIRST — before schema changes, 'points' column exists.
        migrations.RunPython(convert_points_to_score),
        # Then rename the column.
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="score",
        ),
        # Finally change the column type.
        migrations.AlterField(
            model_name="testresult",
            name="score",
            field=models.FloatField(
                blank=True,
                help_text="Score as a percentage (0-100).",
                null=True,
            ),
        ),
    ]
