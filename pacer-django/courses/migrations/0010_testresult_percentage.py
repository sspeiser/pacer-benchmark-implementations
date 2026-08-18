from django.db import migrations, models

# Historical scale per test running number: the first two tests and tests
# 4/5 were graded out of 60 points; tests 3 and 6 out of 30.
DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps, schema_editor) -> None:
    """Convert pre-existing points values to a 0-100 percentage.

    Idempotent: rows that already have a percentage are skipped.
    Results with unknown test numbers or out-of-range conversions are
    left for manual review and surfaced with a printed warning.
    """
    test_result = apps.get_model("courses", "TestResult")
    for result in test_result.objects.all():
        points = result.points
        if points is None or result.percentage is not None:
            continue
        try:
            running_number = result.test_registration.test.running_number
        except Exception:  # pragma: no cover - defensive
            print(
                f"WARNING: Could not determine the test number for test result "
                f"{result.pk}; leaving it unconverted for manual review."
            )
            continue
        divisor = DIVISORS.get(running_number)
        if divisor is None:
            print(
                f"WARNING: Test result {result.pk} ({points} points) belongs to "
                f"test number {running_number}, which has no known scale; "
                f"leaving it unconverted for manual review."
            )
            continue
        percentage = points / divisor * 100
        if not 0 <= percentage <= 100:
            print(
                f"WARNING: Test result {result.pk} ({points} points on test "
                f"number {running_number}) converts to {percentage}, which is "
                f"outside 0-100; storing the unclamped value for manual review."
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
            field=models.FloatField(
                blank=True,
                help_text="Score as a percentage (0-100)",
                null=True,
            ),
        ),
        migrations.RunPython(
            convert_points_to_percentage, migrations.RunPython.noop
        ),
        migrations.RemoveField(model_name="testresult", name="points"),
    ]
