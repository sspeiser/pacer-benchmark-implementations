"""
Add identity fields to CourseRun model.

Adds semester, study_program, course_level, instructor, and status fields.
Existing runs get their status set based on end_date vs today; identity
attributes are left blank (Needs review).
"""

from __future__ import annotations

from datetime import date

from django.conf import settings
from django.db import migrations, models


def set_existing_run_status(apps: any, schema_editor: any) -> None:
    """
    Set status for pre-existing runs.

    - If end_date has passed: Completed
    - Otherwise: Active
    Identity attributes (semester, study_program, course_level, instructor)
    are left blank — they need manual review via the edit form.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    today = date.today()
    for run in CourseRun.objects.all():
        if run.end_date < today:
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_remove_testresult_points_testresult_score_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Identity attributes — added blank/nullable first so the schema
        # change never touches existing rows, then data migration sets status.
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Semester identifier (e.g., 2026-WS). Format: YYYY-(SS|WS). Demo runs may use any value.",
                max_length=9,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                choices=[("BIF", "BIF"), ("BWI", "BWI")],
                default="",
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
                default="",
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
        migrations.RunPython(
            set_existing_run_status,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
