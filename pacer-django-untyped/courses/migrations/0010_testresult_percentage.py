from django.db import migrations, models

# Scale (out of) for each test number within a course. Tests whose number
# is not in this map have no known scale and are left for manual review.
TEST_SCORE_DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps, schema_editor):
    """
    One-time conversion of stored test scores from per-test points to
    a percentage (0-100), using the scale of the test the result belongs to.

    - Results without a score (null) stay null.
    - Results whose test number has no known scale are left unconverted
      and reported for manual review.
    - Results that convert to a value outside 0-100 are a data-quality
      problem: they are stored as-is (not clamped) and reported.
    """
    TestResult = apps.get_model("courses", "TestResult")

    converted = 0
    for result in TestResult.objects.select_related(
        "test_registration__test", "test_registration__user"
    ):
        if result.percentage is None:
            continue

        test_number = result.test_registration.test.running_number
        username = result.test_registration.user.username
        divisor = TEST_SCORE_DIVISORS.get(test_number)
        if divisor is None:
            print(
                f"WARNING: test result id={result.pk} ({username}, "
                f"test #{test_number}) has no known score scale; "
                f"value {result.percentage} left unconverted for manual review."
            )
            continue

        value = result.percentage / divisor * 100
        if not 0 <= value <= 100:
            print(
                f"WARNING: test result id={result.pk} ({username}, "
                f"test #{test_number}) converts to {value}, which is "
                f"outside 0-100; stored as-is for manual review."
            )
        TestResult.objects.filter(pk=result.pk).update(percentage=value)
        converted += 1

    print(f"Converted {converted} test result(s) from points to percentage.")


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
        migrations.RunPython(convert_points_to_percentage, migrations.RunPython.noop),
    ]
