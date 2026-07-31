"""
Add identity attributes and status to CourseRun model.

This migration adds semester, study_program, course_level, instructor, and
status fields to CourseRun. Existing runs get their status set based on dates
(Completed if end_date is in the past, Active otherwise) while identity
attributes are left unset (Needs review).
"""

from datetime import date

from django.conf import settings
from django.db import migrations, models


def set_existing_run_statuses(apps, schema_editor):
    """
    Set status for pre-existing runs based on their end_date.

    If the run's end_date has passed, mark it Completed; otherwise Active.
    Identity attributes (semester, study_program, course_level, instructor)
    are left unset — they will show as Needs review until filled via the UI.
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
        ("courses", "0010_testresult_percentage"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add status field with default
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="active",
                help_text="Current status of the course run",
                max_length=10,
            ),
        ),
        # Add identity attributes
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Semester identifier (e.g., 2026-WS). Format: YYYY-SS or YYYY-WS",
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
                related_name="taught_course_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        # Run data migration to set status on existing runs
        migrations.RunPython(set_existing_run_statuses, migrations.RunPython.noop),
    ]
