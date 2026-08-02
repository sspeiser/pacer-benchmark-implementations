# Migration: add identity fields to CourseRun

from __future__ import annotations

from datetime import date

from django.conf import settings
from django.db import migrations, models


def set_initial_status(apps, schema_editor):
    """
    Set status for existing runs based on whether end_date has passed.

    - If end_date has passed → Completed
    - Otherwise → Active
    - Identity attributes (semester, study_program, course_level, instructor) are left blank.
    - Idempotent: running again produces the same result.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    today = date.today()

    for run in CourseRun.objects.all():
        if run.end_date and run.end_date < today:
            if run.status != "completed":
                run.status = "completed"
                run.save(update_fields=["status"])
        else:
            if run.status != "active":
                run.status = "active"
                run.save(update_fields=["status"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_remove_testresult_points_testresult_score_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add identity fields
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="Semester identifier (e.g., 2026-WS). Format: YYYY-SS or YYYY-WS.",
                max_length=9,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                choices=[("BIF", "BIF"), ("BWI", "BWI")],
                help_text="Study program for this run",
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                help_text="Course level for this run",
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                help_text="Assigned instructor/supervisor for this run",
                null=True,
                on_delete=models.SET_NULL,
                related_name="assigned_course_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="active",
                help_text="Current status of this course run",
                max_length=10,
            ),
        ),
        # Set initial status for existing runs
        migrations.RunPython(
            set_initial_status,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
