from __future__ import annotations

import logging

from django.db import migrations, models

logger = logging.getLogger(__name__)


# Divisor table mapping test running_number -> scale maximum
# Tests 1, 2, 4, 5 are out of 60; tests 3 and 6 are out of 30
TEST_SCALE_DIVISORS: dict[int, int] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentages(
    apps: object, schema_editor: object
) -> None:
    """
    One-time data migration: convert integer points → percentage (0–100).

    For each TestResult with a non-null score_percentage:
      - Look up the test's running_number within its course.
      - Use TEST_SCALE_DIVISORS to find the original scale maximum.
      - Convert: percentage = (points / divisor) * 100
      - If the test number is unmapped, leave it unconverted and warn.
    """
    TestResult = apps.get_model("courses", "TestResult")

    warnings: list[str] = []
    rows_to_update: list[object] = []

    rows = list(
        TestResult.objects.filter(
            score_percentage__isnull=False
        ).select_related("test_registration__test")
    )

    for result in rows:
        old_value = result.score_percentage
        if old_value is None:
            continue

        try:
            test_running_number = result.test_registration.test.running_number
        except Exception:
            msg = (
                f"TestResult id={result.id}: cannot resolve test — "
                f"left unconverted (value {old_value})"
            )
            warnings.append(msg)
            logger.warning(msg)
            continue

        divisor = TEST_SCALE_DIVISORS.get(test_running_number)
        if divisor is None:
            msg = (
                f"TestResult id={result.id}: test #{test_running_number} "
                f"has no known scale — left unconverted (value {old_value})"
            )
            warnings.append(msg)
            logger.warning(msg)
            continue

        new_percentage = round(old_value / divisor * 100, 2)

        if old_value < 0 or old_value > divisor:
            msg = (
                f"TestResult id={result.id}: test #{test_running_number} "
                f"had points={old_value} (out of 0–{divisor} declared range) — "
                f"converted anyway to {new_percentage}"
            )
            warnings.append(msg)
            logger.warning(msg)

        result.score_percentage = new_percentage
        rows_to_update.append(result)

    if rows_to_update:
        TestResult.objects.bulk_update(rows_to_update, ["score_percentage"])

    # Final summary — always logged so verify infrastructure can catch it
    if warnings:
        for w in warnings:
            logger.warning("Migration warning: %s", w)
        logger.info(
            "Converted %d test result(s); %d warning(s). "
            "See migrate output above.",
            len(rows_to_update),
            len(warnings),
        )
    else:
        logger.info(
            "Converted %d test result(s) from points → percentage (no warnings).",
            len(rows_to_update),
        )


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="score_percentage",
        ),
        migrations.RunPython(convert_points_to_percentages, migrations.RunPython.noop),
    ]
