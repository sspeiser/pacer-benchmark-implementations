# Data migration: convert existing TestResult.points values to percentages.
# Runs while `points` still exists on the model (0012 drops it).

from django.db import migrations


DIVISORS: dict[int, int] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    unconverted_rows: list[int] = []

    for result in TestResult.objects.all():
        if result.points is None:
            continue
        # Already migrated (idempotent guard)
        if result.percentage is not None:
            continue

        test = result.test_registration.test
        divisor = DIVISORS.get(test.running_number)

        if divisor is None:
            unconverted_rows.append(result.id)
            continue

        result.percentage = result.points / divisor * 100
        result.save(update_fields=["percentage"])

    if unconverted_rows:
        row_ids = ", ".join(str(r) for r in unconverted_rows)
        print(
            f"WARNING: {len(unconverted_rows)} TestResult record(s) could not be "
            f"converted (test running_number outside 1-6): ids={row_ids}"
        )


def reverse_migration(apps, schema_editor):
    """Restore points from percentage (lossy — we can't know the original points)."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_add_testresult_percentage_column"),
    ]

    operations = [
        migrations.RunPython(
            convert_points_to_percentage, reverse_migration
        ),
    ]
