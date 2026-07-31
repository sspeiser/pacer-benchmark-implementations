# Migration: Convert TestResult.points (Integer) → TestResult.score (Float, 0-100%)
#
# Historical divisor table: test number → max points scale
from django.db import migrations, models

TEST_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """
    Convert existing TestResult.points to score (percentage 0-100).

    - Null points stay null.
    - Test numbers outside 1-6 are left unconverted with a warning.
    - Scores that convert to values outside 0-100 are stored as-is (not clamped)
      and surfaced with a warning.
    """
    TestResult = apps.get_model("courses", "TestResult")

    # Load all results that have a non-null points value, with access to test number
    results = TestResult.objects.select_related(
        "test_registration__test"
    ).filter(points__isnull=False)

    converted_count = 0
    for result in results:
        test_number = result.test_registration.test.running_number
        divisor = TEST_DIVISORS.get(test_number)

        if divisor is None:
            print(
                f"WARNING: TestResult id={result.id} references test "
                f"#{test_number} which has no known scale. Skipping conversion."
            )
            continue

        score = (result.points / divisor) * 100
        result.score = score

        if score < 0 or score > 100:
            print(
                f"WARNING: TestResult id={result.id} converts to {score}% "
                f"(outside 0-100). Stored as-is — data quality issue."
            )

        result.save(update_fields=["score"])
        converted_count += 1

    print(f"Converted {converted_count} test results from points to percentage.")


def reverse_conversions(apps, schema_editor):
    """
    Reverse: convert score back to integer points.

    This is approximate (rounding) and loses precision for non-integer results,
    but serves as a reasonable reverse path.
    """
    TestResult = apps.get_model("courses", "TestResult")

    results = TestResult.objects.select_related(
        "test_registration__test"
    ).filter(score__isnull=False)

    converted_count = 0
    for result in results:
        test_number = result.test_registration.test.running_number
        divisor = TEST_DIVISORS.get(test_number)

        if divisor is None:
            continue

        # Reverse: points = score * divisor / 100, rounded to nearest int
        points = round(result.score * divisor / 100)
        result.points = points
        result.save(update_fields=["points"])
        converted_count += 1

    print(f"Reversed {converted_count} test results from percentage to points.")


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Step 1: Add the new score field (nullable, so no conflict with existing rows)
        migrations.AddField(
            model_name="testresult",
            name="score",
            field=models.FloatField(
                blank=True,
                help_text="Score as percentage (0-100)",
                null=True,
            ),
        ),
        # Step 2: Convert data — read old points, write new score
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_conversions,
        ),
        # Step 3: Remove the old points field
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
