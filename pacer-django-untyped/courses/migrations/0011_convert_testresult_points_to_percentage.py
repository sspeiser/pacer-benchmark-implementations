from decimal import Decimal

import django.db.models as models
from django.db import migrations


SCALE_BY_TEST_NUMBER = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    # Only touch rows that still carry the old points value and have not
    # been converted yet (keeps this migration idempotent).
    results = TestResult.objects.filter(
        points__isnull=False,
        percentage__isnull=True,
    ).select_related("test_registration__test")

    for result in results.iterator():
        test = result.test_registration.test
        scale = SCALE_BY_TEST_NUMBER.get(test.running_number)
        if scale is None:
            print(
                "WARNING: skipping test result for "
                f"{result.test_registration.user} (test result id={result.id}): "
                f"test number {test.running_number} has no known scale; "
                "leaving score unconverted for manual review."
            )
            continue

        percentage = Decimal(result.points) * Decimal(100) / Decimal(scale)
        if not (Decimal(0) <= percentage <= Decimal(100)):
            print(
                "WARNING: test result for "
                f"{result.test_registration.user} (test result id={result.id}): "
                f"{result.points} points on test {test.running_number} converts "
                f"to {percentage}, which is outside 0-100. Storing the value "
                "as-is for manual review."
            )

        TestResult.objects.filter(pk=result.pk).update(percentage=percentage)


class Migration(migrations.Migration):

    initial = False

    dependencies = [
        ("courses", "0010_testresult_percentage"),
    ]

    operations = [
        migrations.RunPython(convert_points_to_percentage, migrations.RunPython.noop),
    ]
