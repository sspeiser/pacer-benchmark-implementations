# Data migration: convert points to percentages based on test scale

from django.db import migrations


# Scale divisors by test running_number (position within course)
SCALE_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentages(apps, schema_editor):
    """Convert existing points values to percentages based on test scale."""
    TestResult = apps.get_model("courses", "TestResult")
    TestRegistration = apps.get_model("courses", "TestRegistration")
    Test = apps.get_model("courses", "Test")

    # Gather all test results with their associated test's running_number
    results_to_convert = []
    for tr in TestResult.objects.all():
        try:
            reg = TestRegistration.objects.get(id=tr.test_registration_id)
            test = Test.objects.get(id=reg.test_id)
            results_to_convert.append((tr, test.running_number))
        except (TestRegistration.DoesNotExist, Test.DoesNotExist):
            # Orphaned result — skip it
            print(f"WARNING: TestResult {tr.id} has no valid registration/test, skipping.")

    warned_results = []
    out_of_range_results = []

    for tr, running_number in results_to_convert:
        old_value = tr.score  # still holds raw points at this stage

        # Null stays null
        if old_value is None:
            continue

        # Known scale?
        divisor = SCALE_DIVISORS.get(running_number)
        if divisor is None:
            # Unknown test number — cannot convert, leave as-is
            warned_results.append(
                f"TestResult {tr.id} on test #{running_number}: no known scale, "
                f"value {old_value} left unconverted"
            )
            continue

        # Convert points to percentage
        percentage = old_value / divisor * 100.0
        tr.score = percentage
        tr.save(update_fields=["score"])

        # Surface out-of-range values (data quality issue)
        if percentage < 0 or percentage > 100:
            out_of_range_results.append(
                f"TestResult {tr.id} on test #{running_number}: "
                f"{old_value}/{divisor}*100 = {percentage} (outside 0-100, data quality issue)"
            )

    # Surface warnings if any
    for msg in warned_results:
        print(f"WARNING: {msg}")
    for msg in out_of_range_results:
        print(f"DATA QUALITY WARNING: {msg}")


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_remove_testresult_points_testresult_score_and_more"),
    ]

    operations = [
        migrations.RunPython(convert_points_to_percentages, migrations.RunPython.noop),
    ]
