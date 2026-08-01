"""
Migrate TestResult.points (IntegerField) to TestResult.score (FloatField, 0-100%).

Historical conversion: each existing result's points value is divided by the scale
for its test's running_number then multiplied by 100.

  Test number | Divisor
  ------------|--------
  1, 2, 4, 5  | 60
  3, 6        | 30

Results whose test number falls outside 1-6 are left unconverted (score stays NULL)
and a warning is printed. Results that convert to a value outside 0-100 are stored
as-is and surfaced with a warning.
"""

from __future__ import annotations

from django.db import connection, migrations, models


# Divisor map: test running_number -> scale maximum
SCALE_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """Convert existing points values to percentage (0-100).

    This runs BEFORE the column is renamed, so it reads from 'points' and writes
    back converted values still as 'points'. The subsequent RenameField/AlterField
    operations then rename the column and change its type.
    """
    TestResult = apps.get_model("courses", "TestResult")

    # Prefetch all results that have a non-NULL score (points)
    results_with_scores = TestResult.objects.exclude(points__isnull=True).select_related(
        "test_registration__test"
    )

    warnings: list[str] = []

    for result in results_with_scores:
        old_points = result.points
        test_number = result.test_registration.test.running_number

        if test_number not in SCALE_DIVISORS:
            # Unknown scale — leave unconverted and warn
            warnings.append(
                f"TestResult id={result.pk}: test running_number={test_number} "
                f"is outside 1-6 (no known scale). Left unconverted."
            )
            # Surface the anomaly in notes for review by hand
            annotation = (
                f"[MIGRATION WARNING: Could not convert — test #{test_number} "
                f"has no known scale. Original points={old_points}."
            )
            if result.notes:
                result.notes = annotation + "\n" + result.notes
            else:
                result.notes = annotation
            result.save(update_fields=["notes"])
            continue

        divisor = SCALE_DIVISORS[test_number]
        percentage = old_points / divisor * 100

        # Check if the converted value is outside valid range — warn, don't clamp
        if percentage < 0 or percentage > 100:
            warnings.append(
                f"TestResult id={result.pk}: points={old_points} on test "
                f"#{test_number} (divisor {divisor}) converts to {percentage}% — "
                f"outside 0-100 range. Stored as-is."
            )
            # Surface the data quality issue so it's visible via the application
            annotation = (
                f"[DATA QUALITY: Original score={old_points} on test #{test_number} "
                f"(scale max {divisor}) converts to {percentage}% — outside 0-100 range. "
                f"Value not clamped; review manually.]"
            )
            if result.notes:
                result.notes = annotation + "\n" + result.notes
            else:
                result.notes = annotation

        result.points = percentage
        result.save(update_fields=["points", "notes"])

    if warnings:
        print("\n--- TestResult migration warnings ---")
        for w in warnings:
            print(f"  WARNING: {w}")
        print(f"\n  ({len(warnings)} warning(s) — review manually)\n")


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Step 1: Convert existing data while column is still named 'points'
        # (the values are stored as floats even though the column type is INTEGER)
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_code=migrations.RunPython.noop,
        ),
        # Step 2: Rename the column from 'points' to 'score'
        migrations.RenameField(
            model_name="TestResult",
            old_name="points",
            new_name="score",
        ),
        # Step 3: Change type from IntegerField to FloatField and update help_text
        migrations.AlterField(
            model_name="testresult",
            name="score",
            field=models.FloatField(
                blank=True,
                help_text="Score as a percentage (0-100)",
                null=True,
            ),
        ),
    ]
