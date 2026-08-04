"""
Migrate TestResult from integer 'points' to DecimalField 'percentage'.

Conversion divides by the known scale for each test's running_number:
  tests 1,2,4,5 → div 60;  tests 3,6 → div 30.
Null scores stay null. Out-of-range test numbers and out-of-bound
converted values are left unconverted (stored as-is) with a warning.
"""

import decimal

from django.db import migrations, models

# Known scales: running_number → divisor
POINT_SCALES = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps, schema_editor):
    """One-shot data migration: integer points → percentage (0-100)."""
    TestResult = apps.get_model("courses", "TestResult")

    # Build a lookup from test_id → running_number in one query per course.
    # We need test.running_number to find the divisor.
    Test = apps.get_model("courses", "Test")
    TestRegistration = apps.get_model("courses", "TestRegistration")

    all_tests = {t.id: t.running_number for t in Test.objects.all()}

    results_to_update = []
    warned_ids = set()

    for result in TestResult.objects.all():
        old_points = result.points
        if old_points is None:
            # Null stays null
            results_to_update.append(
                (result.pk, None),
            )
            continue

        # Find the test for this result via its registration
        reg_id = result.test_registration_id
        # Get the registration to find the test id
        try:
            reg = TestRegistration.objects.get(pk=reg_id)
            test_number = all_tests.get(reg.test_id)
        except (TestRegistration.DoesNotExist, AttributeError):
            # Orphaned registration — leave unconverted with warning
            print(
                f"WARNING: TestResult {result.pk} references non-existent "
                f"registration {reg_id}. Left unconverted."
            )
            warned_ids.add(result.pk)
            results_to_update.append((result.pk, decimal.Decimal(old_points)))
            continue

        if test_number is None or test_number not in POINT_SCALES:
            # Unknown scale — do NOT guess
            print(
                f"WARNING: TestResult {result.pk} for test #{test_number} "
                f"— no known scale. Left unconverted (raw value {old_points})."
            )
            warned_ids.add(result.pk)
            results_to_update.append((result.pk, decimal.Decimal(old_points)))
            continue

        divisor = POINT_SCALES[test_number]
        pct_value = decimal.Decimal(old_points) / decimal.Decimal(divisor) * 100

        if pct_value < 0 or pct_value > 100:
            print(
                f"WARNING: TestResult {result.pk}: points={old_points} on "
                f"test #{test_number} (scale {divisor}) → {pct_value}%. "
                f"Out of 0-100 range, stored as-is for review."
            )
            warned_ids.add(result.pk)

        results_to_update.append((result.pk, pct_value))

    # Bulk update
    for pk, pct in results_to_update:
        TestResult.objects.filter(pk=pk).update(percentage=pct)


def reverse_convert(apps, schema_editor):
    """Best-effort reverse — not expected to be used."""
    # No safe reverse; percentage was scaled differently per test.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # 1) Add the new DecimalField (nullable so no row-level conversion yet)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                max_digits=5,
                null=True,
            ),
        ),
        # 2) Data migration: points → percentage per known scale
        migrations.RunPython(convert_points_to_percentage, reverse_convert),
        # 3) Drop the old integer column
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
