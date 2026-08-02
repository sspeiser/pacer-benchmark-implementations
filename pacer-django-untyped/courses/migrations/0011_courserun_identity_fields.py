"""
Add identity fields to CourseRun model.

Adds semester, study_program, course_level, instructor, and status fields.
Sets status on existing runs: Completed if end_date has passed, otherwise Active.
Leaves identity attributes unset (Needs review).
"""

from datetime import date

from django.conf import settings
from django.db import migrations, models


def set_existing_run_status(apps, schema_editor):
    """
    Set status on pre-existing runs based on their end dates.

    - Completed if the scheduled offering period has already ended.
    - Active otherwise.

    Leaves semester, study_program, course_level, and instructor unset.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    today = date.today()
    for run in CourseRun.objects.all():
        if run.end_date < today:
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


def reverse_status(apps, schema_editor):
    """Reverse is a no-op — we don't need to undo the status assignment."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_remove_testresult_points_testresult_percentage_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Semester identifier (e.g., 2026-WS)",
                max_length=20,
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                choices=[("BIF", "BIF"), ("BWI", "BWI")],
                default="",
                help_text="Study program for this run",
                max_length=20,
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                default="",
                help_text="Course level for this run",
                max_length=20,
            ),
            preserve_default=False,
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
                max_length=20,
            ),
        ),
        migrations.RunPython(set_existing_run_status, reverse_code=reverse_status),
    ]
