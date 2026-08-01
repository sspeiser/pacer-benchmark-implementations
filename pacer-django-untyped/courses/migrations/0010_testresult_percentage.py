"""
Convert TestResult.points to a 0-100 percentage.

Test scores were historically recorded as raw points with the scale being
tribal knowledge (tests 1, 2, 4, 5 out of 60; tests 3 and 6 out of 30).
This migration reinterprets every existing non-null score as a percentage by
dividing by its test's scale and multiplying by 100. Results with no score stay
null. Results whose test number has no known scale, or that convert to a value
outside 0-100 (meaning the score was never on the scale it claimed), are left
unclamped and surfaced as printed warnings for review.
"""

from django.db import migrations, models

# Test position within its course (1-indexed) -> original scale divisor
SCALES = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    for result in TestResult.objects.select_related("test_registration__test").all():
        if result.points is None:
            # No score recorded - leave as-is.
            continue

        test_number = result.test_registration.test.running_number
        divisor = SCALES.get(test_number)
        if divisor is None:
            print(
                f"WARNING: TestResult {result.id} has points {result.points} but its "
                f"test number {test_number} has no known scale; leaving unconverted "
                "for manual review."
            )
            continue

        percentage = result.points / divisor * 100
        if percentage < 0 or percentage > 100:
            print(
                f"WARNING: TestResult {result.id} (test number {test_number}, "
                f"points {result.points}) converts to {percentage}, outside 0-100. "
                "Stored as-is for manual review."
            )
        result.points = percentage
        result.save()


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.AlterField(
            model_name="testresult",
            name="points",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.RunPython(convert_points_to_percentage),
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="percentage",
        ),
    ]
