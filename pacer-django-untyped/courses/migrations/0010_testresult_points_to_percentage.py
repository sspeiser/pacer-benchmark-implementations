from django.db import migrations, models

# Historical grading scale: test number -> points the test was graded out of.
TEST_DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    results = TestResult.objects.select_related(
        "test_registration__test"
    ).all()

    for result in results:
        points = result.points
        if points is None:
            # Not yet graded — leave it null, do not invent a value.
            continue

        running_number = result.test_registration.test.running_number
        divisor = TEST_DIVISORS.get(running_number)

        if divisor is None:
            # No known scale for this test number — leave it unconverted and
            # surface it for review by hand.
            result.percentage = points
            result.save(update_fields=["percentage"])
            print(
                f"WARNING: TestResult {result.pk} is on test number "
                f"{running_number}, which has no known scale (expected 1-6). "
                f"Left points value {points} unconverted."
            )
            continue

        percentage = points / divisor * 100
        result.percentage = percentage
        result.save(update_fields=["percentage"])

        if percentage < 0 or percentage > 100:
            # The score was never on the scale it claims — a genuine data
            # quality problem. Store what the formula produced and surface it;
            # do not clamp.
            print(
                f"WARNING: TestResult {result.pk} (test number "
                f"{running_number}) converts to {percentage}, outside 0-100. "
                f"Original points value was {points}. Stored unclamped."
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
        migrations.RunPython(points_to_percentage, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
