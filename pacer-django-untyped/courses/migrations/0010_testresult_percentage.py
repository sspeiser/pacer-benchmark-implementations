"""One-time conversion of TestResult points to a 0-100 percentage.

Historically, test scores were stored as a bare integer whose scale was
tribal knowledge: tests 1, 2, 4, and 5 were graded out of 60 points, and
tests 3 and 6 out of 30. This migration converts every existing result to
a percentage (points / scale_for_test_number * 100) and renames the field
to reflect the new semantics.

Rows whose test number is outside 1-6 have no known scale and are left
unconverted; rows that convert to a value outside 0-100 are stored as-is
(not clamped). Both cases are surfaced with a printed warning so they can
be reviewed by hand.

The migration is idempotent: Django records the migration once applied.
Re-running ``manage.py migrate`` never re-applies this conversion.
"""

from django.db import migrations
from django.db import models

# Known scales, keyed by the test's running number within its course.
POINTS_SCALES = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps, schema_editor):
    test_result_model = apps.get_model("courses", "TestResult")

    results = (
        test_result_model.objects.select_related(
            "test_registration__test"
        )
    )

    for result in results.iterator():
        if result.points is None:
            continue

        running_number = result.test_registration.test.running_number

        divisor = POINTS_SCALES.get(running_number)
        if divisor is None:
            print(
                f"WARNING: TestResult {result.pk} (user result for test "
                f"number {running_number}) has no known points scale and "
                f"was left unconverted (still {result.points}). Review "
                f"by hand."
            )
            continue

        percentage = result.points / divisor * 100

        result.points = percentage
        result.save(update_fields=["points"])

        if percentage < 0 or percentage > 100:
            print(
                f"WARNING: TestResult {result.pk} (test number "
                f"{running_number}) converted to {percentage}, which is "
                f"outside 0-100. It was stored as-is; review by hand."
            )


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.AlterField(
            model_name="testresult",
            name="points",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_code=migrations.RunPython.noop,
        ),
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="percentage",
        ),
    ]
