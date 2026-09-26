"""Convert test result points to percentage values.

Every existing test result's points value is converted by dividing by the scale
for its test's sequence number, then multiplying by 100:

    | Test number | Divisor | Example: points → percentage |
    |---|---|---|
    | 1 | 60 | 45 → 75.0 |
    | 2 | 60 | 45 → 75.0 |
    | 3 | 30 | 24 → 80.0 |
    | 4 | 60 | 45 → 75.0 |
    | 5 | 60 | 45 → 75.0 |
    | 6 | 30 | 24 → 80.0 |

Results with null scores stay null.
Results whose test number falls outside 1-6 are left unconverted and warned about.
"""

from __future__ import annotations

from django.db import migrations, models

# Divisor mapping: test running_number -> max points for that test
DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(
    apps: type, schema_editor: object
) -> None:
    """Convert existing points to percentage values."""
    TestResult = apps.get_model("courses", "TestResult")
    TestRegistration = apps.get_model("courses", "TestRegistration")

    warnings: list[str] = []
    results_to_update: list[TestResult] = []

    # Get all test registrations with their test info for divisor lookup
    registration_test_map: dict[int, int] = {}
    for reg in TestRegistration.objects.all():
        registration_test_map[reg.id] = reg.test.running_number

    for result in TestResult.objects.filter(points__isnull=False):
        test_number = registration_test_map.get(result.test_registration_id)

        if test_number is None or test_number not in DIVISORS:
            # Test number outside 1-6, leave unconverted and warn
            warnings.append(
                f"TestResult id={result.id}: test_number={test_number} has no known "
                f"scale; leaving points unchanged."
            )
            # Store the raw points value so it's not lost
            result.percentage = float(result.points) if result.points is not None else None
        else:
            divisor = DIVISORS[test_number]
            percentage = result.points / divisor * 100.0
            result.percentage = percentage

            # Warn about out-of-range values (data quality issues)
            if percentage < 0 or percentage > 100:
                warnings.append(
                    f"TestResult id={result.id}: converted to {percentage}% (outside "
                    f"0-100 range); stored as-is for review."
                )

        results_to_update.append(result)

    # Save all changed results in bulk
    if results_to_update:
        fields = ["percentage"]
        TestResult.objects.bulk_update(results_to_update, fields)

    # Surface warnings
    if warnings:
        print("=" * 60)
        print("WARNING: Some test results could not be migrated normally:")
        for w in warnings:
            print(f"  - {w}")
        print("=" * 60)


def reverse_points_from_percentage(
    apps: type, schema_editor: object
) -> None:
    """Reverse conversion (for downgrade purposes)."""
    TestResult = apps.get_model("courses", "TestResult")

    updates: list[TestResult] = []
    for result in TestResult.objects.filter(percentage__isnull=False):
        # Look up test number
        try:
            test_number = result.test_registration.test.running_number
        except Exception:
            continue

        if test_number in DIVISORS:
            divisor = DIVISORS[test_number]
            points = round(result.percentage / 100.0 * divisor)
            updates.append(TestResult(pk=result.pk, points=points))

    if updates:
        TestResult.objects.bulk_update(updates, ["points"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Add the new percentage field as nullable (both fields coexist temporarily)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(blank=True, null=True),
        ),
        # Run data migration to convert points -> percentage
        migrations.RunPython(convert_points_to_percentage, reverse_code=reverse_points_from_percentage),
        # Remove the old points field
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
