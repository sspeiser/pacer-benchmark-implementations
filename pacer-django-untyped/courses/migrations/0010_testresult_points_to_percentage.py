"""Convert historical test result points to a 0-100 percentage.

Test result scores were previously stored as unscaled points. The scale was
tribal knowledge: tests 1, 2, 4 and 5 were graded out of 60 points, tests 3
and 6 out of 30. This migration converts every existing score by dividing by
the scale for the test's running number and multiplying by 100.

Scores that cannot be converted (unknown scale) or that convert to a value
outside 0-100 are left as computed and printed for manual review, never
clamped.
"""

from decimal import Decimal

from django.db import migrations, models

SCALE_BY_TEST_NUMBER = {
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
        "test_registration", "test_registration__test"
    ).order_by("pk")
    for result in results:
        if result.percentage is None:
            continue
        test_number = result.test_registration.test.running_number
        divisor = SCALE_BY_TEST_NUMBER.get(test_number)
        if divisor is None:
            print(
                f"WARNING: test result {result.pk} has no known scale "
                f"(test number {test_number}); leaving value {result.percentage} unchanged"
            )
            continue
        converted = Decimal(result.percentage) / divisor * 100
        if not Decimal("0") <= converted <= Decimal("100"):
            print(
                f"WARNING: test result {result.pk} converted to {converted}, "
                f"which is outside 0-100; this looks like a data-quality problem"
            )
        result.percentage = float(converted)
        result.save()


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
