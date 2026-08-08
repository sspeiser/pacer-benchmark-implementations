"""
Convert TestResult scores from raw points to percentages.

Historically scores were recorded as bare points with an implicit per-test
scale (tests 1, 2, 4, 5 out of 60; tests 3, 6 out of 30). This migration
converts existing rows to a 0-100 percentage and renames the field.

Rows whose test number has no known scale, or whose converted value falls
outside 0-100, are surfaced with a warning instead of being guessed or
clamped: they indicate data that was never on the claimed scale.
"""

from django.db import migrations, models

# Scale (points) for each test's position within its course.
TEST_SCALES = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    results = TestResult.objects.select_related("test_registration__test").iterator()

    for result in results:
        if result.points is None:
            continue

        test_number = result.test_registration.test.running_number
        divisor = TEST_SCALES.get(test_number)

        if divisor is None:
            print(
                f"WARNING: TestResult {result.id} (user "
                f"{result.test_registration.user_id}, test number {test_number}) "
                "has no known scale; left unconverted for manual review."
            )
            continue

        percentage = result.points / divisor * 100
        if not 0 <= percentage <= 100:
            print(
                f"WARNING: TestResult {result.id} (user "
                f"{result.test_registration.user_id}, test number {test_number}) "
                f"converts to {percentage}% from {result.points} points, "
                "outside 0-100; stored as-is for manual review."
            )

        result.points = percentage
        result.save(update_fields=["points"])


def reverse_noop(apps, schema_editor):
    # The conversion is one-time; rolling back keeps the converted data.
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.AlterField(
            model_name="testresult",
            name="points",
            field=models.FloatField(
                blank=True,
                null=True,
                help_text="Score as a percentage (0-100)",
            ),
        ),
        migrations.RunPython(convert_points_to_percentage, reverse_noop),
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="percentage",
        ),
    ]
