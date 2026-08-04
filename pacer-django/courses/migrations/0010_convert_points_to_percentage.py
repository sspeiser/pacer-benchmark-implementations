# Migration: Convert TestResult.points to percentage (0-100)
#
# Historical migration: converts existing point values to percentages using
# the known scale for each test. Tests 1,2,4,5 were out of 60; tests 3,6 out of 30.

from __future__ import annotations

import logging
from typing import Any
from django.db import migrations, models

logger = logging.getLogger(__name__)

DIVISORS: dict[int, int] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """Convert existing point values to percentages.

    For each test result, look up the divisor for the test's running_number
    and convert points = points / divisor * 100.

    Null scores remain null. Out-of-range test numbers or impossible
    conversions are left alone and logged as warnings.
    """
    TestResult = apps.get_model("courses", "TestResult")
    TestRegistration = apps.get_model("courses", "TestRegistration")

    results = TestResult.objects.filter(points__isnull=False)

    for result in results:
        try:
            reg_test_result_id = result.test_registration_id
            reg = TestRegistration.objects.get(pk=reg_test_result_id)
            test_number = reg.test.running_number
        except (TestRegistration.DoesNotExist, AttributeError):
            logger.warning(
                "TestResult %d has no accessible test - left unconverted.",
                result.pk,
            )
            continue

        if test_number not in DIVISORS:
            logger.warning(
                "TestResult %d: test number %d has no known divisor - left unconverted (points=%s).",
                result.pk,
                test_number,
                result.points,
            )
            continue

        divisor = DIVISORS[test_number]
        new_percentage = (result.points / divisor) * 100.0

        if new_percentage < 0 or new_percentage > 100:
            logger.warning(
                "TestResult %d: converted value %.2f is outside 0-100 - not clamped, stored as-is (points=%s / test #%d).",
                result.pk,
                new_percentage,
                result.points,
                test_number,
            )

        result.percentage = new_percentage
        result.save()


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(null=True),
        ),
        migrations.RunPython(
            code=convert_points_to_percentage,
            reverse_code=migrations.RunPython.noop,
        ),
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
        migrations.AlterField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(null=True, blank=True),
        ),
    ]
