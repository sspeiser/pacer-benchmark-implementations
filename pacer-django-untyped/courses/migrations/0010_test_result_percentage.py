# Generated for the points -> percentage conversion of TestResult scores.

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import migrations, models

# Historical per-test-number point scales. Any test number outside this map
# has no known scale, so its result is left unconverted (raw points copied
# as-is) rather than guessed at.
DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    results = TestResult.objects.select_related(
        "test_registration__test"
    ).all()

    unmapped = []
    out_of_range = []

    for result in results:
        points = result.points
        if points is None:
            continue

        running_number = result.test_registration.test.running_number
        divisor = DIVISORS.get(running_number)

        if divisor is None:
            result.percentage = points
            unmapped.append((result.id, running_number))
            result.save(update_fields=["percentage"])
            continue

        percentage = points / divisor * 100
        if not (0 <= percentage <= 100):
            out_of_range.append((result.id, points, running_number, percentage))

        result.percentage = percentage
        result.save(update_fields=["percentage"])

    if unmapped:
        print(
            "WARNING: TestResult rows with a test number outside 1-6 were left "
            "unconverted (raw points copied as-is) and need manual review: "
            + ", ".join(
                f"result id {rid} (test number {num})" for rid, num in unmapped
            )
        )

    if out_of_range:
        print(
            "WARNING: TestResult rows converted to a percentage outside 0-100, "
            "indicating the original points were never on the claimed scale. "
            "Stored as computed, not clamped: "
            + ", ".join(
                f"result id {rid} ({pts} pts / test {num} -> {pct})"
                for rid, pts, num, pct in out_of_range
            )
        )


def convert_percentage_to_points(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    results = TestResult.objects.select_related(
        "test_registration__test"
    ).all()

    for result in results:
        percentage = result.percentage
        if percentage is None:
            continue

        running_number = result.test_registration.test.running_number
        divisor = DIVISORS.get(running_number)

        if divisor is None:
            result.points = round(percentage)
        else:
            result.points = round(percentage / 100 * divisor)
        result.save(update_fields=["points"])


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0009_alter_testdate_registration_deadline'),
    ]

    operations = [
        migrations.AddField(
            model_name='testresult',
            name='percentage',
            field=models.FloatField(
                blank=True,
                null=True,
                validators=[MinValueValidator(0), MaxValueValidator(100)],
            ),
        ),
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_code=convert_percentage_to_points,
        ),
        migrations.RemoveField(
            model_name='testresult',
            name='points',
        ),
    ]
