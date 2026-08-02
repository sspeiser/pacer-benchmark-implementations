"""
Add identity attributes and status to CourseRun.

New fields: semester, study_program, course_level, instructor, status.
Existing runs get their status backfilled (Completed if end_date passed,
Active otherwise). Identity fields are left unset so the run shows
"Needs review" until an instructor completes them via the edit form.
"""

from datetime import date

from django.conf import settings
from django.db import migrations, models


def backfill_status(apps, schema_editor):
    """Set status on existing runs based on whether their end_date has passed."""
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
        ("courses", "0010_remove_testresult_points_testresult_percentage_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add identity attribute fields (all nullable/blank)
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Semester identifier (e.g., 2026-WS). Format: YYYY-(SS|WS).",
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
                help_text="Study program for this run.",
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
                help_text="Course level for this run.",
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                help_text="Assigned instructor/supervisor for this run.",
                null=True,
                on_delete=models.SET_NULL,
                related_name="taught_course_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="active",
                help_text="Status of this course run.",
                max_length=10,
            ),
        ),
        # Backfill status on existing runs
        migrations.RunPython(backfill_status, migrations.RunPython.noop),
    ]
