# Migration 0010: Convert existing *points* (out of 60/30)
#                  → *score percentage* (0-100).
#
# Timeline
#   Phase 1  – add the new nullable FloatField score_percentage.
#              At this point both columns exist side-by-side.
#   Phase 2  – data migration: every row that has a non-null 'points' value is
#              converted (points / divisor * 100) and written to score_percentage.
#              Rows with null points stay null. Rows whose sequence > 6 are left
#              unconverted and reported.
#   Phase 3  – drop the old integer 'points' column permanently.

from django.db import migrations, models


TEST_SCALE_DIVISORS = {
    # Running number → divisor (same across all courses, by position)
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def _convert_points_to_percentage(apps, _schema):
    """Read from the historical 'points' column; write into score_percentage."""
    Result = apps.get_model("courses", "TestResult")

    qs = (
        Result.objects.select_related("test_registration__test")
        .filter(points__isnull=False)       # skip ungraded results
        .order_by("id")
    )

    warnings: list[str] = []
    converted = 0

    for result in qs:
        points = result.points             # old column, accessible via historical state
        test = result.test_registration.test
        divisor = TEST_SCALE_DIVISORS.get(test.running_number)

        if divisor is None:
            warnings.append(
                f"result id={result.id} for '{test.title}' "
                f"(course {test.course.slug}, test #{test.running_number}): "
                f"points={points} – unknown scale, not converted"
            )
            continue                           # leave unconverted

        result.score_percentage = points / divisor * 100
        converted += 1

    Result.objects.bulk_update(qs, ["score_percentage"])

    total = Result.objects.count()
    print(
        f"\n[Migration 0010] {converted}/{total} test-result rows converted to percentage."
    )
    for w in warnings:
        print(f"  WARN: {w}")


def _unconvert(_apps, _schema):
    """Reverse migration – not fully possible without the old points column. No-op."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # ── Phase 1: add score_percentage beside points ────────────────
        migrations.AddField(
            model_name="testresult",
            name="score_percentage",
            field=models.FloatField(null=True, blank=True),
        ),

        # ── Phase 2: data migration (historical state still has 'points')
        migrations.RunPython(_convert_points_to_percentage, _unconvert),

        # ── Phase 3: remove the legacy column entirely ─────────────────
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
