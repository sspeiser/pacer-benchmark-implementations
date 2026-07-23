import sys

from django.db import migrations, models

# Points scale per test running number. Tests 1, 2, 4, 5 were graded out of 60
# points; tests 3 and 6 out of 30.
SCALE_BY_TEST_NUMBER = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    results = TestResult.objects.select_related(
        "test_registration__test"
    ).all()

    for result in results:
        if result.points is None:
            continue

        test_number = result.test_registration.test.running_number
        divisor = SCALE_BY_TEST_NUMBER.get(test_number)

        if divisor is None:
            # No known scale for this test number: leave the value unconverted
            # and surface it for review by hand rather than guessing.
            result.percentage = result.points
            result.save(update_fields=["percentage"])
            print(
                f"WARNING: TestResult id={result.id} belongs to test number "
                f"{test_number}, which has no known scale (expected 1-6). "
                f"Left points value {result.points} unconverted.",
                file=sys.stderr,
            )
            continue

        percentage = result.points / divisor * 100
        result.percentage = percentage
        result.save(update_fields=["percentage"])

        if percentage < 0 or percentage > 100:
            # The score was never on the scale it claims. Store what the formula
            # produces (do not clamp) and surface it as a data-quality problem.
            print(
                f"WARNING: TestResult id={result.id} converted to "
                f"{percentage}, outside the valid 0-100 range "
                f"(points={result.points}, test number={test_number}).",
                file=sys.stderr,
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
            points_to_percentage, migrations.RunPython.noop
        ),
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
