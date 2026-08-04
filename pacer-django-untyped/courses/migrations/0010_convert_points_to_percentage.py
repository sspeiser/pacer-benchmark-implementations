# Migration to convert TestResult.points (IntegerField) → percentage (FloatField)
# and perform one-time data migration converting old points to percentages.

from django.db import migrations, models


def convert_points_to_percentage(apps, schema_editor):
    """
    Convert existing TestResult points values to percentages using the divisor
    table based on each test's running_number (sequential number within course).

    Divisor table:
        Tests 1, 2, 4, 5 → divisor = 60
        Tests 3, 6       → divisor = 30

    Test results with null scores are left untouched.
    Results for test numbers outside 1-6 or producing out-of-range values
    are flagged with a warning and left unconverted (not clamped).
    """
    TestResult = apps.get_model("courses", "TestResult")
    Test = apps.get_model("courses", "Test")

    # Only proceed if the 'points' column actually exists (first-run safety)
    # This makes the migration idempotent — running on a db that already has
    # 'percentage' is a no-op.
    try:
        TestResult._meta.get_field("points")
    except Exception:
        return  # nothing to migrate — field already renamed

    DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

    results = TestResult.objects.filter(points__isnull=False)
    # Need test registration → test relationship for each result
    updated_count = 0
    skipped_count = 0
    warning_count = 0

    for result in results:
        points_value = result.points
        try:
            test_number = result.test_registration.test.running_number
        except Exception:
            print(
                f"WARNING: TestResult id={result.id} has no valid test_registration→test, leaving unconverted (points={points_value})"
            )
            skipped_count += 1
            continue

        if test_number not in DIVISORS:
            print(
                f"WARNING: TestResult id={result.id} belongs to test #{test_number} "
                f"(no known divisor for that number), leaving unconverted (points={points_value})"
            )
            skipped_count += 1
            continue

        divisor = DIVISORS[test_number]
        percentage_value = (points_value / divisor) * 100.0

        # Check if the converted value is out of normal range (data quality issue)
        if percentage_value < 0 or percentage_value > 100:
            print(
                f"WARNING: TestResult id={result.id} converts to {percentage_value}% "
                f"from points={points_value} (test #{test_number}, divisor={divisor}) — outside 0-100, stored as-is for review"
            )
            warning_count += 1
            # Still store the value — spec says do NOT clamp

        result.percentage = percentage_value
        result.save(update_fields=["percentage"])
        updated_count += 1

    print(f"Points→Percentage migration: {updated_count} converted, {skipped_count} skipped, {warning_count} warnings")


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Step 1: Add new nullable 'percentage' column (FloatField)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(blank=True, null=True),
        ),
        # Step 2: Run data migration to populate percentage from points
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_code=migrations.RunPython.noop,
        ),
        # Step 3: Remove old 'points' column
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
