# Generated migration: points → score (percentage)

from __future__ import annotations

from django.db import migrations, models


# Divisor table: test running_number -> max points on original scale
DIVISOR_TABLE = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """
    One-time historical migration: convert existing TestResult points to percentages.

    - Null scores stay null.
    - Test numbers outside 1-6 are left unconverted with a warning.
    - Values that convert outside 0-100 are stored as-is with a warning (no clamping).
    """
    # Import models from the migration's app registry (not the live models)
    TestResult = apps.get_model("courses", "TestResult")

    count_converted = 0
    count_null = 0
    count_unknown_test = 0
    count_out_of_range = 0

    for result in TestResult.objects.all():
        # Skip null scores — nothing to convert
        if result.points is None:
            count_null += 1
            continue

        # Look up the test's running_number to find the divisor
        try:
            test_number = result.test_registration.test.running_number
        except Exception:
            # Orphaned registration or missing test — skip with warning
            print(
                f"WARNING: TestResult id={result.id} has no valid test reference. "
                f"Leaving unconverted (points={result.points})."
            )
            count_unknown_test += 1
            continue

        if test_number not in DIVISOR_TABLE:
            # Unknown scale — leave as-is and warn
            print(
                f"WARNING: TestResult id={result.id} belongs to test #{test_number}, "
                f"which has no known divisor. Leaving unconverted (points={result.points})."
            )
            count_unknown_test += 1
            continue

        divisor = DIVISOR_TABLE[test_number]
        percentage = result.points / divisor * 100

        # Check if converted value is outside valid range — warn but do NOT clamp
        if percentage < 0 or percentage > 100:
            print(
                f"WARNING: TestResult id={result.id} converts to {percentage}% "
                f"(points={result.points}, test #{test_number}, divisor={divisor}). "
                f"Value outside 0-100 — stored as-is (possible data-quality issue)."
            )
            count_out_of_range += 1

        result.score = percentage
        result.save(update_fields=["score"])
        count_converted += 1

    print(
        f"Migration summary: {count_converted} converted, "
        f"{count_null} null (skipped), "
        f"{count_unknown_test} unknown test number (skipped), "
        f"{count_out_of_range} out-of-range values (stored as-is)."
    )


def reverse_convert(apps, schema_editor):
    """Reverse is not supported — the original points are lost after conversion."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Add new `score` field (nullable so existing rows are valid)
        migrations.AddField(
            model_name="testresult",
            name="score",
            field=models.FloatField(null=True, blank=True),
        ),
        # Run data migration to convert points → percentage
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_code=migrations.RunPython.noop,
        ),
        # Remove old `points` field
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
