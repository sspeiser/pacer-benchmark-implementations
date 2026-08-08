"""
Convert TestResult points to a 0-100 percentage.

Historically test results were stored as raw points whose scale depended on
the test's position within the course (tests 1, 2, 4 and 5 out of 60; tests
3 and 6 out of 30). This migration renames the field to reflect the new
semantics and converts every existing score to a percentage using the
per-test scale.

Results without a recorded score stay null. Results whose test number has no
known scale are left unconverted, and results that convert to a value outside
0-100 are stored as computed and surfaced via a warning — never clamped.
"""

from __future__ import annotations

from django.db import migrations, models

# Scale each test was graded out of, keyed by the test's position (running
# number) within its course.
TEST_SCALES = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """Convert existing raw points to percentages using the per-test scale."""
    TestResult = apps.get_model("courses", "TestResult")
    results = TestResult.objects.select_related(
        "test_registration__test"
    ).iterator()
    for result in results:
        if result.percentage is None:
            continue
        test_number = result.test_registration.test.running_number
        divisor = TEST_SCALES.get(test_number)
        if divisor is None:
            print(
                f"WARNING: TestResult {result.pk} belongs to test number "
                f"{test_number}, which has no known scale; it was left "
                "unconverted for manual review."
            )
            continue
        percentage = round(result.percentage / divisor * 100, 2)
        result.percentage = percentage
        result.save(update_fields=["percentage"])
        if percentage < 0 or percentage > 100:
            print(
                f"WARNING: TestResult {result.pk} converted to {percentage}%, "
                "which is outside 0-100; the original score was not on the "
                "scale it claimed. The converted value was stored as-is for "
                "manual review."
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
