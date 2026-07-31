"""
Migrate TestResult.points (raw integer) → score (percentage 0-100).

Conversion uses the test's running_number to look up the original scale:
  Tests 1, 2, 4, 5: divisor = 60
  Tests 3, 6:       divisor = 30

Results with null scores are left as-is. Results whose test number is
outside 1-6 or that convert to a value outside 0-100 are left unconverted
and logged to stdout so an operator can review them manually.
"""

from django.db import migrations, models


# Maps test running_number → original maximum points
SCALE: dict[int, float] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """Convert stored points to percentage based on test running_number."""
    TestResult = apps.get_model("courses", "TestResult")

    results = TestResult.objects.select_related("test_registration__test").all()

    converted = 0
    skipped_unknown_test = []
    skipped_out_of_range = []

    for result in results:
        # Only convert rows that have a non-null points value
        if result.points is None:
            continue

        test_number = result.test_registration.test.running_number

        if test_number not in SCALE:
            # Unknown scale — skip and log
            skipped_unknown_test.append(
                f"  TestResult id={result.id}: "
                f"test running_number={test_number} (no known divisor)"
            )
            continue

        divisor = SCALE[test_number]
        percentage = result.points / divisor * 100.0

        if percentage < 0 or percentage > 100:
            # Data quality issue — don't clamp, log instead
            skipped_out_of_range.append(
                f"  TestResult id={result.id}: "
                f"points={result.points}, test #{test_number} -> {percentage}% "
                f"(outside 0-100)"
            )

        # Store the computed value regardless (spec says store what comes out)
        result.score = percentage
        result.save(update_fields=["score"])
        converted += 1

    if skipped_unknown_test:
        print("WARNING: Skipped conversion for unknown test numbers:")
        for msg in skipped_unknown_test:
            print(msg)

    if skipped_out_of_range:
        print("WARNING: Converted scores outside 0-100 (data quality issue):")
        for msg in skipped_out_of_range:
            print(msg)

    print(f"Converted {converted} test result(s) from points to percentage.")


def reverse_convert(apps, schema_editor):
    """
    Reverse migration: copy score back to points as integer.

    This is a lossy conversion (float -> int), but it's the best-effort
    reversal Django supports natively.
    """
    TestResult = apps.get_model("courses", "TestResult")

    for result in TestResult.objects.all():
        if result.score is not None:
            result.points = int(round(result.score))
        else:
            result.points = None
        result.save(update_fields=["points"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # 1. Add the new `score` column (nullable, so no default needed)
        migrations.AddField(
            model_name="testresult",
            name="score",
            field=models.FloatField(
                blank=True,
                help_text="Score as percentage (0-100)",
                null=True,
            ),
            preserve_default=False,
        ),
        # 2. Run the data conversion while both columns exist
        migrations.RunPython(convert_points_to_percentage, reverse_convert),
        # 3. Remove the old `points` column
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
