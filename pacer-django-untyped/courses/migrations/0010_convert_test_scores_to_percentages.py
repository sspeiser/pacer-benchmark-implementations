"""
Data migration to convert existing TestResult.points values from raw scores
to percentages (0-100).

Conversion rules based on test sequence number (running_number):
  - Tests 1, 2, 4, 5: divisor = 60  (percentage = round(raw * 100 / 60))
  - Tests 3, 6:       divisor = 30  (percentage = round(raw * 100 / 30))

Null scores are preserved as null. Unmapped test numbers (outside 1-6)
are logged as warnings and left unconverted.
"""

from django.db import migrations


DIVISORS_BY_TEST_NUMBER = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_scores_to_percentages(apps, schema_editor):
    """Convert existing raw points to percentages based on test sequence."""
    TestResult = apps.get_model("courses", "TestResult")
    Test = apps.get_model("courses", "Test")

    # Prefetch all tests in a single query to avoid N+1 issues
    tests_by_id = {
        t.id: t.running_number for t in Test.objects.all()
    }

    # Get all results with non-null points
    results = TestResult.objects.filter(points__isnull=False)

    converted_count = 0
    warning_count = 0
    null_count = 0
    unchanged_count = 0

    for result in results:
        if result.points is None:
            null_count += 1
            continue

        # Look up the test's running_number through the registration
        try:
            registration = result.test_registration
            test_running_number = tests_by_id.get(registration.test_id)
        except Exception:
            warning_count += 1
            continue

        if test_running_number is None or test_running_number not in DIVISORS_BY_TEST_NUMBER:
            # Unmapped test number - log warning, skip conversion
            print(
                f"WARNING: TestResult {result.id} references test "
                f"(running_number={test_running_number}), which is not in the "
                f"conversion map. Skipping conversion."
            )
            warning_count += 1
            continue

        raw_points = result.points
        divisor = DIVISORS_BY_TEST_NUMBER[test_running_number]

        # Convert: percentage = round(raw * 100 / divisor)
        if isinstance(raw_points, (int, float)):
            percentage = round(raw_points * 100 / divisor)
        else:
            warning_count += 1
            continue

        # Do NOT clamp anomalous scores. If the resulting percentage is outside
        # 0-100, this indicates data that was never on the expected scale.
        # Leave such values untouched and log a warning.
        if percentage < 0 or percentage > 100:
            print(
                f"WARNING: TestResult {result.id} has points={raw_points} for "
                f"Test {test_running_number}. Converted value {percentage}% is outside "
                f"0-100 range. This score was likely never on the expected scale and "
                f"is left unconverted for review."
            )
            warning_count += 1
            continue

        if result.points != percentage:
            result.points = percentage
            result.save(update_fields=["points"])
            converted_count += 1
        else:
            unchanged_count += 1

    print(
        f"Score conversion complete: "
        f"{converted_count} converted, "
        f"{unchanged_count} unchanged, "
        f"{null_count} null skipped, "
        f"{warning_count} warnings."
    )


def reverse_conversion(apps, schema_editor):
    """
    Reverse conversion is not supported due to precision loss.

    We cannot reliably recover original raw scores from rounded percentages.
    This migration is intended to be one-way.
    """
    print(
        "WARNING: Reversing score conversion is not supported. "
        "Original raw scores cannot be recovered from rounded percentages."
    )


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.RunPython(
            convert_scores_to_percentages,
            reverse_code=reverse_conversion,
            elidable=True,  # Safe to skip if already applied in production
            atomic=False,   # Allow non-atomic for bulk updates
        ),
    ]
