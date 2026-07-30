# One-time data migration: convert TestResult.points to score (percentage).
#
# Divisor table for test sequence numbers within a course:
#   Test 1, 2, 4, 5 -> divisor 60
#   Test 3, 6       -> divisor 30
# score = points / divisor * 100
# Tests outside 1-6 are left unconverted (no known scale).

from decimal import Decimal, InvalidOperation

from django.db import migrations


DIVISORS_BY_TEST_NUMBER = {
    1: Decimal("60"),
    2: Decimal("60"),
    3: Decimal("30"),
    4: Decimal("60"),
    5: Decimal("60"),
    6: Decimal("30"),
}


def _test_number_for(reg):
    """Return the test's running_number (its position within its course)."""
    return reg.test.running_number


def convert_points_to_score(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    total = TestResult.objects.count()
    warned = 0
    converted = 0

    for obj in TestResult.objects.all():
        if obj.points is None:
            continue  # never graded — stay null

        test_number = _test_number_for(obj.test_registration)
        divisor = DIVISORS_BY_TEST_NUMBER.get(test_number)

        if divisor is None:
            warned += 1
            print(
                f"  WARN: TestResult pk={obj.pk} has points={obj.points} "
                f"for test #{test_number} — no known scale, skipping."
            )
            continue

        try:
            score = Decimal(str(obj.points)) / divisor * Decimal("100")
        except (InvalidOperation, ZeroDivisionError):
            warned += 1
            print(
                f"  WARN: TestResult pk={obj.pk} has points={obj.points} "
                f"— arithmetic issue, skipping."
            )
            continue

        obj.score = score
        obj.save(update_fields=["score"])
        converted += 1

    if total > 0:
        print(f"  Converted {converted}/{total} test results to percentages.")
    else:
        print("  No existing test results found — nothing to convert.")

    if warned > 0:
        print(
            f"  {warned} row(s) were skipped (no known scale for test number). "
            f"Review manually."
        )


def reverse_migration(apps, schema_editor):
    """Restore old `points` column from `score`. Safe to run if `points` still exists."""
    TestResult = apps.get_model("courses", "TestResult")

    # If the old 'points' column no longer exists (already renamed), nothing to reverse.
    try:
        _ = TestResult._meta.get_field("points")
    except Exception:
        print("  Reverse migration skipped — 'points' column no longer exists.")
        return

    for obj in TestResult.objects.all():
        if obj.score is not None and obj.points is None:
            # Only restore if we haven't already overwritten it.
            try:
                from decimal import Decimal

                divisor = DIVISORS_BY_TEST_NUMBER.get(obj.test_registration.test.running_number)
                if divisor is not None:
                    obj.points = int(obj.score / Decimal("100") * divisor)
                    obj.save(update_fields=["points"])
            except Exception:
                pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_testresult_score"),
    ]

    operations = [
        migrations.RunPython(convert_points_to_score, reverse_migration),
    ]
