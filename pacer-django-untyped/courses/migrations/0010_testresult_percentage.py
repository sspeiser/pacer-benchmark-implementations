"""
Convert TestResult scores from unscaled points to percentages.

Previously scores were stored as raw points on a per-test scale that was
tribal knowledge (tests 1, 2, 4, 5 out of 60; tests 3, 6 out of 30). This
migration renames the field to ``percentage``, makes it fractional, and
converts every existing score by dividing by its test's scale and
multiplying by 100.

Rows whose test number has no known scale are left unconverted, and rows
that convert to a value outside 0-100 are stored as-is (not clamped) — both
cases are surfaced with a printed warning so they can be reviewed by hand.
"""

from django.db import migrations, models

# Test sequence number (within its course) -> points scale that was in use
TEST_SCALES = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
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
                "WARNING: TestResult id=%s (test %s, score=%s) has no known "
                "points scale; left unconverted for manual review"
                % (result.id, test_number, result.percentage)
            )
            continue

        percentage = result.percentage / divisor * 100
        if percentage < 0 or percentage > 100:
            print(
                "WARNING: TestResult id=%s (test %s, points=%s) converts to "
                "%s, outside 0-100; stored as-is for manual review"
                % (result.id, test_number, result.percentage, percentage)
            )

        TestResult.objects.filter(pk=result.pk).update(percentage=percentage)


def noop(apps, schema_editor):
    pass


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
            field=models.FloatField(
                blank=True,
                help_text="Score as a percentage (0-100)",
                null=True,
            ),
        ),
        migrations.RunPython(convert_points_to_percentage, noop),
    ]
