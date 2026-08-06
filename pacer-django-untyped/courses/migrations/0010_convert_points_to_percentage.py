"""
Migration: Convert test result scores from points (scaled per-test) to percentage (0-100).

Schema changes:
  - Add new FloatField 'percentage' (nullable, blank)
  - Remove old IntegerField 'points'
  
Data migration (during schema change):
  - For each TestResult with a non-null points value:
    percentage = points / divisor * 100
  - Divisor mapping by the test's running_number:
      running_number 1, 2, 4, 5 → 60  
      running_number 3, 6       → 30
  - Rows with unknown test numbers (running_number not in {1..6}) are left unconverted;
    a warning names the affected rows.

Reverse migration: cannot reliably reconstruct original integer points from Float percentages.
"""

from django.db import migrations, models, transaction


def convert_points_to_percentage(apps, schema_editor):
    """Convert existing points to percentage based on test's running_number."""
    TestResult = apps.get_model("courses", "TestResult")
    Registration = apps.get_model("courses", "TestRegistration")
    Test = apps.get_model("courses", "Test")

    # Mapping of test number (running_number) to divisor
    DIVISOR_MAP = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

    # Gather results that need conversion.
    # At this point the column 'points' still exists and the model has .points.
    test_results_qs = (
        TestResult.objects.filter(points__isnull=False)
        .select_related("test_registration__test")
    )

    unmapped_count = 0
    converted_count = 0

    for result in test_results_qs:
        reg = result.test_registration
        if not hasattr(reg, "test"):
            continue
        test_num = result.test_registration.test.running_number

        if test_num not in DIVISOR_MAP:
            unmapped_count += 1
            print(
                f"WARNING: TestResult id={result.id} belongs to test "
                f"id={result.test_registration.test.id} "
                f"(running_number={test_num}), no known scale. "
                f"Original value was {result.points}. Left unconverted."
            )
            continue

        divisor = DIVISOR_MAP[test_num]
        percentage_value = result.points / divisor * 100

        # Write the converted value; 'percentage' column now exists (added above)
        result.percentage = percentage_value
        with transaction.atomic():
            result.save(update_fields=["percentage"])
        converted_count += 1

    print(f"Converted {converted_count} test results to percentages.")
    if unmapped_count:
        print(
            f"WARNING: {unmapped_count} test result(s) had no known scale "
            "(test running_number not in 1-6). These rows were left unconverted."
        )


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # 1. Add the new float column (nullable so we can proceed without data)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(null=True, blank=True),
        ),
        # 2. Convert data while both columns still exist on the old model
        migrations.RunPython(convert_points_to_percentage, migrations.RunPython.noop),
        # 3. Remove the old 'points' column
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
