from django.db import migrations, models

# Historical grading scales, keyed by the test's running number within its course.
DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    unknown_scale = []
    out_of_range = []

    results = TestResult.objects.filter(percentage__isnull=False).select_related(
        "test_registration__test"
    )
    for result in results:
        test_number = result.test_registration.test.running_number
        divisor = DIVISORS.get(test_number)
        if divisor is None:
            unknown_scale.append((result.pk, test_number, result.percentage))
            continue
        value = result.percentage / divisor * 100
        if value < 0 or value > 100:
            out_of_range.append((result.pk, test_number, result.percentage, value))
        result.percentage = value
        result.save(update_fields=["percentage"])

    if unknown_scale:
        print(
            "WARNING: test results left unconverted (test number outside 1-6, "
            "no known scale) — review by hand:"
        )
        for pk, test_number, points in unknown_scale:
            print(
                f"  TestResult id={pk}: test number {test_number}, "
                f"points value {points}"
            )
    if out_of_range:
        print(
            "WARNING: test results converted to a percentage outside 0-100 "
            "(score was not on the scale it claims) — review by hand:"
        )
        for pk, test_number, points, value in out_of_range:
            print(
                f"  TestResult id={pk}: test number {test_number}, "
                f"points value {points} -> {value}"
            )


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
            convert_points_to_percentage, migrations.RunPython.noop
        ),
    ]
