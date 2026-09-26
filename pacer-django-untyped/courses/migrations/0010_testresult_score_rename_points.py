"""
Migrate test result scores from points to percentage.

Historical conversion:
  - Tests 1, 2, 4, 5 were graded out of 60 points
  - Tests 3, 6 were graded out of 30 points
  - Score = points / divisor * 100

Edge cases handled by data migration:
  - Null scores stay null
  - Test numbers outside 1-6 are left unconverted with a warning
  - Converted values outside 0-100 are stored (not clamped) and surfaced in warnings
"""

from django.db import migrations, models

TEST_SCALE_MAP = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def migrate_points_to_percentage(apps, schema_editor):
    """
    Convert existing integer points to percentage (0-100 float).
    """
    TestResult = apps.get_model('courses', 'TestResult')

    results = TestResult.objects.filter(points__isnull=False)

    warnings = []

    for result in results:
        test_reg = result.test_registration
        running_number = test_reg.test.running_number

        if running_number not in TEST_SCALE_MAP:
            # Unknown scale - leave unconverted, warn
            warnings.append(
                f"TestResult id={result.id}: test running_number={running_number} "
                f"has no known scale. Score {result.points} left as-is (unconverted)."
            )
            continue

        divisor = TEST_SCALE_MAP[running_number]
        old_points = result.points

        # Apply formula: points / divisor * 100
        percentage = (old_points / divisor) * 100.0

        # Check if the converted value is outside expected range
        # This indicates data quality issues - do NOT clamp
        if percentage < 0 or percentage > 100:
            warnings.append(
                f"TestResult id={result.id}: test running_number={running_number}, "
                f"points={old_points} -> {percentage:.2f}% (outside 0-100 range). "
                f"Not clamped - data quality issue."
            )

        # Store as float percentage
        result.score = percentage

    # Bulk update all converted results at once for efficiency
    TestResult.objects.bulk_update(results, ['score'])

    if warnings:
        print("Migration warnings:")
        for w in warnings:
            print(f"  {w}")


def reverse_migration(apps, schema_editor):
    """
    Reverse: convert percentage back to integer points.
    This is approximate since we may have lost precision.
    """
    TestResult = apps.get_model('courses', 'TestResult')

    results = TestResult.objects.filter(score__isnull=False)

    for result in results:
        test_reg = result.test_registration
        running_number = test_reg.test.running_number

        if running_number not in TEST_SCALE_MAP:
            # Unknown scale - best effort
            # Assume 60 as default
            result.points = round(result.score / 100 * 60)
        else:
            divisor = TEST_SCALE_MAP[running_number]
            # Reverse formula: percentage / 100 * divisor
            result.points = round(result.score / 100.0 * divisor)

    TestResult.objects.bulk_update(results, ['points'])


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0009_alter_testdate_registration_deadline'),
    ]

    operations = [
        # Add new score field (nullable, no default - will be filled by data migration)
        migrations.AddField(
            model_name='testresult',
            name='score',
            field=models.FloatField(blank=True, null=True),
        ),
        # Run data migration to convert points to percentage
        migrations.RunPython(migrate_points_to_percentage, reverse_migration),
        # Remove old points column: data is now in score
        migrations.RemoveField(
            model_name='testresult',
            name='points',
        ),
    ]
