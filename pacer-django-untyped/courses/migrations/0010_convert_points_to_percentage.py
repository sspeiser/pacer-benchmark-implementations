# Migration to convert test result scores from points to percentage.
#
# Existing points values are converted based on the test's running_number:
# Tests 1, 2, 4, 5 use divisor 60; tests 3, 6 use divisor 30.
# Tests with unknown numbers or out-of-range results are left unconverted.


import warnings

from django.db import migrations, models

TEST_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """
    Copy converted values from 'points' (int) to new 'percentage' (float) column.

    For each result with a non-null points value:
    - Look up the test's running_number via registration -> test relationship
    - Apply the formula: percentage = points / divisor * 100
    - If test number is not in our known map, skip (leave percentage null) and warn
    - If converted value is outside 0-100, still store it (do not clamp) but warn

    This migration is called after the 'percentage' column has been added.
    """
    TestResult = apps.get_model("courses", "TestResult")

    # Get all results that have non-null points values
    results_to_convert = TestResult.objects.filter(points__isnull=False).select_related(
        "test_registration__test"
    )

    converted_count = 0
    skipped_unknown_test = []
    skipped_out_of_range = []

    for result in results_to_convert:
        test_number = result.test_registration.test.running_number
        points = result.points

        if test_number not in TEST_DIVISORS:
            # Unknown test number - leave unconverted, warn
            message = (
                f"TestResult {result.id}: test has unknown running_number={test_number}. "
                f"Could not convert {points} pts."
            )
            warnings.warn(message, UserWarning, stacklevel=2)
            skipped_unknown_test.append(result.id)
            continue

        divisor = TEST_DIVISORS[test_number]
        percentage = points / divisor * 100.0

        if percentage < 0 or percentage > 100:
            # Out of range - still store but warn (do not clamp per spec)
            message = (
                f"TestResult {result.id}: converted value {percentage} is outside 0-100. "
                f"Points={points}, test_number={test_number}, divisor={divisor}. "
                "Data quality issue."
            )
            warnings.warn(message, UserWarning, stacklevel=2)
            skipped_out_of_range.append(result.id)

        result.percentage = percentage
        result.save(update_fields=["percentage"])
        converted_count += 1

    results_null = TestResult.objects.filter(points__isnull=True).count()

    print(f"\nConversion complete: {converted_count} results converted.")
    print(f"Skipped (points was null): {results_null} result(s).")
    if skipped_unknown_test:
        print(
            f"SKIPPED (unknown test number): {len(skipped_unknown_test)} "
            f"result(s) - IDs: {skipped_unknown_test}"
        )
    if skipped_out_of_range:
        print(
            f"WARNING (out-of-range values stored as-is): "
            f"{len(skipped_out_of_range)} result(s) - IDs: {skipped_out_of_range}"
        )


def reverse_copy_percentage_to_points(apps, schema_editor):
    """
    On rollback, copy percentage back to points (truncating float to int).
    This is lossy but acceptable for a rollback scenario.
    """
    TestResult = apps.get_model("courses", "TestResult")

    results_with_pct = TestResult.objects.filter(percentage__isnull=False)
    for result in results_with_pct:
        if result.percentage is not None and result.points is None:
            # Truncate float percentage back to int points (approximate reverse)
            result.points = int(result.percentage)
            result.save(update_fields=["points"])


class Migration(migrations.Migration):

    atomic = False

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Step 1: Add new 'percentage' column (nullable, so existing rows get NULL)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(blank=True, null=True),
        ),

        # Step 2: Convert data from points -> percentage using the divisor map
        migrations.RunPython(convert_points_to_percentage, reverse_code=reverse_copy_percentage_to_points),

        # Step 3: Remove old 'points' column
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
