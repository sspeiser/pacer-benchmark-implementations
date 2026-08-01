"""
Convert TestResult.points (raw points) to a 0-100 percentage.

Existing results were graded against per-test scales that lived outside the
database:
- Tests 1, 2, 4, 5 were graded out of 60 points
- Tests 3, 6 were graded out of 30 points

Each existing result is converted by dividing by its test's scale and
multiplying by 100. Results without a recorded score stay null. Results whose
test number has no known scale are left unconverted (null) and reported for
manual review. Results whose converted value falls outside 0-100 are stored as
computed and reported: the score was never on the scale it claims, and clamping
would destroy the evidence.
"""

from django.db import migrations, models

# Scale (divisor) for each test position within its course.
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
        "test_registration__test", "test_registration__user"
    ).iterator()

    for result in results:
        if result.points is None:
            continue

        test_number = result.test_registration.test.running_number
        divisor = TEST_SCALES.get(test_number)

        if divisor is None:
            print(
                "TestResult %s (%s): %s points on test number %s has no known "
                "scale; left unconverted for manual review."
                % (
                    result.pk,
                    result.test_registration.user.username,
                    result.points,
                    test_number,
                )
            )
            continue

        percentage = result.points / divisor * 100
        result.percentage = percentage
        result.save(update_fields=["percentage"])

        if percentage < 0 or percentage > 100:
            print(
                "TestResult %s (%s): %s points on test number %s converts to "
                "%s, outside 0-100; stored as-is for manual review."
                % (
                    result.pk,
                    result.test_registration.user.username,
                    result.points,
                    test_number,
                    percentage,
                )
            )


class Migration(migrations.Migration):
    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.RunPython(
            convert_points_to_percentage, migrations.RunPython.noop
        ),
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
