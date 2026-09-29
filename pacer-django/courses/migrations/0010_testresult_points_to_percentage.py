from django.db import migrations, models

# Historical point scales by test position within the course.
# Tests 1, 2, 4, 5 were graded out of 60; tests 3 and 6 out of 30.
POINT_SCALES = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps, schema_editor):
    """
    One-time conversion of test result scores from unscaled points to percentages.

    Each existing score is divided by the scale of its test's running number and
    multiplied by 100. The test number is reached via
    result -> test_registration -> test (running_number); it is not stored on
    the result itself.

    - Null scores stay null (nothing is invented).
    - Tests with a running number outside 1-6 have no known scale and are left
      unconverted, with a warning printed for manual review.
    - Scores that convert outside 0-100 are stored as-is (not clamped) and
      surfaced with a warning: they indicate a data-quality problem.
    """
    TestResult = apps.get_model("courses", "TestResult")
    results = (
        TestResult.objects.select_related("test_registration__test")
        .exclude(percentage__isnull=True)
    )
    changed = []
    for result in results.iterator():
        test = result.test_registration.test
        raw = result.percentage
        scale = POINT_SCALES.get(test.running_number)
        if scale is None:
            print(
                f"WARNING: test_results pk={result.pk} "
                f"(user={result.test_registration.user_id}, "
                f"test running_number={test.running_number}) left unconverted: "
                f"no known point scale for this test number. "
                f"Current raw value: {raw!r}. Review by hand."
            )
            continue
        converted = raw / scale * 100
        if not (0 <= converted <= 100):
            print(
                f"WARNING: test_results pk={result.pk} "
                f"(user={result.test_registration.user_id}, "
                f"test running_number={test.running_number}) converted to "
                f"{converted!r}, which is outside 0-100. Stored un-clamped; "
                f"the original value was not on the test's point scale. "
                f"Review by hand."
            )
        result.percentage = converted
        changed.append(result)
    if changed:
        TestResult.objects.bulk_update(changed, ["percentage"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.AlterField(
            model_name="testresult",
            name="points",
            field=models.FloatField(
                blank=True,
                help_text="Score as a percentage (0-100)",
                null=True,
            ),
        ),
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="percentage",
        ),
        migrations.RunPython(
            convert_points_to_percentage, migrations.RunPython.noop
        ),
    ]
