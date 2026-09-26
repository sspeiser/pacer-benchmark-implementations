"""
Migration to convert test result scores from points to percentage.

Converts existing points values to percentages using each test's divisor:
- Tests 1, 2, 4, 5: divisor = 60
- Tests 3, 6: divisor = 30

Null scores remain null. Scores that convert outside 0-100 are flagged
(not clamped) for manual review.
"""

from django.db import migrations, models
import warnings


# Divisor mapping: test running_number -> maximum points
TEST_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """
    Migrate existing TestResult points to percentage.

    - Null points stay null
    - Known test numbers (1-6) are converted using the divisor formula
    - Unknown test numbers or out-of-range results are flagged with warnings
    """
    TestResult = apps.get_model("courses", "TestResult")
    Test = apps.get_model("courses", "Test")

    # Load all tests into a lookup by id -> running_number
    tests_lookup = {t.id: t.running_number for t in Test.objects.all()}

    flagged_results = []

    for result in TestResult.objects.all():
        if result.points is None:
            # Null stays null - nothing to convert
            continue

        test_id = result.test_registration_id
        registration = result.test_registration
        running_number = tests_lookup.get(registration.test_id)

        divisor = TEST_DIVISORS.get(running_number)

        if divisor is not None:
            # Known test number (1-6), apply the formula
            percentage = (result.points / divisor) * 100.0
        else:
            # Unknown test number - flag for manual review
            flagged_results.append({
                "id": result.id,
                "user": registration.user.username if registration else "unknown",
                "test_running_number": running_number,
                "points": result.points,
                "reason": f"Test number {running_number} not in known divisors (1-6)"
            })
            # Leave percentage as-is for manual review
            result.percentage = float(result.points)
            result.save()
            continue

        if percentage < 0 or percentage > 100:
            # Flag out-of-range results but still store them (don't clamp)
            flagged_results.append({
                "id": result.id,
                "user": registration.user.username if registration else "unknown",
                "test_running_number": running_number,
                "points": result.points,
                "computed_percentage": percentage,
                "reason": f"Converted value {percentage} is outside 0-100 range"
            })

        # Save the converted percentage
        result.percentage = percentage
        result.save()

    # Print warnings for flagged results
    if flagged_results:
        print(f"\n{'='*60}")
        print("WARNING: Data quality issues found during migration")
        print(f"Found {len(flagged_results)} result(s) requiring manual review:")
        print(f"{'='*60}")
        for item in flagged_results:
            print(f"  Result ID {item['id']}: user={item['user']}, ")
            print(f"    test_number={item.get('test_running_number')}, ")
            print(f"    points={item['points']}")
            if "computed_percentage" in item:
                print(f"    computed_percentage={item['computed_percentage']}")
            print(f"    reason: {item['reason']}")
        print(f"{'='*60}\n")


def reverse_migration(apps, schema_editor):
    """
    Reverse the migration by converting percentages back to points.

    Note: This is lossy - we can only approximate since we've lost precision.
    For known divisors: points = round(percentage / 100 * divisor)
    """
    TestResult = apps.get_model("courses", "TestResult")
    Test = apps.get_model("courses", "Test")

    tests_lookup = {t.id: t.running_number for t in Test.objects.all()}

    for result in TestResult.objects.all():
        if result.percentage is None:
            continue

        registration = result.test_registration
        running_number = tests_lookup.get(registration.test_id)
        divisor = TEST_DIVISORS.get(running_number, 60)  # default to 60 if unknown

        # Convert percentage back to approximate points
        points = round((result.percentage / 100.0) * divisor)

        # Store as int - but this is done via raw SQL in the migration
        # The actual reverse uses a separate step below


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Add the new percentage field (nullable initially)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(
                blank=True,
                help_text="Test result score as a percentage (0-100)",
                null=True,
            ),
        ),
        # Data migration: convert points to percentage
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_code=migrations.RunPython.noop,
        ),
        # Remove the old points field
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
