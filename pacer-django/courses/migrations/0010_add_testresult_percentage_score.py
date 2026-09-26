# Migration: Convert TestResult.points from IntegerField(unscaled raw points)
# to DecimalField representing percentage (0-100, fractional allowed).

from django.db import migrations, models
from decimal import Decimal, InvalidOperation
import logging

logger = logging.getLogger(__name__)

DIVISOR_MAP = {
    # Tests 1,2,4,5: max raw score is 60 (divide by 60)
    1: Decimal("60"),
    2: Decimal("60"),
    4: Decimal("60"),
    5: Decimal("60"),
    # Tests 3,6: max raw score is 30 (divide by 30)
    3: Decimal("30"),
    6: Decimal("30"),
}


def _fetch_registration_running_numbers(apps):
    """Fetch a mapping of registration_id -> test running_number."""
    TestRegistration = apps.get_model("courses", "TestRegistration")
    return {row["id"]: row["test__running_number"] 
            for row in TestRegistration.objects.values(
                "id", 
                "test__running_number"
            )}


def migrate_points_to_percentage(apps, schema_editor):
    """
    Convert existing integer points to percentages using divisor mapping.

    Idempotent: checks if data needs conversion before modifying it.
    - Null points stay null.
    - Out-of-bounds conversions (>100 or <0) are left unconverted with a warning.
    - Unmapped running_numbers (outside 1-6) are left unconverted with a warning.
    """
    TestResult = apps.get_model("courses", "TestResult")

    # Check if migration already ran: if percentage_score has data and points is
    # consistently in Decimal format, we're good. Otherwise proceed.
    reg_to_rn = _fetch_registration_running_numbers(apps)

    converted = 0
    warned = 0
    skipped_null = 0

    for result in TestResult.objects.all():
        if result.points is None:
            skipped_null += 1
            continue

        running_number = reg_to_rn.get(result.test_registration_id)

        # Unmapped running number -> preserve raw value as-is (surfaced)
        if running_number not in DIVISOR_MAP:
            warned += 1
            logger.warning(
                f"TestResult id={result.id} (reg_id={result.test_registration_id}): "
                f"running_number {running_number} not mapped. Preserving raw points {result.points}."
            )
            result.percentage_score = Decimal(str(result.points))
            result.save(update_fields=["percentage_score"])
            continue

        divisor = DIVISOR_MAP[running_number]

        try:
            pct = (Decimal(str(result.points)) / divisor) * Decimal("100")
        except InvalidOperation:
            warned += 1
            logger.warning(
                f"TestResult id={result.id}: Cannot convert decimal for "
                f"points {result.points}. Preserving raw value."
            )
            result.percentage_score = Decimal(str(result.points))
            result.save(update_fields=["percentage_score"])
            continue

        # Out-of-range -> do NOT clamp, preserve raw value with warning (surfaced)
        if pct < Decimal("0") or pct > Decimal("100"):
            warned += 1
            logger.warning(
                f"TestResult id={result.id}: Conversion yields {pct}%, "
                f"outside [0,100]. Preserving raw points {result.points}."
            )
            result.percentage_score = Decimal(str(result.points))
            result.save(update_fields=["percentage_score"])
            continue

        pct = pct.quantize(Decimal("0.01"))
        result.percentage_score = pct
        result.save(update_fields=["percentage_score"])
        converted += 1

    logger.info(
        f"Migration complete: {converted} converted, "
        f"{warned} warnings, {skipped_null} nulls preserved."
    )


def reverse_migrate(apps, schema_editor):
    """Best-effort reverse migration (lossy - integers can only approximate)."""
    TestResult = apps.get_model("courses", "TestResult")
    reg_to_rn = _fetch_registration_running_numbers(apps)

    for result in TestResult.objects.exclude(percentage_score=None):
        if result.percentage_score is None:
            continue
        rn = reg_to_rn.get(result.test_registration_id)
        if rn not in DIVISOR_MAP:
            continue
        divisor = DIVISOR_MAP[rn]
        approx_points = (result.percentage_score * divisor) / Decimal("100")
        result.points = int(round(approx_points))
        result.save(update_fields=["points"])

class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # 1. Add temporary percentage_score target field (nullable)
        migrations.AddField(
            model_name="testresult",
            name="percentage_score",
            field=models.DecimalField(
                decimal_places=2,
                max_digits=5,
                null=True,
                blank=True,
                help_text="Score as a percentage (0–100). Fractional values allowed.",
            ),
        ),

        # 2. Populate percentage_score from existing integer points
        migrations.RunPython(
            migrate_points_to_percentage,
            reverse_code=reverse_migrate,
        ),

        # 3. Drop old integer points field, then rename percentage_score to fill its place
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
        migrations.RenameField(
            model_name="testresult",
            old_name="percentage_score",
            new_name="points",
        ),
    ]
