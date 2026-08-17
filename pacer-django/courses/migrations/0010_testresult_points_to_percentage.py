"""
Convert historical test result points to percentages.

Every existing TestResult.points value is divided by the scale for its test's
running number and multiplied by 100. Results without a score stay null.
Rows whose test number has no known scale are left unconverted and reported;
rows that convert to a value outside 0-100 are stored as computed (not
clamped) and reported, so the data problem stays visible for review.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import migrations, models

if TYPE_CHECKING:
    from django.db.migrations.state import StateApps

# Known grading scale per test position within a course.
SCALE_BY_TEST_NUMBER = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps: StateApps, schema_editor: object) -> None:
    test_result = apps.get_model("courses", "TestResult")
    results = test_result.objects.select_related("test_registration__test")

    unconverted: list[int] = []
    out_of_range: list[int] = []

    for result in results.iterator():
        points = result.points
        if points is None:
            continue

        test_number = result.test_registration.test.running_number
        divisor = SCALE_BY_TEST_NUMBER.get(test_number)

        if divisor is None:
            # No known scale for this test number: leave the value unconverted.
            result.percentage = float(points)
            unconverted.append(result.pk)
            result.save(update_fields=["percentage"])
            continue

        percentage = points / divisor * 100
        result.percentage = percentage
        if not 0 <= percentage <= 100:
            out_of_range.append(result.pk)
        result.save(update_fields=["percentage"])

    if unconverted:
        print(
            "WARNING: test result rows left unconverted (unknown test scale), "
            f"please review manually: ids={sorted(unconverted)}"
        )
    if out_of_range:
        print(
            "WARNING: test result rows converted to a value outside 0-100 "
            "(stored as computed, please review manually): ids="
            f"{sorted(out_of_range)}"
        )


class Migration(migrations.Migration):
    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(blank=True, help_text="Score as a percentage between 0 and 100", null=True),
        ),
        migrations.RunPython(
            convert_points_to_percentage, migrations.RunPython.noop
        ),
        migrations.RemoveField(model_name="testresult", name="points"),
    ]
