"""
Add identity attributes and status to CourseRun.

Adds semester, study_program, course_level, instructor FK, and status fields.
Pre-existing runs get their status derived from end_date (Completed if past, Active otherwise).
Identity attributes are left unset so they show "Needs review" until filled via the UI.
"""

from datetime import datetime

from django.conf import settings
from django.db import migrations, models
import django.utils.timezone


def set_initial_status(apps, schema_editor):
    """Set status on pre-existing runs: Completed if end_date already passed, else Active."""
    CourseRun = apps.get_model("courses", "CourseRun")
    now = django.utils.timezone.now().date()
    for run in CourseRun.objects.all():
        if run.end_date < now:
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
        # Add new fields
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="Semester identifier, e.g. 2026-WS",
                max_length=10,
                null=True,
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
                null=True,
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
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                help_text="Assigned instructor for this run",
                null=True,
                on_delete=models.SET_NULL,
                related_name="instructed_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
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
        # Data migration: derive status for pre-existing runs
        migrations.RunPython(set_initial_status, migrations.RunPython.noop),
    ]
