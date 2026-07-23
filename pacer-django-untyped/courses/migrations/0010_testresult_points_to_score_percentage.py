import django.core.validators
from django.db import migrations, models

# Historical per-test point scales, keyed by the test's running number.
TEST_DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def points_to_percentage(apps, schema_editor):
    """
    Convert every existing test result's raw points value into a 0-100
    percentage, dividing by the historical scale for its test's running number.

    Rows whose running number has no known scale, or whose converted value falls
    outside 0-100, are left unconverted and reported for review by hand.
    """
    TestResult = apps.get_model("courses", "TestResult")

    results = TestResult.objects.select_related(
        "test_registration__test"
    ).all()

    unknown_scale = []
    out_of_range = []

    for result in results:
        if result.score is None:
            continue

        running_number = result.test_registration.test.running_number
        divisor = TEST_DIVISORS.get(running_number)

        if divisor is None:
            unknown_scale.append((result.pk, running_number, result.score))
            continue

        percentage = result.score / divisor * 100

        if percentage < 0 or percentage > 100:
            out_of_range.append((result.pk, running_number, result.score, percentage))

        result.score = percentage
        result.save(update_fields=["score"])

    for pk, running_number, points in unknown_scale:
        print(
            f"WARNING: TestResult(pk={pk}) has test running_number={running_number}, "
            f"which has no known scale. Points value {points} left unconverted; "
            f"review by hand."
        )
    for pk, running_number, points, percentage in out_of_range:
        print(
            f"WARNING: TestResult(pk={pk}) on test running_number={running_number} "
            f"converts to {percentage} (from points {points}), which is outside "
            f"0-100. Stored unclamped; review by hand."
        )


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="score",
        ),
        migrations.AlterField(
            model_name="testresult",
            name="score",
            field=models.FloatField(
                blank=True,
                help_text="Score as a percentage (0-100)",
                null=True,
                validators=[
                    django.core.validators.MinValueValidator(0),
                    django.core.validators.MaxValueValidator(100),
                ],
            ),
        ),
        migrations.RunPython(points_to_percentage, migrations.RunPython.noop),
    ]
