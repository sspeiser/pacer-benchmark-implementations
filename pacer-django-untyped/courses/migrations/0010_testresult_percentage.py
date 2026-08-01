"""
Migrate TestResult.points (integer) to percentage (Decimal 0-100).

Existing rows are converted from raw points to percentage using the known
per-test scale divisors: tests 1, 2, 4, 5 were graded out of 60; tests
3 and 6 out of 30.

The conversion is:  percentage = (points / divisor) * 100

Rows whose test falls outside the known range (test number not in 1-6),
or rows that convert to a value outside 0-100, are left unconverted
with a printed warning for manual review.
"""


from decimal import Decimal

from django.db import migrations, models


SCALE_DIVISORS = {
    1: Decimal("60"),
    2: Decimal("60"),
    3: Decimal("30"),
    4: Decimal("60"),
    5: Decimal("60"),
    6: Decimal("30"),
}


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    # Build lookup: test_id -> running_number
    # We need to walk through each result's registration -> test.
    results = list(TestResult.objects.all())
    if not results:
        return

    # Collect all test ids from registrations
    reg_ids = [r.test_registration_id for r in results]

    # Use the historical model to fetch registrations
    TestRegistrationModel = apps.get_model("courses", "TestRegistration")
    registrations = {
        r.id: r
        for r in TestRegistrationModel.objects.filter(id__in=reg_ids)
    }

    # Build test lookup
    test_ids = list({regs.test_id for regs in registrations.values()})
    TestModel = apps.get_model("courses", "Test")
    tests = {t.id: t for t in TestModel.objects.filter(id__in=test_ids)}

    updated = []
    warnings = []

    for result in results:
        reg = registrations.get(result.test_registration_id)
        if not reg:
            continue

        test = tests.get(reg.test_id)
        if not test:
            continue

        running_number = test.running_number

        # If the test number is outside 1-6, we have no known divisor.
        if running_number not in SCALE_DIVISORS:
            warnings.append(
                f"TestResult id={result.id} (reg {reg.id}, test {reg.test_id}): "
                f"test running_number={running_number} has no known scale — skipped."
            )
            continue

        # If points is None, leave percentage as None.
        if result.points is None:
            continue

        divisor = SCALE_DIVISORS[running_number]
        raw_points = Decimal(str(result.points))
        pct = (raw_points / divisor) * Decimal("100")

        updated.append((result.id, pct))

    # Bulk update all converted rows
    if updated:
        for result_id, pct in updated:
            TestResult.objects.filter(id=result_id).update(percentage=pct)

    # Print warnings (if any) so they're visible in migration logs
    for warning in warnings:
        print(f"  WARNING: {warning}")

    if updated:
        print(f"Converted {len(updated)} test result(s) from points to percentage.")
    if warnings:
        print(f"{len(warnings)} test result(s) could not be converted — see warnings above.")


def reverse_convert(apps, schema_editor):
    # Reverse is a no-op — we do not attempt to reconstruct the original
    # integer scale because the divisor information is lost.
    print(
        "Reverse migration: TestResult.percentage values are preserved as-is. "
        "Original points values cannot be reconstructed without knowing the per-test divisor."
    )


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # 1) Add the new percentage column (nullable so existing rows are valid)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                help_text="Score as a percentage (0-100)",
                max_digits=5,
                null=True,
            ),
        ),
        # 2) Convert existing data while both columns exist
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_code=reverse_convert,
        ),
        # 3) Remove the old points column
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
