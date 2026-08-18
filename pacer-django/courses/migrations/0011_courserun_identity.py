from __future__ import annotations

from datetime import date

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def migrate_forwards(apps, schema_editor) -> None:
    """
    Assign a status to every pre-existing course run.

    A run whose offering period has already ended is Completed, otherwise
    Active. Pure function of the run's existing start/end dates. The four
    identity attributes are left unset (surfaced as Needs review) and the
    free-text titles are left untouched.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    today = date.today()
    runs = list(CourseRun.objects.all())
    for run in runs:
        run.status = "completed" if run.end_date < today else "active"
    CourseRun.objects.bulk_update(runs, ["status"], batch_size=500)


def migrate_backwards(apps, schema_editor) -> None:
    """Reset statuses to the default (reverse of the data migration)."""
    CourseRun = apps.get_model("courses", "CourseRun")
    CourseRun.objects.all().update(status="active")


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_testresult_points_to_percentage"),
        ("accounts", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                default="",
                help_text="e.g., 2026-WS, 2026-SS",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                choices=[("BIF", "BIF"), ("BWI", "BWI")],
                default="",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                default="",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                help_text="Instructor assigned to supervise this run",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="supervised_course_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[
                    ("active", "Active"),
                    ("completed", "Completed"),
                    ("demo", "Demo"),
                ],
                default="active",
                max_length=20,
            ),
        ),
        migrations.RunPython(migrate_forwards, migrate_backwards),
    ]
