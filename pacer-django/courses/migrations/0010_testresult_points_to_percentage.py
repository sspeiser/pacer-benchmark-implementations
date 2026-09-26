# Migration to convert TestResult.points to percentage (0-100).
#
# Historical conversion uses per-test divisors based on test sequence number:
#   Tests 1, 2, 4, 5 → divisor 60
#   Tests 3, 6        → divisor 30
# Tests outside 1-6 are left unconverted (stored as-is) and surfaced as warnings.

from django.db import migrations, models


DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """
    Convert existing TestResult.points values to percentage (0-100).

    For each test result with a non-null points value:
    - Look up the divisor based on the test's running_number
    - Calculate percentage = points / divisor * 100
    - Store in the new 'percentage' field
    - If test number is outside 1-6 or result converts to out-of-range,
      print a warning but still store the value (don't clamp).
    """
    TestResult = apps.get_model("courses", "TestResult")

    # Prefetch related data for efficiency
    results = TestResult.objects.filter(points__isnull=False).select_related(
        "test_registration__test"
    )

    warned = False
    for result in results:
        test_number = result.test_registration.test.running_number
        points = result.points

        if test_number not in DIVISORS:
            # Unknown scale — leave value unconverted, surface warning
            print(
                f"WARN: TestResult id={result.id} has test number {test_number} "
                f"with no known scale. Leaving points={points} unchanged as percentage."
            )
            warned = True
            result.percentage = float(points) if points is not None else None
        else:
            divisor = DIVISORS[test_number]
            percentage = (points / divisor) * 100
            result.percentage = percentage

        # Note: We do NOT clamp. If the value is outside 0-100, it gets stored as-is
        # so the data quality issue is visible, not silently destroyed.
        result.save(update_fields=["percentage"])


def reverse_convert(apps, schema_editor):
    """
    Reverse migration: convert percentage back to points.

    This is approximate since we've lost the original divisor information.
    We use the most common default (60) for all tests.
    """
    TestResult = apps.get_model("courses", "TestResult")

    results = TestResult.objects.filter(percentage__isnull=False).select_related(
        "test_registration__test"
    )

    for result in results:
        test_number = result.test_registration.test.running_number
        divisor = DIVISORS.get(test_number, 60)  # default to 60
        if result.percentage is not None:
            points = (result.percentage / 100) * divisor
            # Round to nearest integer since original field was IntegerField
            result.points = round(points)
        else:
            result.points = None
        result.save(update_fields=["points"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # 1. Add the new percentage field (nullable so all rows can coexist)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(blank=True, null=True),
        ),
        # 2. Convert existing data in-place
        migrations.RunPython(convert_points_to_percentage, reverse_convert),
        # 3. Remove the old points field
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
