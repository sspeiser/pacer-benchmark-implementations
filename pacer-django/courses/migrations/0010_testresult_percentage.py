from __future__ import annotations

import django.core.validators
from django.db import migrations, models

# Historical scale: how many points each test was graded out of.
TEST_SCALES = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    unknown_scale = []
    out_of_range = []

    results = TestResult.objects.filter(percentage__isnull=False).select_related(
        "test_registration__test"
    )
    for result in results:
        number = result.test_registration.test.running_number
        divisor = TEST_SCALES.get(number)
        if divisor is None:
            unknown_scale.append((result.pk, number, result.percentage))
            continue
        value = result.percentage / divisor * 100
        result.percentage = value
        result.save(update_fields=["percentage"])
        if value < 0 or value > 100:
            out_of_range.append((result.pk, number, value))

    if unknown_scale:
        print(
            "\nWARNING: test results left unconverted, no known scale for their "
            "test number (review by hand):"
        )
        for pk, number, value in unknown_scale:
            print(f"  TestResult id={pk} test number={number} points={value}")

    if out_of_range:
        print(
            "\nWARNING: test results converted to a percentage outside 0-100 "
            "(review by hand):"
        )
        for pk, number, value in out_of_range:
            print(f"  TestResult id={pk} test number={number} percentage={value}")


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
                null=True,
                validators=[
                    django.core.validators.MinValueValidator(0),
                    django.core.validators.MaxValueValidator(100),
                ],
            ),
        ),
        migrations.RunPython(points_to_percentage, noop),
    ]
