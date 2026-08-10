from __future__ import annotations

import django.core.validators
from django.db import migrations, models

# Historical grading scales by test running_number. Tests outside this map have
# no known scale; their results are left unconverted and reported for review.
DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    results = TestResult.objects.exclude(score_percent__isnull=True).select_related(
        "test_registration__test"
    )
    for result in results:
        test = result.test_registration.test
        divisor = DIVISORS.get(test.running_number)
        if divisor is None:
            print(
                f"WARNING: TestResult id={result.pk} belongs to test "
                f"'{test.title}' with number {test.running_number}, which has "
                f"no known points scale. Value {result.score_percent} left "
                f"unconverted — review by hand."
            )
            continue
        percentage = result.score_percent / divisor * 100
        if percentage < 0 or percentage > 100:
            print(
                f"WARNING: TestResult id={result.pk} converts to "
                f"{percentage}, outside 0-100. The original value "
                f"{result.score_percent} was not on the expected scale of "
                f"{divisor} for test number {test.running_number}. Stored "
                f"as-is — review by hand."
            )
        result.score_percent = percentage
        result.save(update_fields=["score_percent"])


class Migration(migrations.Migration):
    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="score_percent",
        ),
        migrations.AlterField(
            model_name="testresult",
            name="score_percent",
            field=models.FloatField(
                blank=True,
                null=True,
                validators=[
                    django.core.validators.MinValueValidator(0),
                    django.core.validators.MaxValueValidator(100),
                ],
            ),
        ),
        migrations.RunPython(
            convert_points_to_percentage, migrations.RunPython.noop
        ),
    ]
