"""
Rename TestResult.points to percentage (FloatField) and convert existing data.
"""

from django.db import migrations, models


# Divisor map: test running_number -> scale maximum
SCALE_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """Convert existing integer points to percentage (0-100) based on test number."""
    TestResult = apps.get_model("courses", "TestResult")
    Test = apps.get_model("courses", "Test")

    results = TestResult.objects.filter(points__isnull=False).select_related(
        "test_registration__test"
    )

    converted_count = 0
    warning_rows = []

    for result in results:
        test_number = result.test_registration.test.running_number
        divisor = SCALE_DIVISORS.get(test_number)

        if divisor is None:
            # Unknown test number — cannot convert; leave unconverted
            result.percentage = result.points
            warning_rows.append(
                f"TestResult id={result.id}: test running_number={test_number} "
                f"has no known scale (points={result.points})"
            )
            continue

        new_value = result.points / divisor * 100
        result.percentage = new_value

        if new_value < 0 or new_value > 100:
            warning_rows.append(
                f"TestResult id={result.id}: converted value {new_value} is "
                f"outside 0-100 (points={result.points}, test #{test_number}, divisor={divisor})"
        )

        converted_count += 1

    # Bulk update all results
    TestResult.objects.bulk_update(results, ["percentage"])

    if warning_rows:
        print("WARNING: The following test results could not be reliably converted:")
        for w in warning_rows:
            print(f"  - {w}")
    print(f"Converted {converted_count} test result(s).")


def reverse_convert(apps, schema_editor):
    """Reverse is not supported — data would be lost."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Add new percentage column (nullable so it coexists)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(blank=True, null=True),
            preserve_default=False,
        ),
        # Run data migration to populate percentage from points
        migrations.RunPython(convert_points_to_percentage, reverse_convert),
        # Remove old points column
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
