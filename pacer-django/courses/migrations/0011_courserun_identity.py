"""
Add identity attributes and status to CourseRun.

- semester, study_program, course_level, instructor are new nullable fields
  left unset for all pre-existing runs (Needs review indicator).
- status is set to Completed if the run's end_date has already passed,
  otherwise Active — a pure function of the run's dates.
"""

from __future__ import annotations

from django.db import migrations, models
from django.utils import timezone


def set_status_for_existing_runs(apps, schema_editor):
    """Set status based on whether end_date has passed."""
    CourseRun = apps.get_model("courses", "CourseRun")
    now = timezone.now()
    for run in CourseRun.objects.all():
        if run.end_date < now.date():
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_testresult_score_from_points"),
        ("accounts", "0001_initial"),
    ]

    operations = [
        # Add new fields with defaults so existing rows don't break
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="Semester identifier (e.g. 2026-WS). Format: YYYY-(SS|WS).",
                max_length=30,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                choices=[("BIF", "BIF"), ("BWI", "BWI")],
                help_text="Study program for this run.",
                max_length=10,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                help_text="Course level for this run.",
                max_length=10,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                help_text="Instructor assigned to supervise this run.",
                null=True,
                on_delete=models.deletion.SET_NULL,
                related_name="assigned_course_runs",
                to="accounts.user",
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="active",
                help_text="Current status of the course run.",
                max_length=10,
            ),
        ),
        # Backfill status for existing runs
        migrations.RunPython(
            set_status_for_existing_runs,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
