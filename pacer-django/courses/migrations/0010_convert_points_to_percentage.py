"""Convert test result points to percentage scale.

Tests 1-6 have known scales (tests 1,2,4,5 → divisor 60; tests 3,6 → divisor 30).
Results outside 1-6 or converting to values outside 0-100 are NOT clamped — they
are stored as-is and logged for manual review.
"""

from __future__ import annotations

import logging
from contextlib import suppress

from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

logger = logging.getLogger(__name__)

# Per-test divisors: test running_number → max points
TEST_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(
    apps: StateApps, schema_editor: BaseDatabaseSchemaEditor
) -> None:
    """Convert legacy points values to percentages.

    Steps:
    1. Gather all TestResult rows together with their test's running_number.
    2. For tests 1-6, compute percentage = (points / divisor) * 100.
    3. For tests outside 1-6, leave the new field NULL and log a warning.
    4. Store the computed value (even if outside 0-100 — no clamping).
    """
    TestResult = apps.get_model("courses", "TestResult")
    Test = apps.get_model("courses", "Test")

    # Fetch all results with their test number via the registration ForeignKey
    updated: int = 0
    flagged_out_of_range: int = 0
    flagged_unknown_scale: int = 0

    results_to_update = list(
        TestResult.objects.select_related("test_registration__test").all()
    )

    for tr in results_to_update:
        reg = tr.test_registration
        if reg is None:
            continue
        test = reg.test
        if test is None:
            continue
        running_number = test.running_number

        # Only convert if we have a points value AND the scale is known
        if tr.points is not None and running_number in TEST_DIVISORS:
            divisor = TEST_DIVISORS[running_number]
            percentage = (tr.points / divisor) * 100.0

            # Log values outside 0-100 as data-quality issues — do NOT clamp
            if percentage < 0 or percentage > 100:
                logger.warning(
                    "TestResult %s: converted value %.2f is outside "
                    "0-100 (points=%s, test#%s). Stored as-is for review.",
                    tr.pk,
                    percentage,
                    tr.points,
                    running_number,
                )
                flagged_out_of_range += 1

            tr.percentage = percentage
            tr.save(update_fields=["percentage"])
            updated += 1

        elif tr.points is not None and running_number not in TEST_DIVISORS:
            # Unknown scale — leave percentage NULL for manual review
            logger.warning(
                "TestResult %s: test #%s has no known scale. "
                "points=%s left unconverted.",
                tr.pk,
                running_number,
                tr.points,
            )
            flagged_unknown_scale += 1

        # If points is None (ungraded), percentage stays NULL — correct behaviour


    logger.info(
        "Points→Percentage migration: %d converted, %d out-of-range flagged, "
        "%d unknown-scale flagged.",
        updated,
        flagged_out_of_range,
        flagged_unknown_scale,
    )


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # 1. Add the new percentage column (nullable so old rows survive)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(blank=True, null=True),
        ),
        # 2. Run the data conversion
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_code=migrations.RunPython.noop,
        ),
        # 3. Remove the old points column
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
