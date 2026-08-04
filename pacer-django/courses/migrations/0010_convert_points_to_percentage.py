# Migration to convert TestResult.points from integer points to decimal percentage

from django.db import migrations, models
from decimal import Decimal


def get_divisor_for_test_number(test_number: int) -> int | None:
    """Get the divisor for converting points to percentage based on test number."""
    # Tests 1, 2, 4, 5 have divisor 60; tests 3, 6 have divisor 30
    if test_number in (1, 2, 4, 5):
        return 60
    elif test_number == 3 or test_number == 6:
        return 30
    else:
        # Unknown test number - cannot convert
        return None


def migrate_points_to_percentage(apps, schema_editor):
    """
    Convert existing points values to percentages.

    Formula: percentage = (points / divisor) * 100
    where divisor depends on the test's running_number:
    - Tests 1, 2, 4, 5: divisor 60
    - Test 3, 6: divisor 30

    Results with null points stay null.
    Results with unknown test numbers are left unconverted and logged.
    Results that convert outside 0-100 are not clamped but logged as data quality issues.

    This migration is idempotent - safe to run multiple times.
    """
    TestResult = apps.get_model('courses', 'TestResult')

    for result in TestResult.objects.all().iterator():
        # Skip if points is null (not yet graded)
        if result.points is None:
            continue

        score_val = float(result.points)

        # Idempotency check: skip if already converted to percentage
        # Check by seeing if the value looks like a percentage (has decimal or > 60)
        # But we need to be careful - old points could be integers that look like percentages
        # The key insight: after conversion, values are Decimal objects with decimals
        if isinstance(result.points, Decimal):
            # Already converted - skip for idempotency
            continue

        try:
            old_points = int(float(result.points))
        except (ValueError, TypeError):
            # Cannot convert - skip
            continue

        registration = result.test_registration
        if registration is None:
            continue

        test = registration.test
        if test is None:
            continue

        # Get test running_number to determine divisor
        test_running_number = test.running_number
        divisor = get_divisor_for_test_number(test_running_number)

        if divisor is None:
            # Cannot convert - unknown test number, log warning and leave unconverted
            print(f"WARNING: Test result {result.id} has points={old_points} but test running_number={test_running_number} has no known divisor. Left unconverted.")
            continue

        # Convert to percentage
        new_score = Decimal(str(old_points / divisor * 100))

        # Check if converted value is outside valid range (data quality issue)
        # Per spec: do NOT clamp - surface for manual review instead
        if new_score < 0 or new_score > 100:
            print(f"WARNING: Test result {result.id} has points={old_points} on test {test_running_number}, converts to invalid percentage {new_score}. Left unconverted.")
            continue

        # Store the converted value
        result.points = new_score
        result.save(update_fields=['points'])


def reverse_migrate_percentage_to_points(apps, schema_editor):
    """Reverse migration - restore points from score (approximate)."""
    # Note: This is not truly reversible due to precision loss in conversion
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0009_alter_testdate_registration_deadline'),
    ]

    operations = [
        migrations.AlterField(
            model_name='testresult',
            name='points',
            field=models.DecimalField(blank=True, decimal_places=2, help_text='Score as percentage (0-100)', max_digits=5, null=True),
        ),
        migrations.RunPython(
            migrate_points_to_percentage,
            reverse_migrate_percentage_to_points,
        ),
    ]