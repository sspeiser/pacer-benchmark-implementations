from django.db import migrations, models

# Historical grading scales by test running number. Tests 1, 2, 4, 5 were
# graded out of 60 points; tests 3 and 6 out of 30.
POINTS_DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    results = TestResult.objects.select_related("test_registration__test").filter(
        score_percentage__isnull=False
    )
    for result in results:
        test = result.test_registration.test
        divisor = POINTS_DIVISORS.get(test.running_number)
        if divisor is None:
            print(
                f"WARNING: TestResult id={result.id} belongs to test number "
                f"{test.running_number}, which has no known points scale. "
                f"Value {result.score_percentage} left unconverted — review by hand."
            )
            continue
        percentage = result.score_percentage / divisor * 100
        if percentage < 0 or percentage > 100:
            print(
                f"WARNING: TestResult id={result.id} converts to {percentage}, "
                f"outside 0-100. Stored as-is — review by hand."
            )
        result.score_percentage = percentage
        result.save(update_fields=["score_percentage"])


class Migration(migrations.Migration):
    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="score_percentage",
        ),
        migrations.AlterField(
            model_name="testresult",
            name="score_percentage",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.RunPython(
            convert_points_to_percentage, migrations.RunPython.noop
        ),
    ]
