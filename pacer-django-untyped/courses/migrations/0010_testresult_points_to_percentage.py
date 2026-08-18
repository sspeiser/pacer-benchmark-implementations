"""
One-time migration: convert historical test-result points to percentages.

Each result's points are divided by the scale of its test's number and
multiplied by 100:

    test 1, 2, 4, 5: out of 60 points
    test 3, 6:        out of 30 points

Results with no score are left as-is. Results whose test number has no
known scale, or that convert to a value outside 0-100, are stored
unclamped (or unconverted) and surfaced with a warning for review.
"""

from django.db import migrations, models


TEST_SCALE_BY_NUMBER = {
    1: 60.0,
    2: 60.0,
    3: 30.0,
    4: 60.0,
    5: 60.0,
    6: 30.0,
}


def convert_points_to_percentage(apps, schema_editor):
    test_result = apps.get_model("courses", "TestResult")
    for result in test_result.objects.select_related("test_registration__test").all():
        points = result.points
        if points is None:
            continue

        test_number = result.test_registration.test.running_number
        divisor = TEST_SCALE_BY_NUMBER.get(test_number)
        if divisor is None:
            print(
                f"WARNING: test result id={result.pk} (test number "
                f"{test_number}): no known scale, left unconverted"
            )
            continue

        percentage = points / divisor * 100
        if percentage < 0 or percentage > 100:
            print(
                f"WARNING: test result id={result.pk} (test number "
                f"{test_number}): {points} points converts to "
                f"{percentage}%, outside 0-100; stored as-is"
            )
        test_result.objects.filter(pk=result.pk).update(points=percentage)


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.AlterField(
            model_name="testresult",
            name="points",
            field=models.FloatField(null=True, blank=True, help_text="Score as a percentage (0-100)"),
        ),
        migrations.RunPython(convert_points_to_percentage, migrations.RunPython.noop),
    ]
