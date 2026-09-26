# Migration: Convert test result points to percentages.
#
# Tests 1, 2, 4, 5 were graded out of 60; tests 3 and 6 out of 30.
# Existing points are divided by the divisor for the test's running_number
# then multiplied by 100 to produce a percentage.
#
# Tests outside 1-6 or results that produce values outside 0-100 are left
# unconverted so they can be reviewed manually.

from django.db import migrations, models


SCALE_BY_TEST_NUMBER = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def migrate_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    # Only convert rows that still have a non-None points value.
    # This makes the migration idempotent — running it twice is safe because
    # after the first run there's no "points" column anymore.
    results_with_points = TestResult.objects.filter(points__isnull=False)

    for result in results_with_points:
        test_number = result.test_registration.test.running_number
        divisor = SCALE_BY_TEST_NUMBER.get(test_number)

        if divisor is None:
            # Unknown scale — do not guess, leave unconverted.
            print(
                f"WARNING: TestResult {result.id} (registration {result.test_registration_id}) "
                f"belongs to test #{test_number} which has no known scale. "
                f"Leaving points={result.points} unconverted."
            )
            result.percentage = None
        else:
            pct = result.points / divisor * 100
            # Store the raw percentage even if outside 0-100.
            # The out-of-range value is evidence of a data-quality issue
            # that should be surfaced, not silently clamped.
            if pct < 0 or pct > 100:
                print(
                    f"WARNING: TestResult {result.id} (registration {result.test_registration_id}) "
                    f"on test #{test_number} converts to {pct}% which is outside 0-100. "
                    f"Storing unclamped value."
                )
            result.percentage = pct

    TestResult.objects.bulk_update(
        [r for r in results_with_points],
        ["percentage"],
    )


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # 1. Add the new percentage field (nullable so we can populate it first)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(blank=True, null=True),
        ),
        # 2. Run data conversion from points → percentage
        migrations.RunPython(migrate_points_to_percentage),
        # 3. Remove the old points field
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
