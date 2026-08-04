# Generated migration for test score percentage conversion

from django.db import migrations, models


TEST_SCORE_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def migrate_points_to_percentage(apps, schema_editor):
    """
    Migrate existing points values to percentage based on test running_number.

    Formula: percentage = (points / divisor) * 100
    where divisor is determined by the test's running_number.
    """
    TestResult = apps.get_model("courses", "TestResult")
    TestRegistration = apps.get_model("courses", "TestRegistration")

    # Get all TestResults with non-null points that haven't been migrated yet
    # We need to traverse: TestResult -> test_registration -> test
    results_to_migrate = []
    skipped_count = 0
    out_of_range_count = 0

    for result in TestResult.objects.filter(points__isnull=False).select_related(
        "test_registration__test"
    ):
        reg = result.test_registration
        if not reg:
            continue

        test = reg.test
        if not test:
            skipped_count += 1
            continue

        test_number = test.running_number
        points = result.points

        # Check if we have a divisor for this test number
        if test_number not in TEST_SCORE_DIVISORS:
            print(
                f"WARNING: TestResult id={result.id} has test_number={test_number} "
                f"which is outside the known range (1-6). Skipping conversion."
            )
            skipped_count += 1
            continue

        divisor = TEST_SCORE_DIVISORS[test_number]

        # Calculate percentage
        percentage = (points / divisor) * 100

        # Check if result is out of expected range (would indicate data quality issue)
        if percentage > 100 or percentage < 0:
            print(
                f"WARNING: TestResult id={result.id} has points={points} for test_number="
                f"{test_number} with divisor {divisor}, resulting in percentage={percentage:.2f}. "
                f"This indicates a data quality issue."
            )
            out_of_range_count += 1

        results_to_migrate.append(
            {"id": result.id, "score_percentage": round(percentage, 2)}
        )

    # Bulk update the results
    if results_to_migrate:
        for item in results_to_migrate:
            TestResult.objects.filter(id=item["id"]).update(
                score_percentage=item["score_percentage"]
            )

    print(f"Migrated {len(results_to_migrate)} test results.")
    if skipped_count > 0:
        print(f"Skipped {skipped_count} results due to unknown test numbers.")
    if out_of_range_count > 0:
        print(
            f"{out_of_range_count} results had percentages outside 0-100 range "
            "(data quality issue, not clamped)."
        )


def reverse_migration(apps, schema_editor):
    """Reverse migration - convert percentage back to points."""
    TestResult = apps.get_model("courses", "TestResult")

    for result in TestResult.objects.filter(score_percentage__isnull=False).select_related(
        "test_registration__test"
    ):
        reg = result.test_registration
        if not reg:
            continue

        test = reg.test
        if not test:
            continue

        test_number = test.running_number

        if test_number not in TEST_SCORE_DIVISORS:
            continue

        divisor = TEST_SCORE_DIVISORS[test_number]

        # Calculate points from percentage (reverse of migration)
        # This is approximate due to rounding - we store as int for backward compat
        points = round(result.score_percentage * divisor / 100) if result.score_percentage else None

        TestResult.objects.filter(id=result.id).update(points=points)


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Add new field for score percentage (as DecimalField, nullable temporarily)
        migrations.AddField(
            model_name="testresult",
            name="score_percentage",
            field=models.DecimalField(
                max_digits=5, decimal_places=2, null=True, blank=True,
                help_text="Score as percentage (0-100)"
            ),
        ),
        # Run data migration to convert points to score_percentage
        migrations.RunPython(
            migrate_points_to_percentage,
            reverse_migration,
            elidable=False,
        ),
        # Remove old points field and make score_percentage required for new records
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]