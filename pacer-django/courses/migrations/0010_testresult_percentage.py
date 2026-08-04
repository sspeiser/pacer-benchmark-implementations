"""Convert test result scores from raw points to percentages (0–100).

The old scale was per-test: tests 1, 2, 4, 5 were out of 60; tests 3 and 6
were out of 30.  A new *percentage* field replaces *points*, storing the
normalised value so that scores are comparable across every test.

Data migration converts existing rows using the divisor mapping below.
Rows on unexpected test numbers (outside 1–6) or whose conversion yields
a value outside 0–100 are left untouched and printed as warnings.
"""

from __future__ import annotations

from django.db import migrations, models


# Divisor per test running_number (1-indexed position within its course).
_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def _get_divisor(running_number: int) -> int | None:
    """Return the old maximum points for a test position, or *None*."""
    return _DIVISORS.get(running_number)


def convert_points_to_percentage(apps, schema_editor):
    """Convert existing TestResult rows from points to percentage."""
    TestResult = apps.get_model("courses", "TestResult")
    Test = apps.get_model("courses", "Test")

    # Build a mapping test_id → running_number so we only hit DB once.
    test_numbers: dict[int, int] = {
        t["id"]: t["running_number"]
        for t in Test.objects.values("id", "running_number")
    }

    unconverted_ids: list[int] = []
    out_of_range_info: list[str] = []

    results = TestResult.objects.filter(points__isnull=False).iterator()
    for result in results:
        test_id = result.test_registration_id
        running_number = test_numbers.get(test_id)
        if running_number is None:
            unconverted_ids.append(result.id)
            continue

        divisor = _get_divisor(running_number)
        if divisor is None:
            # Test number outside 1–6 – unknown scale.
            unconverted_ids.append(result.id)
            continue

        old_points = result.points
        if old_points is None:
            continue

        percentage_value = (old_points / divisor) * 100.0

        if percentage_value < 0 or percentage_value > 100:
            # Data-quality problem – leave unconverted, do NOT clamp to a "safe" value.
            info = (
                f"TestResult id={result.id}: old_points={old_points}, "
                f"running_number={running_number}, computed={percentage_value:.2f}%"
            )
            out_of_range_info.append(info)
            continue  # leave percentage as None → the null value itself is the signal

        result.percentage = percentage_value
        result.save(update_fields=["percentage"])

    if unconverted_ids:
        print(
            "[migration 0010] WARNING – could not convert TestResult ids "
            f"{unconverted_ids} to percentage (unknown test scale). "
            "These rows were left unconverted and must be reviewed."
        )

    for msg in out_of_range_info:
        print(
            f"[migration 0010] WARNING – off-scale score, left unconverted so the "
            f"null value itself acts as the flag: {msg}"
        )


def reverse_convert(apps, schema_editor):
    """Reverse migration is not supported – scores are already lost after alter."""
    pass  # No reversible path needed; the old column no longer exists.


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Step 1: add nullable percentage field (no default)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(blank=True, null=True),
        ),
        # Step 2: migrate data *while* both columns still exist
        migrations.RunPython(convert_points_to_percentage, reverse_code=reverse_convert),
        # Step 3: drop the old column
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
