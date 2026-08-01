"""
Convert test result scores from unscaled points to percentages.

Historical test results stored a bare integer ("points") whose scale depended
on the test's position within its course:

    test 1, 2, 4, 5  -> out of 60
    test 3, 6        -> out of 30

This migration renames the ``points`` field to ``percentage``, widens it to a
float (percentages may be fractional), and converts every existing value by
``points / scale * 100``.

A result with no score stays null. A result whose test number has no known
scale is left unconverted and surfaced via a printed warning. A converted value
that lands outside 0-100 indicates a data-quality problem, so it is stored
as computed (never clamped) and surfaced the same way.
"""

from __future__ import annotations

from django.db import migrations, models

# Scale (maximum points) per test's position within its course.
TEST_SCALES = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    results = (
        TestResult.objects.select_related("test_registration__test")
        .exclude(percentage__isnull=True)
        .order_by("id")
    )
    for result in results:
        # At this point the field is named ``percentage`` but still holds the
        # historical unscaled points value (the rename preserves the data).
        test_number = result.test_registration.test.running_number
        scale = TEST_SCALES.get(test_number)
        if scale is None:
            print(
                f"WARNING: TestResult id={result.id} (test number {test_number}) has "
                f"no known points scale; left unconverted for manual review."
            )
            continue
        converted = result.percentage / scale * 100
        result.percentage = converted
        result.save(update_fields=["percentage"])
        if converted < 0 or converted > 100:
            print(
                f"WARNING: TestResult id={result.id} (test number {test_number}) "
                f"converted to {converted}%, which is outside 0-100. Value stored "
                f"unclamped for manual review."
            )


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
            reverse_code=migrations.RunPython.noop,
        ),
    ]
