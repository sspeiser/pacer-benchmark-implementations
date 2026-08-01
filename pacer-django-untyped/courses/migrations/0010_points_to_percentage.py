"""
Migrate TestResult.points (IntegerField) to TestResult.percentage (FloatField).

Converts existing integer points to percentage values using per-test divisors:
  Tests 1, 2, 4, 5 are scaled out of 60.
  Tests 3, 6 are scaled out of 30.
Results with no score stay null.
Results on unmapped test numbers (outside 1-6) or that produce values outside
0-100 are left unconverted and printed as warnings.
"""

from decimal import Decimal, InvalidOperation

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
    """Convert existing points values to percentage."""
    TestResult = apps.get_model("courses", "TestResult")
    Test = apps.get_model("courses", "Test")

    # Collect all results that have a non-null points value
    results = TestResult.objects.filter(points__isnull=False).select_related(
        "test_registration__test"
    )

    converted_count = 0
    warning_list = []

    for result in results:
        test_number = result.test_registration.test.running_number
        divisor = TEST_DIVISORS.get(test_number)

        if divisor is None:
            # Test number outside 1-6 — no known scale
            warning_list.append(
                f"TestResult id={result.id} (test #{test_number}): "
                f"unknown scale — left unconverted (points={result.points})"
            )
            continue

        old_points = result.points
        new_percentage = float(old_points) / divisor * 100.0

        if new_percentage < 0 or new_percentage > 100:
            # Data quality issue — do not clamp, surface it
            warning_list.append(
                f"TestResult id={result.id} (test #{test_number}): "
                f"converted value {new_percentage} is outside 0-100 "
                f"(points={old_points}, divisor={divisor}) — stored as-is"
            )

        result.percentage = new_percentage
        result.save(update_fields=["percentage"])
        converted_count += 1

    if warning_list:
        print(f"\n[Migration 0010] {len(warning_list)} result(s) flagged:")
        for w in warning_list:
            print(f"  - {w}")
    print(f"[Migration 0010] Converted {converted_count} result(s).")


def reverse_convert_percentage_to_points(apps, schema_editor):
    """Best-effort reverse — convert percentage back to approximate points."""
    TestResult = apps.get_model("courses", "TestResult")
    Test = apps.get_model("courses", "Test")

    results = TestResult.objects.filter(percentage__isnull=False).select_related(
        "test_registration__test"
    )

    for result in results:
        if result.percentage is None:
            continue
        test_number = result.test_registration.test.running_number
        divisor = TEST_DIVISORS.get(test_number)
        if divisor is not None:
            result.points = int(round(result.percentage * divisor / 100.0))
            result.save(update_fields=["points"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Step 1: Add new percentage field (nullable, so no DB error)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(blank=True, null=True),
        ),
        # Step 2: Convert data while BOTH fields exist
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_code=reverse_convert_percentage_to_points,
        ),
        # Step 3: Remove old points field
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
