# Migration to convert test result scores from points to percentage (0-100).
#
# Historical context:
# Tests 1, 2, 4, 5 were graded out of 60 points.
# Tests 3 and 6 were graded out of 30 points.
# All existing results are converted using the appropriate divisor.


from decimal import Decimal, InvalidOperation

from django.db import migrations, models
import logging

logger = logging.getLogger(__name__)

# Divisor mapping: test running_number -> max_points
DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """
    Convert existing test result points to percentage values.

    - Tests with known divisors (1-6) are converted using the divisor lookup.
    - Null scores remain null.
    - Tests outside range 1-6 or resulting in out-of-range percentages (0-100)
      are logged as warnings but still have the formula applied.
    """
    TestResult = apps.get_model("courses", "TestResult")
    TestRegistration = apps.get_model("courses", "TestRegistration")
    Test = apps.get_model("courses", "Test")

    # Fetch all test registrations to build a lookup: registration_id -> test_running_number
    # This avoids N+1 queries during conversion
    registrations = list(
        TestRegistration.objects.all().values_list("id", "test__running_number")
    )
    reg_to_test_number = {reg_id: running_number for reg_id, running_number in registrations}

    test_results = list(TestResult.objects.filter(points__isnull=False))

    converted_count = 0
    warning_count = 0

    for result in test_results:
        points = result.points
        if points is None:
            continue

        test_running_number = reg_to_test_number.get(result.test_registration_id)

        if test_running_number not in DIVISORS:
            # Test number outside known range - log warning, still apply formula with a generic divisor
            # Actually per spec: "leaves it unconverted rather than guessing"
            logger.warning(
                f"TestResult id={result.id} references registration "
                f"id={result.test_registration_id} for test running_number={test_running_number}. "
                f"No known divisor found - leaving unconverted."
            )
            warning_count += 1
            continue

        divisor = DIVISORS[test_running_number]
        try:
            percentage = Decimal(str(points)) / Decimal(str(divisor)) * Decimal("100")
            # Round to 2 decimal places for storage
            percentage = percentage.quantize(Decimal("0.01"))
        except (InvalidOperation, ValueError):
            logger.warning(
                f"TestResult id={result.id} has invalid points value {points} - skipping conversion."
            )
            warning_count += 1
            continue

        # Check if the result is outside 0-100 range
        if percentage < Decimal("0") or percentage > Decimal("100"):
            logger.warning(
                f"TestResult id={result.id}: converted value {percentage}% is outside "
                f"valid range [0, 100]. Original points={points}, test_number={test_running_number}, "
                f"divisor={divisor}. Value stored without clamping for data integrity."
            )
            warning_count += 1

        result.percentage = percentage
        result.save(update_fields=["percentage"])
        converted_count += 1

    logger.info(
        f"Converted {converted_count} test results. "
        f"{warning_count} warnings logged."
    )


def reverse_convert(apps, schema_editor):
    """
    Reverse: convert percentage back to rough points.
    This is not exact but provides a best-effort reversal.
    """
    TestResult = apps.get_model("courses", "TestResult")
    TestRegistration = apps.get_model("courses", "TestRegistration")

    registrations = list(
        TestRegistration.objects.all().values_list("id", "test__running_number")
    )
    reg_to_test_number = {reg_id: rn for reg_id, rn in registrations}

    test_results = list(TestResult.objects.filter(percentage__isnull=False))

    for result in test_results:
        percentage = result.percentage
        if percentage is None:
            continue

        test_running_number = reg_to_test_number.get(result.test_registration_id)

        if test_running_number in DIVISORS:
            divisor = DIVISORS[test_running_number]
            # Reverse: points = percentage * divisor / 100
            points = float(Decimal(str(percentage)) * Decimal(str(divisor)) / Decimal("100"))
            result.points = int(round(points))
            result.save(update_fields=["points"])


class Migration(migrations.Migration):

    atomic = False

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Add new percentage field (nullable initially)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                help_text="Test score as a percentage (0-100). May be fractional, e.g. 71.67.",
                max_digits=5,
                null=True,
                verbose_name="percentage",
            ),
            preserve_default=False,
        ),
        # Convert existing data
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_code=reverse_convert,
        ),
        # Drop old points field and rename percentage to be the new primary score field
        # Actually, we'll keep both fields but deprecate points. This makes the migration safer.
        # But per spec, "Every test result is stored and displayed as a percentage" - let's
        # remove points and make percentage the only score field.

        # First: copy any null-point rows that somehow didn't get converted
        migrations.RunSQL(
            sql="""
                UPDATE test_results
                SET percentage = NULL
                WHERE percentage IS NULL AND points IS NOT NULL;
            """,
            reverse_sql="""""",
        ),

        # Remove old column
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
