"""
Convert TestResult.points to TestResult.percentage.

Test scores were historically recorded as unscaled integer points with the
maximum per test living only in tribal knowledge (tests 1, 2, 4, 5 out of 60;
tests 3 and 6 out of 30). This migration renames the field to ``percentage``
and converts every existing value via ``points / divisor * 100``.

Rows whose test number has no known scale (outside 1-6) are left unconverted
and surfaced for manual review. Rows whose converted value lands outside 0-100
are stored as computed (never clamped) and surfaced as well.
"""

from __future__ import annotations

from django.db import migrations, models

# Divisor per test's position within its course (1-indexed).
SCALES: dict[int, int] = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps: object, schema_editor: object) -> None:
    """Convert pre-existing raw points values to percentages."""
    TestResult = apps.get_model("courses", "TestResult")

    results = TestResult.objects.select_related("test_registration__test")
    for result in results:
        if result.percentage is None:
            continue

        test_number = result.test_registration.test.running_number
        divisor = SCALES.get(test_number)

        if divisor is None:
            print(
                "WARNING: TestResult {0} (test number {1}) has no known scale; "
                "left unconverted. Review manually.".format(result.id, test_number)
            )
            continue

        converted = result.percentage / divisor * 100
        if not 0 <= converted <= 100:
            print(
                "WARNING: TestResult {0} (test number {1}) converted to {2}, which "
                "is outside 0-100. Stored as computed; review manually.".format(
                    result.id, test_number, converted
                )
            )

        result.percentage = converted
        result.save(update_fields=["percentage"])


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
