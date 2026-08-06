"""
Migration to convert test-result scores from raw points to percentages.

Test numbers 1-6 had known scales (divisors):
    Tests 1, 2, 4, 5: out of 60
    Tests 3, 6:        out of 30

Every existing result's score is divided by the divisor for its test's
running_number and multiplied by 100 to obtain a percentage in [0, 100].

A result whose test falls outside tests 1-6 (i.e., no known divisor) is
left untouched.  A comment with affected IDs is surfaced in the migration
for manual review.
"""

from django.db import migrations


# Mapping of running_number → divisor
_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def _convert_points_to_percentages(apps, schema_editor):
    """Convert existing points values to percentages based on test running_number."""
    unconverted_ids = []

    with schema_editor.connection.cursor() as cursor:
        # Get all results that have points (the old column is still named 'points')
        cursor.execute(
            "SELECT tr.id, t.running_number, tr.points "
            "FROM test_results tr "
            "JOIN test_registrations trr ON tr.test_registration_id = trr.id "
            "JOIN tests t ON trr.test_id = t.id "
            "WHERE tr.points IS NOT NULL"
        )
        rows = cursor.fetchall()

    # Process in a separate connection context to avoid transaction issues
    update_conn = schema_editor.connection
    for result_id, running_number, raw_points in rows:
        if running_number not in _DIVISORS:
            unconverted_ids.append(str(result_id))
            continue

        divisor = _DIVISORS[running_number]
        new_percentage = float(raw_points) / divisor * 100

        # Use Django ORM directly for updates - the historical apps model still
        # has 'points' field at this point in migration
        TestResult = apps.get_model("courses", "TestResult")
        
        with schema_editor.connection.cursor() as raw_cursor:
            # Direct SQL update; note we're updating the actual DB column 'points'
            # which will be renamed to 'percentage' by a later operation in this migration
            sql = f"UPDATE test_results SET points = {new_percentage} WHERE id = {result_id}"
            raw_cursor.execute(sql)

    if unconverted_ids:
        print(
            "WARNING: {} test-result(s) could not be converted "
            "(test number outside 1-6 or result/link missing): ids={}".format(
                len(unconverted_ids), unconverted_ids
            )
        )


def _noop_reverse(apps, schema_editor):
    """Reverse data migration is a no-op since we cannot recover the original scale."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.RunPython(
            _convert_points_to_percentages,
            _noop_reverse,
        ),
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="percentage",
        ),
    ]
