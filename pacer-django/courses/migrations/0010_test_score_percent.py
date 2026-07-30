"""
Convert test-result scores from unscaled points to percentages.

Prior schema: points (IntegerField) — a raw score with an implicit scale
dependent on the test's running_number (60 for tests 1,2,4,5; 30 for
tests 3,6).

New schema: score_percent (FloatField) — directly stores 0-100.

Data migration applies the formula: score_percent = points / divisor * 100
where divisor is determined by test.running_number within its course.

Tests outside 1-6 are left unconverted with a warning for manual review.
"""

from __future__ import annotations

from typing import Any

from django.db import migrations, models


# Standard scale: test running_number → max points (divisor)
_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def _forward(apps: migrations.apps.Apps, schema_editor: Any) -> None:
    """Convert existing points → percentage."""
    Test = apps.get_model("courses", "Test")
    TestResult = apps.get_model("courses", "TestResult")

    test_divisors: dict[int, int] = {}
    for t in Test.objects.all():
        if t.running_number in _DIVISORS:
            test_divisors[t.id] = _DIVISORS[t.running_number]

    updates: list[TestResult] = []
    warned_ids: list[int] = []

    for r in TestResult.objects.filter(points__isnull=False):
        divisor = test_divisors.get(r.test_registration.test_id)
        if divisor is None:
            warned_ids.append(r.pk)
            continue
        r.points = r.points / divisor * 100  # type: ignore[assignment]
        updates.append(r)

    if updates:
        TestResult.objects.bulk_update(updates, ["points"])

    if warned_ids:
        print("WARNING — rows with no known scale were not converted:")
        for wid in warned_ids:
            print(f"  TestResult pk={wid}")


def _backward(apps: migrations.apps.Apps, schema_editor: Any) -> None:
    """Reverse: percentage → points."""
    Test = apps.get_model("courses", "Test")
    TestResult = apps.get_model("courses", "TestResult")

    test_divisors: dict[int, int] = {}
    for t in Test.objects.all():
        if t.running_number in _DIVISORS:
            test_divisors[t.id] = _DIVISORS[t.running_number]

    updates: list[TestResult] = []
    for r in TestResult.objects.filter(points__isnull=False):
        divisor = test_divisors.get(r.test_registration.test_id)
        if divisor is None:
            continue
        r.points = r.points / 100 * divisor  # type: ignore[assignment]
        updates.append(r)

    if updates:
        TestResult.objects.bulk_update(updates, ["points"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.RunPython(_forward, _backward),
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="score_percent",
        ),
        migrations.AlterField(
            model_name="testresult",
            name="score_percent",
            field=models.FloatField(
                blank=True,
                help_text="Score as a percentage 0-100 (e.g., 85.5 means 85.5%)",
                null=True,
            ),
        ),
    ]
