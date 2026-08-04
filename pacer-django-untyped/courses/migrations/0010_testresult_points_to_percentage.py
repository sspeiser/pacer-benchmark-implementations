"""
Migration: convert TestResult.points (raw integer) to percentage (0-100 float).

One-time data conversion uses the per-test scale:
    tests 1, 2, 4, 5 -> divisor 60
    tests 3, 6       -> divisor 30
Results whose test number is outside 1-6 or that convert to a value outside
0-100 are left unconverted (not clamped) and surfaced in a printed warning.
"""

from django.db import migrations, models

TEST_SCALES = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """
    Convert existing integer points to percentage (0-100).

    Reads the test's running_number via registration → test relationship.
    Uses divisor map for known test numbers (1-6).
    Unknown test numbers: unconverted and surfaced.
    Out-of-range conversions: stored as-is and surfaced (never clamped).
    Null scores stay null.
    """
    TestResult = apps.get_model("courses", "TestResult")

    # Get all results that have a non-null points value
    results = TestResult.objects.exclude(points__isnull=True)

    warning_lines = []
    converted = 0

    for result in results:
        reg = result.test_registration
        test = reg.test
        test_number = test.running_number

        divisor = TEST_SCALES.get(test_number)
        if divisor is None:
            # Unknown scale — cannot convert, surface the row
            warning_lines.append(
                f"Unconverted (unknown scale): TestResult id={result.id}, "
                f"test_number={test_number}, raw_points={result.points}"
            )
            continue

        percentage = result.points / divisor * 100

        if percentage < 0 or percentage > 100:
            # Out-of-range after conversion — genuine data quality problem.
            # Store the value as-is (do NOT clamp) and surface it.
            warning_lines.append(
                f"Out of range (not clamped): TestResult id={result.id}, "
                f"test_number={test_number}, raw_points={result.points}, "
                f"computed_percentage={percentage}"
            )

        result.percentage = percentage
        result.save(update_fields=["percentage"])
        converted += 1

    # Print warnings if any
    if warning_lines:
        print("===== TestResult conversion warnings =====")
        for line in warning_lines:
            print(line)
        print(f"Converted {converted} of {results.count()} results with non-null scores.")
    else:
        print(f"Successfully converted all {results.count()} test results from points to percentage.")


def reverse_convert(apps, schema_editor):
    """
    Reverse is not implemented because this migration renames the field.
    If a revert is needed, it must be handled manually.
    """
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # First rename the column (add new, then remove old)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(
                blank=True,
                help_text="Score as a percentage (0-100)",
                null=True,
            ),
        ),
        # Data migration: convert existing points to percentage
        migrations.RunPython(convert_points_to_percentage, reverse_code=reverse_convert),
        # Remove the old field
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
