# Migration to convert TestResult.points from raw integer points to percentages (0-100).
#
# Divisor mapping based on test running_number:
# - Tests 1, 2, 4, 5 → divisor 60
# - Tests 3, 6        → divisor 30
#
# Rules:
# - Null scores are preserved as null (no conversion).
# - Out-of-bounds or unmapped results are NOT clamped; they are left as-is for manual review.
# - A warning is printed to stdout for any skipped records.
# - This migration is idempotent: it checks each result's test number and divisor before
#   converting, ensuring safe repeated execution against pre-seeded databases.


from django.db import migrations

DIVISOR_MAP = {
    1: 60,
    2: 60,
    4: 60,
    5: 60,
    3: 30,
    6: 30,
}


def migrate_points_to_percent(apps, schema_editor):
    """
    Convert existing raw points to percentages (0-100).

    For each TestResult belonging to a recognized test sequence number:
      percentage = round((raw_points / divisor) * 100)

    Records that cannot be mapped (unrecognized test number, out-of-bounds values,
    or missing test reference) are intentionally skipped and logged to stdout.
    """
    TestResult = apps.get_model("courses", "TestResult")

    warnings = []
    converted_count = 0
    null_count = 0
    skipped_unmapped = 0
    skipped_oob = 0

    results_qs = (
        TestResult.objects.select_related(
            "test_registration__test"
        )
    )

    for result in results_qs:
        # Preserve null scores untouched
        if result.points is None:
            null_count += 1
            continue

        # Resolve test running_number via registration
        try:
            reg = result.test_registration
            test = reg.test
            running_number = test.running_number
        except Exception as exc:
            msg = (
                f"TestResult id={result.pk}: could not resolve "
                f"test_registration/test — {exc}. Skipping."
            )
            warnings.append(msg)
            skipped_unmapped += 1
            continue

        # Look up divisor for this test number
        divisor = DIVISOR_MAP.get(running_number)
        if divisor is None:
            msg = (
                f"TestResult id={result.pk}: running_number={running_number} "
                f"has no divisor mapping. Skipping for manual review."
            )
            warnings.append(msg)
            skipped_unmapped += 1
            continue

        # Validate raw points are within [0, divisor] range before converting
        if result.points < 0 or result.points > divisor:
            msg = (
                f"TestResult id={result.pk}: running_number={running_number}, "
                f"raw_points={result.points} is out of bounds "
                f"(expected 0-{divisor}). Skipping for manual review."
            )
            warnings.append(msg)
            skipped_oob += 1
            continue

        # Convert: percentage = round((points / divisor) * 100)
        new_percent = round((result.points / divisor) * 100)
        result.points = new_percent
        result.save(update_fields=["points"])
        converted_count += 1

    if warnings:
        print("=" * 60)
        print("POINTS → PERCENT MIGRATION WARNINGS (left for manual review):")
        print("=" * 60)
        for w in warnings:
            print(w)

    summary = (
        f"\n[Migration Summary] Converted={converted_count}, "
        f"Null skipped={null_count}, Unmapped={skipped_unmapped}, "
        f"OOB={skipped_oob}"
    )
    print(summary)


def reverse_migration(apps, schema_editor):
    """
    Reverse is not supported because the original raw points are lost after
    conversion to percentage. Running this will emit a warning and do nothing.
    """
    print(
        "[Warning] Reversing points-to-percent migration is not possible: "
        "the original raw-point values have been replaced with percentages.\n"
        "No operation was performed."
    )


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.RunPython(
            migrate_points_to_percent,
            reverse_code=reverse_migration,
        ),
    ]
