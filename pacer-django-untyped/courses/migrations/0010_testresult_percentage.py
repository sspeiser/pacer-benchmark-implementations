"""
Migration to convert test result scores from raw points to percentages.

Tests 1, 2, 4, and 5 were graded out of 60 points; tests 3 and 6 out of 30.
This migration converts existing point values to percentages (0-100) by dividing
by the appropriate scale for each test's sequence number.

The field is renamed from 'points' to 'percentage'.
"""

from django.db import migrations, models


# Divisors: test running_number -> max points (scale)
SCALE_BY_TEST_NUMBER = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """
    Convert existing test result points to percentages.

    For each TestResult with a non-null points value:
    - Look up the test's running_number via the registration
    - Divide points by the scale for that test number and multiply by 100
    - If the test number is unknown (outside 1-6), leave unconverted and warn
    - If the result converts to a value outside 0-100, store it anyway (no clamping)
    """
    TestResult = apps.get_model("courses", "TestResult")

    results_with_scores = TestResult.objects.filter(points__isnull=False).select_related(
        "test_registration__test"
    )

    for result in results_with_scores:
        test = result.test_registration.test
        test_number = test.running_number
        points = result.points

        if test_number not in SCALE_BY_TEST_NUMBER:
            print(
                f"WARNING: TestResult id={result.id} has test number {test_number}, "
                f"which has no known scale. Leaving value {points} unconverted."
            )
            # Store the points as-is since we don't know the scale
            result.percentage = float(points)
        else:
            divisor = SCALE_BY_TEST_NUMBER[test_number]
            percentage = (points / divisor) * 100.0
            result.percentage = percentage

            if percentage < 0 or percentage > 100:
                print(
                    f"WARNING: TestResult id={result.id} (test {test_number}) "
                    f"converts to {percentage}, which is outside 0-100. "
                    f"Stored without clamping as evidence of data-quality issue."
                )

    TestResult.objects.bulk_update(results_with_scores, ["percentage"])


def reverse_migration(apps, schema_editor):
    """Reverse is not supported - percentages cannot be losslessly converted back."""
    print("NOTE: Reversing the points-to-percentage migration is not supported.")


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Add the new percentage field (nullable initially)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(blank=True, null=True),
        ),
        # Run the data migration to populate percentages from points
        migrations.RunPython(convert_points_to_percentage, reverse_migration, elidable=True),
        # Remove the old points field
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
