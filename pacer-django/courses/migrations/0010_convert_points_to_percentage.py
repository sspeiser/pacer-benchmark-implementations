from __future__ import annotations

from typing import Any

from django.db import migrations, models


# Mapping of test running_number to its maximum points (divisor)
TEST_SCALE: dict[int, int] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def _convert_points_to_percentages(apps: Any, schema_editor: Any) -> None:
    """Copy and convert existing points values to percentages using the test's running_number."""
    TestResult = apps.get_model("courses", "TestResult")

    # Since AddField(score) runs before this code, the 'score' column now exists.
    # We can safely use Django ORM here.
    converted = 0
    warned: list[int] = []

    for result in TestResult.objects.prefetch_related(
        "test_registration__test"
    ).all():
        if result.points is None:
            continue

        test = getattr(getattr(result, "test_registration", None), "test", None)

        if not test or not hasattr(test, "running_number"):
            warned.append(result.id)
            continue

        running_number = test.running_number
        divisor = TEST_SCALE.get(running_number)
        if divisor is None:
            warned.append(result.id)
            continue

        new_score = float(result.points) / divisor * 100.0
        TestResult.objects.filter(id=result.id).update(score=new_score)
        converted += 1

    if warned:
        print(f"WARNING: {len(warned)} test result(s) not converted (test number outside known scale):")
        for rid in warned:
            print(f"  - TestResult id={rid}")

    print(f"Migrated: {converted} test result(s) converted from points to percentage scale.")


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # 1. Add the new score column (score doesn't exist yet — points still does)
        migrations.AddField(
            model_name="testresult",
            name="score",
            field=models.FloatField(null=True, blank=True),
        ),
        # 2. Migrate data from points → score using converted formula
        migrations.RunPython(
            code=_convert_points_to_percentages,
            reverse_code=migrations.RunPython.noop,
        ),
        # 3. Remove the old points column (score already has all the data)
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
