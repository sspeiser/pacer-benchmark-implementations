# Migration to convert TestResult.points (IntegerField) to TestResult.percentage (FloatField).
# Points are converted to percentage based on the test's running_number scale.

from django.db import migrations, models
import decimal


# Scale divisor by test sequence number (running_number)
# Tests 1,2,4,5 were out of 60; tests 3,6 were out of 30
POINTS_SCALE = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """
    Convert existing TestResult.points to percentage based on test's running_number scale.

    Tests with unknown scales (outside 1-6) are left unconverted and reported.
    Results that convert to values outside 0-100 are stored as-is and reported
    (not clamped, per spec).
    """
    TestResult = apps.get_model("courses", "TestResult")

    qs = TestResult.objects.select_related("test_registration__test").all()

    converted_count = 0
    skipped_no_test = []
    skipped_unknown_scale = []
    out_of_range = []

    for result in qs:
        # Handle null points - stay null
        if result.points is None:
            continue

        test = result.test_registration.test
        running_number = test.running_number

        if running_number not in POINTS_SCALE:
            skipped_unknown_scale.append(result.id)
            continue

        divisor = POINTS_SCALE[running_number]
        new_percentage = (result.points / divisor) * 100.0

        # Store the converted value even if out of range
        result.percentage = float(new_percentage)

        if new_percentage < 0 or new_percentage > 100:
            out_of_range.append(result.id)

        result.save()
        converted_count += 1

    print(f"  Converted {converted_count} results from points to percentage.")

    if skipped_no_test:
        print(f"  SKIPPED (no test): {skipped_no_test}")

    if skipped_unknown_scale:
        print(
            f"  SKIPPED (unknown scale for tests outside 1-6): "
            f"{skipped_unknown_scale}"
        )

    if out_of_range:
        print(f"  OUT OF RANGE (stored as-is, not clamped): {out_of_range}")


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Add the new percentage field first (nullable so existing rows are valid)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(null=True, blank=True),
        ),
        # Run data migration to convert points -> percentage
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_code=migrations.RunPython.noop,
        ),
        # Remove the old points field after data has been migrated
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
