"""
Convert TestResult.points (raw integer) to TestResult.score (percentage 0-100).

Diver:
  - Tests 1, 2, 4, 5 were graded out of 60 points
  - Tests 3, 6 were graded out of 30 points

The test number is the Test.running_number (sequential position within its
course). The migration reads this via result.test_registration.test.running_number.

Idempotent: if run against a database that already has a score column, the
conversion step simply finds no "points" column to read and exits cleanly.
"""

from __future__ import annotations

import logging

from django.db import migrations, models

logger = logging.getLogger(__name__)


def convert_points_to_percentage(apps, schema_editor):
    """Convert existing points values to percentage scores."""
    TestResult = apps.get_model("courses", "TestResult")

    # Divisor map: test running_number -> max points on that scale
    divisors = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

    # Only convert if the old "points" column still exists (i.e. this is a
    # fresh migration and not being replayed on an already-migrated DB).
    has_points = any(
        field.name == "points"
        for field in TestResult._meta.get_fields()
    )

    if not has_points:
        return  # Already migrated — nothing to do.

    for result in TestResult.objects.all().select_related(
        "test_registration__test"
    ):
        raw = result.points  # type: ignore[union-attr]
        if raw is None:
            continue  # null stays null

        test_num = result.test_registration.test.running_number
        divisor = divisors.get(test_num)

        if divisor is None:
            logger.warning(
                "TestResult %s references test #%s — no known scale for "
                "conversion; leaving unconverted.",
                result.pk,
                test_num,
            )
            # Store raw value as-is so the row is not lost.
            result.score = float(raw)  # type: ignore[attr-defined]
            result.save(update_fields=["score"])
            continue

        percentage = (raw / divisor) * 100.0
        result.score = percentage  # type: ignore[attr-defined]
        result.save(update_fields=["score"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # 1. Add the new score column (nullable so we can backfill first)
        migrations.AddField(
            model_name="testresult",
            name="score",
            field=models.FloatField(
                blank=True,
                help_text="Test score as a percentage (0-100)",
                null=True,
            ),
        ),
        # 2. Convert existing data while both columns coexist
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_code=migrations.RunPython.noop,
        ),
        # 3. Drop the old column
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
