"""
Convert TestResult.points to a 0-100 percentage.

The score column is renamed from ``points`` to ``percentage`` and widened to a
float so fractional percentages (e.g. 71.67) can be stored. Existing rows are
converted in a one-time data migration: the old points value is divided by the
scale of its test (reached via the result's registration -> test relationship)
and multiplied by 100.

Test scales (by the test's running_number within its course):
    1, 2, 4, 5 -> 60 points
    3, 6       -> 30 points

Rows with no recorded score stay null. Test numbers outside 1-6 have no known
scale and are left unconverted. A conversion landing outside 0-100 means the
score was never on the scale it claims; it is stored as computed (never
clamped) and both situations are surfaced as printed warnings for hand review.
"""

from __future__ import annotations

from django.db import migrations, models

TEST_SCALES = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps, schema_editor) -> None:
    """Convert stored points values to percentages for all existing results."""
    TestResult = apps.get_model("courses", "TestResult")
    warnings: list[str] = []

    results = list(
        TestResult.objects.select_related("test_registration__test").all()
    )
    for result in results:
        if result.percentage is None:
            continue

        test_number = result.test_registration.test.running_number
        divisor = TEST_SCALES.get(test_number)
        if divisor is None:
            warnings.append(
                f"TestResult {result.id} (test number {test_number}): no known "
                f"scale, left unconverted ({result.percentage} points)"
            )
            continue

        percentage = result.percentage / divisor * 100
        if not (0 <= percentage <= 100):
            warnings.append(
                f"TestResult {result.id} (test number {test_number}): "
                f"{result.percentage} points converts to {percentage}%, "
                "outside 0-100; stored as computed for review"
            )
        result.percentage = percentage
        result.save(update_fields=["percentage"])

    for warning in warnings:
        print("WARNING:", warning)


class Migration(migrations.Migration):
    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="percentage",
        ),
        migrations.AlterField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.RunPython(
            convert_points_to_percentage,
            migrations.RunPython.noop,
        ),
    ]
