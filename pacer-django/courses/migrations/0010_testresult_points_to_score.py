from decimal import Decimal

import django.core.validators
from django.db import migrations, models

# Points scale for each test's sequential position within its course.
# Tests 1, 2, 4, 5 were graded out of 60; tests 3, 6 out of 30.
TEST_NUMBER_SCALES = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_score(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    results = TestResult.objects.select_related("test_registration__test")

    for result in results:
        if result.points is None:
            continue

        test_number = result.test_registration.test.running_number
        divisor = TEST_NUMBER_SCALES.get(test_number)

        if divisor is None:
            print(
                f"WARNING: TestResult id={result.id} belongs to test number "
                f"{test_number}, which has no known points scale. Left "
                f"unconverted (points value {result.points} carried over as-is) "
                f"for manual review."
            )
            result.score = Decimal(result.points)
            result.save(update_fields=["score"])
            continue

        percentage = (Decimal(result.points) / Decimal(divisor)) * 100

        if percentage < 0 or percentage > 100:
            print(
                f"WARNING: TestResult id={result.id} converts to {percentage}%, "
                f"outside the expected 0-100 range. Storing the computed value "
                f"as-is for manual review."
            )

        result.score = percentage
        result.save(update_fields=["score"])


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.AddField(
            model_name="testresult",
            name="score",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                help_text="Score as a percentage (0-100)",
                max_digits=6,
                null=True,
                validators=[
                    django.core.validators.MinValueValidator(0),
                    django.core.validators.MaxValueValidator(100),
                ],
            ),
        ),
        migrations.RunPython(convert_points_to_score, noop_reverse),
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
