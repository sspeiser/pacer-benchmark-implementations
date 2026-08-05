"""
Migration: Convert test result points to percentage scores (0-100).

One-time historical migration that converts existing integer point values
to percentages based on the test's sequence number within its course.

Divisors by test number:
  Tests 1, 2, 4, 5 → divisor 60
  Tests 3, 6       → divisor 30
"""


import logging

from django.db import migrations, models

logger = logging.getLogger(__name__)


# Divisor map: test running_number -> max points (the scale)
POINT_SCALE_BY_TEST_NUMBER = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """
    Convert existing test result points to percentages.

    For each TestResult that has a non-null points value:
    - Look up the test's running_number via registration -> test
    - If the test number is in our known scale map (1-6), apply the conversion
    - If not, skip and log a warning
    - If the converted value falls outside 0-100, store it as-is and warn
      (do not clamp — that destroys evidence of data quality issues)
    """
    TestResult = apps.get_model("courses", "TestResult")

    # Prefetch tests via registration so we can get running_number
    results = TestResult.objects.all().select_related("test_registration__test")

    converted = 0
    skipped_unknown_scale = 0
    out_of_range = 0

    for result in results:
        if result.points is None:
            # No score recorded — stays None, nothing to convert
            continue

        test = result.test_registration.test
        test_number = test.running_number

        if test_number not in POINT_SCALE_BY_TEST_NUMBER:
            # Unknown scale — cannot safely convert
            logger.warning(
                "TestResult %d (registration %d, test #%d): "
                "test number %d is not in known scale map — skipped conversion. "
                "Raw points value: %s",
                result.pk,
                result.test_registration_id,
                test_number,
                test_number,
                result.points,
            )
            skipped_unknown_scale += 1
            continue

        # Apply the formula: percentage = (points / divisor) * 100
        divisor = POINT_SCALE_BY_TEST_NUMBER[test_number]
        percentage = (result.points / divisor) * 100.0

        if not (0 <= percentage <= 100):
            logger.warning(
                "TestResult %d (registration %d, test #%d): "
                "converted value %.2f is outside 0-100 — stored as-is. "
                "Raw points: %s, divisor: %d",
                result.pk,
                result.test_registration_id,
                test_number,
                percentage,
                result.points,
                divisor,
            )
            out_of_range += 1

        result.percentage_score = percentage
        result.save(update_fields=["percentage_score"])
        converted += 1

    print("")  # Blank line for readability after Django output
    print("--- points -> percentage conversion summary ---")
    print(f"  Converted:          {converted}")
    print(f"  Skipped (unknown test scale): {skipped_unknown_scale}")
    print(f"  Out-of-range values stored:   {out_of_range}")
    if skipped_unknown_scale or out_of_range:
        print("  Warnings logged above — review for data quality issues.")
    print("--- end ---")


def reverse_convert(apps, schema_editor):
    """
    Reverse is not meaningfully supported.

    Going from percentage back to points would require knowing which divisor
    applied, and even then the original integer value may have been rounded.
    This migration is one-way.
    """
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Step 1: Add the new percentage_score field (nullable, so no default issues)
        migrations.AddField(
            model_name="testresult",
            name="percentage_score",
            field=models.FloatField(
                blank=True,
                help_text="Score as a percentage (0-100)",
                null=True,
            ),
        ),
        # Step 2: Run data migration to populate percentage_score from existing points
        migrations.RunPython(convert_points_to_percentage, reverse_convert),
        # Step 3: Remove the old points column
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
