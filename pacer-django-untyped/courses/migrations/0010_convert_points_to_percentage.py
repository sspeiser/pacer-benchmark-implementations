"""
Migration to convert test result scores from points (integer) to percentage (float 0-100).

Existing points values are converted using the scale for each test's sequence number:
- Tests 1, 2, 4, 5: divisor 60
- Tests 3, 6: divisor 30
Null scores remain null.
Tests outside 1-6 range (unidentifiable tests) are left unconverted with a warning printed during migration.

This migration is idempotent and works against both empty and populated databases.
"""

from django.db import migrations, models


# Mapping from test sequence number to max points for that test
SCALE = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points(apps, schema_editor):
    """Convert existing points to percentage values."""
    TestResult = apps.get_model("courses", "TestResult")
    TestRegistration = apps.get_model("courses", "TestRegistration")
    Test = apps.get_model("courses", "Test")

    # Check if this migration already ran (percentage field has data, points is gone)
    if not hasattr(TestResult, "points"):
        print("Migration 0010: Already converted. Skipping.")
        return

    # Get all results with non-null points
    results = list(
        TestResult.objects.filter(points__isnull=False).values("id", "points")
    )

    if not results:
        print("Migration 0010: No scores to convert.")
        return

    # Build mapping of registration_id -> test_running_number
    reg_tests = {}
    for reg in TestRegistration.objects.all():
        try:
            test = Test.objects.get(pk=reg.test_id)
            reg_tests[reg.id] = test.running_number
        except Test.DoesNotExist:
            pass

    converted = 0
    unconvertable_ids = []
    out_of_range_ids = []

    for row in results:
        result_id = row["id"]
        points = row["points"]

        # Find the registration and determine test sequence number
        try:
            reg = TestRegistration.objects.get(result__pk=result_id)
        except TestRegistration.DoesNotExist:
            continue

        test_num = reg_tests.get(reg.id)

        if test_num is None or test_num not in SCALE:
            unconvertable_ids.append(result_id)
            print(
                f"Migration 0010 WARNING: Result {result_id} is on an unknown "
                f"test (sequence #{test_num}). Not converted."
            )
            continue

        percentage = (points / SCALE[test_num]) * 100.0

        # Convert out-of-range values anyway so they surface for review,
        # just warn about them
        if percentage < 0 or percentage > 100:
            out_of_range_ids.append(result_id)
            print(
                f"Migration 0010 WARNING: Result {result_id} converts to "
                f"{percentage:.1f}% (outside 0-100) from {points} points on "
                f"test #{test_num} (scale {SCALE[test_num]}). Stored as-is for review."
            )

        # Write converted value into the new percentage column
        TestResult.objects.filter(pk=result_id).update(percentage=percentage)
        converted += 1

    print(f"Migration 0010: Converted {converted}/{len(results)} results.")
    if unconvertable_ids:
        print(
            f"Migration 0010: Results left unconverted (unknown test scale): "
            f"{unconvertable_ids}"
        )
    if out_of_range_ids:
        print(
            f"Migration 0010: Out-of-range scores stored as-is for review: "
            f"{out_of_range_ids}"
        )


def reverse_convert(apps, schema_editor):
    """Reverse migration: percentage back to points."""
    TestResult = apps.get_model("courses", "TestResult")
    TestRegistration = apps.get_model("courses", "TestRegistration")
    Test = apps.get_model("courses", "Test")

    if not hasattr(TestResult, "percentage"):
        return

    results = list(
        TestResult.objects.filter(percentage__isnull=False).values("id", "percentage")
    )

    reg_tests = {}
    for reg in TestRegistration.objects.all():
        try:
            test = Test.objects.get(pk=reg.test_id)
            reg_tests[reg.id] = test.running_number
        except Test.DoesNotExist:
            pass

    for row in results:
        result_id = row["id"]
        percentage = row["percentage"]

        try:
            reg = TestRegistration.objects.get(result__pk=result_id)
        except TestRegistration.DoesNotExist:
            continue

        test_num = reg_tests.get(reg.id)
        if test_num is None or test_num not in SCALE:
            continue

        points = round(percentage / 100 * SCALE[test_num])
        TestResult.objects.filter(pk=result_id).update(points=points)


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Add new nullable percentage column alongside existing points
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(null=True, blank=True),
        ),
        # Run data migration
        migrations.RunPython(convert_points, reverse_code=reverse_convert),
        # Remove old points column
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
