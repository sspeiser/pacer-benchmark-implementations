# Migration: Convert test score from points to percentage.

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
    Convert existing raw points to percentages based on each test's running_number.

    Divisor table:
        Tests 1, 2, 4, 5 -> divisor 60
        Tests 3, 6       -> divisor 30
        Outside 1-6      -> leave unconverted, print warning

    Already-null scores stay null. Out-of-range results are surfaced, not clamped.
    """
    TestResult = apps.get_model("courses", "TestResult")
    TestRegistration = apps.get_model("courses", "TestRegistration")
    Test = apps.get_model("courses", "Test")

    # Collect all registrations with their test running_numbers in one pass
    results = list(
        TestResult.objects.select_related(
            "test_registration__test"
        )
    )

    converted = 0
    skipped_null = 0
    warnings_out_of_range_test = []
    warnings_out_of_range_value = []

    for result in results:
        old_points = result.points

        if old_points is None:
            skipped_null += 1
            continue

        test_number = result.test_registration.test.running_number
        divisor = TEST_DIVISORS.get(test_number)

        if divisor is None:
            # Unknown test number — cannot convert
            warnings_out_of_range_test.append(
                f"TestResult id={result.id}: test running_number={test_number} "
                f"(no known scale), points={old_points} — NOT CONVERTED"
            )
            # Still store as-is so data is preserved
            result.score_percentage = float(old_points)
            result.save(update_fields=["score_percentage"])
            continue

        percentage = (old_points / divisor) * 100.0

        if not (0 <= percentage <= 100):
            warnings_out_of_range_value.append(
                f"TestResult id={result.id}: test #{test_number}, "
                f"points={old_points} -> {percentage}% — OUT OF RANGE, stored as-is"
            )

        result.score_percentage = percentage
        result.save(update_fields=["score_percentage"])
        converted += 1

    print(f"[migration] Converted {converted} test results")
    print(f"[migration] Skipped {skipped_null} null scores")
    if warnings_out_of_range_test:
        for w in warnings_out_of_range_test:
            print(f"[migration] WARNING (unknown scale): {w}")
    if warnings_out_of_range_value:
        for w in warnings_out_of_range_value:
            print(f"[migration] WARNING (out of range): {w}")


def reverse_convert(apps, schema_editor):
    """
    Reverse: convert percentage back to approximate integer points.

    This is best-effort — fractional precision may be lost.
    """
    TestResult = apps.get_model("courses", "TestResult")

    results = list(
        TestResult.objects.select_related(
            "test_registration__test"
        )
    )

    for result in results:
        pct = result.score_percentage
        if pct is None:
            continue
        test_number = result.test_registration.test.running_number
        divisor = TEST_DIVISORS.get(test_number)
        if divisor is not None:
            result.points = int(round(pct / 100 * divisor))
        else:
            result.points = int(round(pct))
        result.save(update_fields=["points"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Step 1: Add the new score_percentage column (nullable, so no data needed)
        migrations.AddField(
            model_name="testresult",
            name="score_percentage",
            field=models.FloatField(blank=True, null=True),
        ),
        # Step 2: Convert existing points data into percentage
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_code=reverse_convert,
        ),
        # Step 3: Remove the old points column
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
