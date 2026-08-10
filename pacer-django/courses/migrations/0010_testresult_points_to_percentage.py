from __future__ import annotations

from django.db import migrations, models

# Historical grading scales by test running number. Scores recorded before this
# migration were raw points on these scales; afterwards they are percentages.
POINTS_SCALE_BY_TEST_NUMBER = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    unknown_scale: list[str] = []
    out_of_range: list[str] = []

    results = TestResult.objects.select_related("test_registration__test").filter(
        percentage__isnull=False
    )
    for result in results:
        test = result.test_registration.test
        scale = POINTS_SCALE_BY_TEST_NUMBER.get(test.running_number)
        if scale is None:
            unknown_scale.append(
                f"TestResult id={result.pk} (test number {test.running_number}, "
                f"value {result.percentage}): no known scale, left unconverted"
            )
            continue
        value = result.percentage / scale * 100
        result.percentage = value
        result.save(update_fields=["percentage"])
        if not 0 <= value <= 100:
            out_of_range.append(
                f"TestResult id={result.pk} (test number {test.running_number}): "
                f"converted value {value} is outside 0-100"
            )

    if unknown_scale or out_of_range:
        print()
        print("WARNING: some test results need review by hand:")
        for line in unknown_scale + out_of_range:
            print(f"  - {line}")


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
