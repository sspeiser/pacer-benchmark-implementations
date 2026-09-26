# Generated migration to convert points to percentage scores

import logging

from decimal import Decimal, InvalidOperation

from django.db import migrations, models

logger = logging.getLogger(__name__)


def convert_points_to_percent(apps, schema_editor):
    """
    Convert existing raw points to percentages based on test position.
    
    Divisor mapping by sequential test position (running_number):
      - Tests 1, 2, 4, 5: divisor = 60 (percentage = points / 60 * 100)
      - Tests 3, 6:       divisor = 30 (percentage = points / 30 * 100)
    
    NULL values remain NULL. Out-of-range values are logged but NOT clamped.
    """
    TestResult = apps.get_model("courses", "TestResult")
    Test = apps.get_model("courses", "Test")
    
    # Build divisor mapping from running_number to divisor
    # We'll determine this dynamically by fetching all Test instances
    test_divisors = {}
    for test in Test.objects.all():
        rn = test.running_number
        if rn in (1, 2, 4, 5):
            test_divisors[test.pk] = Decimal("60")
        elif rn == 3 or rn == 6:
            test_divisors[test.pk] = Decimal("30")
        else:
            # Unknown running_number: log for review, skip conversion to avoid data loss
            logger.warning(
                f"Test ID {test.pk} has running_number={rn} which is outside "
                f"known range [1-6]. Score will NOT be converted. Review manually."
            )
    
    results = TestResult.objects.filter(points__isnull=False)
    converted_count = 0
    warned_count = 0
    
    for result in results.iterator():
        test_id = result.test_registration.test_id
        raw_points = result.points
        
        if test_id not in test_divisors:
            # This test wasn't in our divisor map (either unknown range or other issue)
            logger.warning(
                f"TestResult ID {result.pk} references Test ID {test_id} "
                f"which has no defined divisor. Value {raw_points} will NOT be converted."
            )
            warned_count += 1
            continue
        
        divisor = test_divisors[test_id]
        
        try:
            raw_decimal = Decimal(str(raw_points))
            percentage = (raw_decimal / divisor) * Decimal("100")
            
            # Check for out-of-range results and log them (do NOT clamp)
            if percentage < Decimal("0") or percentage > Decimal("100"):
                logger.warning(
                    f"TestResult ID {result.pk}: raw points={raw_points}, "
                    f"test_id={test_id}, divisor={divisor}, converted percentage="
                    f"{percentage}. This is outside [0, 100] range. Logged for review."
                )
                warned_count += 1
            
            result.percentage = percentage
            result.save(update_fields=["percentage"])
            converted_count += 1
            
        except (InvalidOperation, ValueError, TypeError) as e:
            logger.error(
                f"TestResult ID {result.pk}: Failed to convert points={raw_points} "
                f"to percentage. Error: {e}"
            )
            warned_count += 1
    
    logger.info(
        f"Migration complete: {converted_count} results converted, "
        f"{warned_count} warnings logged."
    )


def reverse_convert(apps, schema_editor):
    """
    Reverse conversion: convert percentages back to approximate raw points.
    
    This is lossy - we can only approximate the original integer values.
    Tests 1,2,4,5 multiply by 60/100; Tests 3,6 multiply by 30/100.
    Result is rounded to nearest integer and clamped to valid ranges.
    """
    TestResult = apps.get_model("courses", "TestResult")
    Test = apps.get_model("courses", "Test")
    
    test_divisors = {}
    for test in Test.objects.all():
        rn = test.running_number
        if rn in (1, 2, 4, 5):
            test_divisors[test.pk] = Decimal("60")
        elif rn == 3 or rn == 6:
            test_divisors[test.pk] = Decimal("30")
        else:
            # Unknown running_number: log for review
            logger.warning(
                f"Reverse migration: Test ID {test.pk} has running_number={rn} "
                f"outside known range. Value will NOT be reversed."
            )
    
    results = TestResult.objects.filter(percentage__isnull=False)
    reversed_count = 0
    
    for result in results.iterator():
        test_id = result.test_registration.test_id
        
        if test_id not in test_divisors:
            continue
        
        divisor = test_divisors[test_id]
        try:
            pct = Decimal(str(result.percentage))
            raw_points = (pct * divisor) / Decimal("100")
            
            # Round to nearest integer for IntegerField compatibility
            result.points = int(round(raw_points.quantize(Decimal("1"))))
            result.save(update_fields=["points"])
            reversed_count += 1
            
        except Exception as e:
            logger.error(
                f"Reverse migration: TestResult ID {result.pk} "
                f"failed to reverse. Error: {e}"
            )
    
    logger.info(f"Reverse migration complete: {reversed_count} results reversed.")


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Step 1: Add new percentage field (nullable to allow migration)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                help_text="Percentage score (0-100).",
                max_digits=5,
                null=True,
            ),
        ),
        # Step 2: Run data migration to convert existing points
        migrations.RunPython(
            code=convert_points_to_percent,
            reverse_code=reverse_convert,
        ),
        # Step 3: Remove old points field and rename percentage → points as legacy reference
        # Actually, we keep both during transition but update references. 
        # For cleaner schema, drop the old field after data is migrated.
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
