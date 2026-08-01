# Convert test-result points to percentage scores.

from django.db import migrations, models


TEST_SCORE_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """Convert existing points values to percentage (0-100)."""
    TestResult = apps.get_model("courses", "TestResult")
    Test = apps.get_model("courses", "Test")

    # Check if the old 'points' column still exists; if not, migration already ran
    try:
        has_points_col = (
            TestResult._meta.get_field("points") or True
        )  # will raise FieldDoesNotExist after drop
    except Exception:
        has_points_col = False

    # If points column doesn't exist, data was already migrated
    columns = [f.name for f in TestResult._meta.get_fields()]
    if "points" not in columns:
        return

    results_with_raw = list(
        TestResult.objects.filter(points__isnull=False).values_list(
            "id", "test_registration__test__running_number", "points"
        )
    )

    warnings = []
    updates = {}

    for result_id, test_number, points in results_with_raw:
        if points is None:
            continue

        if test_number not in TEST_SCORE_DIVISORS:
            # Test number outside 1-6: unknown scale — leave unconverted
            warnings.append(
                f"TestResult id={result_id}: test #{test_number} has no known "
                f"scale (points={points}). Left unconverted."
            )
            continue

        divisor = TEST_SCORE_DIVISORS[test_number]
        percentage = points / divisor * 100.0

        updates[result_id] = percentage

    # Bulk update
    if updates:
        TestResult.objects.bulk_update(
            [TestResult(id=r_id, score=score) for r_id, score in updates.items()],
            ["score"],
        )

    # Surface warnings
    for w in warnings:
        print(f"  WARNING: {w}")


def reverse_convert(apps, schema_editor):
    """Reverse is not supported — scores are percentages and we don't know the original scale."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Step 1: Add new score column (null initially)
        migrations.AddField(
            model_name="testresult",
            name="score",
            field=models.FloatField(null=True, blank=True),
        ),
        # Step 2: Convert existing data
        migrations.RunPython(convert_points_to_percentage, reverse_convert),
        # Step 3: Remove old points column
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
