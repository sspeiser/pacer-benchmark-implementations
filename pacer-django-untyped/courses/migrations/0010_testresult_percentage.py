from django.db import migrations, models

# Historical point scales by test running_number (test 1, 2, 4, 5 out of 60;
# test 3, 6 out of 30).
TEST_SCALES = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    for result in TestResult.objects.select_related(
        "test_registration__test"
    ):
        points = result.points
        if points is None:
            continue
        test_number = result.test_registration.test.running_number
        divisor = TEST_SCALES.get(test_number)
        if divisor is None:
            print(
                f"WARNING: test result id={result.id} (test number "
                f"{test_number}, points={points}) has no known scale and was "
                f"NOT converted. Please review it by hand."
            )
            continue
        percentage = points / divisor * 100
        if percentage < 0 or percentage > 100:
            print(
                f"WARNING: test result id={result.id} (test number "
                f"{test_number}, points={points}) converts to {percentage}"
                f"% which is outside 0-100. Stored unclamped. Please review "
                f"it by hand."
            )
        result.percentage = percentage
        result.save(update_fields=["percentage"])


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
        migrations.RunPython(convert_points_to_percentage, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
