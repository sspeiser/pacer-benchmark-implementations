import math

from django.db import migrations


# Scale (out-of value) each test was historically graded on, keyed by the
# test's running number within its course.
TEST_SCALES = {1: 60.0, 2: 60.0, 3: 30.0, 4: 60.0, 5: 60.0, 6: 30.0}


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    for result in TestResult.objects.select_related(
        "test_registration__test"
    ).iterator(chunk_size=500):
        if result.points is None:
            # Ungraded results stay ungraded; never invent a value.
            continue
        if result.percentage is not None:
            # Already converted (idempotency guard).
            continue
        running_number = result.test_registration.test.running_number
        divisor = TEST_SCALES.get(running_number)
        if divisor is None:
            print(
                f"WARNING: TestResult {result.pk} has points {result.points} on test "
                f"number {running_number}, which has no known scale. It was left "
                f"unconverted and must be reviewed manually."
            )
            continue
        percentage = result.points / divisor * 100.0
        if not math.isfinite(percentage) or percentage < 0.0 or percentage > 100.0:
            print(
                f"WARNING: TestResult {result.pk} converts points {result.points} on "
                f"test number {running_number} (scale {divisor:.0f}) to "
                f"{percentage}, which is outside 0-100. Stored as-is; the data "
                f"appears inconsistent and must be reviewed manually."
            )
        result.percentage = percentage
        result.save(update_fields=["percentage"])


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_testresult_percentage'),
    ]

    operations = [
        migrations.RunPython(convert_points_to_percentage, noop),
    ]
