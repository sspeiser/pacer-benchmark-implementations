# Convert test-result points to percentage (0-100).

from __future__ import annotations

from django.db import migrations, models


# Divisor for each test's running_number (1-based position within its course).
# Tests 1, 2, 4, 5 are graded out of 60; tests 3 and 6 out of 30.
DIVISOR_MAP = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """
    Convert existing TestResult points values to percentage (0-100).

    The conversion uses the test's running_number to look up the divisor.
    Results with null scores stay null.
    Results whose test number is outside 1-6 are left unconverted (percentage=None)
    and a warning is printed.
    Results that convert to a value outside 0-100 are stored as-is (not clamped).
    """
    TestResult = apps.get_model("courses", "TestResult")

    results = TestResult.objects.filter(points__isnull=False).select_related(
        "test_registration__test"
    )

    warning_lines: list[str] = []

    for result in results:
        old_points = result.points
        if old_points is None:
            continue

        test = result.test_registration.test
        running_number = test.running_number

        divisor = DIVISOR_MAP.get(running_number)
        if divisor is None:
            # Test number outside 1-6 — no known scale; skip conversion.
            warning_lines.append(
                f"TestResult id={result.id}: test running_number={running_number} "
                f"has no known divisor — left unconverted (points was {old_points})."
            )
            continue

        percentage_value = old_points / divisor * 100

        if not (0 <= percentage_value <= 100):
            # Score outside expected range — surface it.
            warning_lines.append(
                f"TestResult id={result.id}: points={old_points} for test "
                f"running_number={running_number} converts to {percentage_value}% "
                f"(outside 0-100) — stored as-is."
            )

        result.percentage = percentage_value
        result.save(update_fields=["percentage"])

    if warning_lines:
        print("WARNING: Some test results could not be cleanly converted:")
        for line in warning_lines:
            print(f"  {line}")


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Step 1: Add the new percentage field (nullable so existing rows are valid).
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(blank=True, null=True),
        ),
        # Step 2: Convert existing points values to percentage.
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_code=migrations.RunPython.noop,
        ),
        # Step 3: Remove the old points field.
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
