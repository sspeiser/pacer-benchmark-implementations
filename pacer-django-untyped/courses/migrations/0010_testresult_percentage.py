"""
Migrate TestResult.score from raw points to percentage (0-100).

Every existing result whose test falls within the known scale (tests 1-6) is
converted by dividing by that test's divisor and multiplying by 100.  Results
on unmapped tests, or results that convert to a value outside 0-100, are left
unchanged and printed as warnings for manual review.
"""

from django.db import migrations, models


# Divisor per test sequence number (running_number within the course).
# Tests 1, 2, 4, 5 were graded out of 60; tests 3 and 6 out of 30.
TEST_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    # After RenameField + AlterField the column is called "percentage" but
    # still holds the old integer "points" values.  We walk every row that
    # has a non-NULL value and convert it.
    results = TestResult.objects.exclude(percentage__isnull=True)

    for result in results:
        old_value = result.percentage  # still the raw points number
        test_number = result.test_registration.test.running_number
        divisor = TEST_DIVISORS.get(test_number)

        if divisor is None:
            print(
                f"WARNING: TestResult id={result.id} belongs to test "
                f"#{test_number} which has no known scale — left unconverted "
                f"(raw value: {old_value})"
            )
            continue

        percentage = old_value / divisor * 100

        if percentage < 0 or percentage > 100:
            print(
                f"WARNING: TestResult id={result.id} (test #{test_number}) "
                f"converts to {percentage}% — outside 0-100 range. "
                f"Storing as-is for manual review."
            )

        result.percentage = percentage
        result.save(update_fields=["percentage"])


def reverse_convert(apps, schema_editor):
    """
    Reverse is a no-op: we cannot reliably reconstruct the original points
    value because floating-point conversion may have lost precision.
    """
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # 1. Rename the column from points to percentage.
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="percentage",
        ),
        # 2. Change the type from IntegerField to FloatField so fractional
        #    percentages (e.g. 71.67) are stored correctly.
        migrations.AlterField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(blank=True, null=True),
        ),
        # 3. Data migration: convert existing values using the divisor table.
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_code=reverse_convert,
        ),
    ]
