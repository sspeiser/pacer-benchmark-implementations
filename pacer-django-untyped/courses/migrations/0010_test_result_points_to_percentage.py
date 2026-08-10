from django.db import migrations, models

# Historical grading scales by test number. Tests 1, 2, 4, 5 were graded out
# of 60 points; tests 3 and 6 out of 30.
DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    results = TestResult.objects.filter(percentage__isnull=False).select_related(
        "test_registration__test"
    )
    for result in results:
        test_number = result.test_registration.test.running_number
        divisor = DIVISORS.get(test_number)
        if divisor is None:
            print(
                f"WARNING: TestResult id={result.id} belongs to test number "
                f"{test_number}, which has no known point scale. Value "
                f"{result.percentage} left unconverted — review by hand."
            )
            continue
        value = result.percentage / divisor * 100
        if value < 0 or value > 100:
            print(
                f"WARNING: TestResult id={result.id} (test number {test_number}, "
                f"points {result.percentage}) converts to {value}, outside 0-100. "
                f"Stored as-is — review by hand."
            )
        result.percentage = value
        result.save(update_fields=["percentage"])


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
                blank=True, help_text="Score as a percentage (0-100)", null=True
            ),
        ),
        migrations.RunPython(
            convert_points_to_percentage, migrations.RunPython.noop
        ),
    ]
