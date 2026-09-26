"""
Add identity fields to CourseRun model.

Adds semester, study_program, course_level, instructor (FK), and status fields
to the CourseRun model. Sets status for existing runs: Completed if end_date
is in the past, Active otherwise. Leaves identity attributes unset so existing
runs show "Needs review" until edited through the UI.
"""

from __future__ import annotations

from datetime import date

from django.conf import settings
from django.db import migrations, models
import django.utils.timezone as timezone


def set_run_status(apps, schema_editor):
    """Set status for existing runs: Completed if end_date has passed, Active otherwise."""
    CourseRun = apps.get_model("courses", "CourseRun")
    today = date.today()
    for run in CourseRun.objects.all():
        if run.end_date and run.end_date < today:
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0011_alter_material_material_type_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add semester field (nullable CharField)
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                max_length=20,
                null=True,
                help_text="Semester in format YYYY-SS or YYYY-WS (e.g. 2026-WS)",
            ),
        ),
        # Add study_program field (nullable CharField with choices)
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                max_length=10,
                null=True,
                choices=[("BIF", "BIF"), ("BWI", "BWI")],
                help_text="Study program for this course run",
            ),
        ),
        # Add course_level field (nullable CharField with choices)
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                max_length=10,
                null=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                help_text="Course level for this course run",
            ),
        ),
        # Add instructor FK (nullable ForeignKey to User)
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=models.SET_NULL,
                related_name="assigned_course_runs",
                to=settings.AUTH_USER_MODEL,
                help_text="Assigned instructor for this run",
            ),
        ),
        # Add status field (with default 'active')
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                default="active",
                max_length=10,
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                help_text="Current status of the course run",
            ),
        ),
        # Set status based on existing end dates
        migrations.RunPython(set_run_status, migrations.RunPython.noop),
    ]
