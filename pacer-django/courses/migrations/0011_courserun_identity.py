"""
Give course runs identity attributes and a lifecycle status.

Adds semester, study program, course level, assigned instructor and a status
to every course run. Existing runs keep their title and their dates untouched;
the four identity attributes are left unset so they surface as "Needs review"
until a person completes them through the edit form. The status is derived as a
pure function of the run's existing end date: a run whose offering period has
already ended is marked *Completed*, every other run is marked *Active*.

The data step only fills runs whose status is still NULL, so running it a second
time changes nothing observable. No result, registration, enrollment or
participant record is altered.
"""

from __future__ import annotations

from datetime import date

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def set_run_status(apps, schema_editor):
    """Assign a status to pre-existing runs from their end date (idempotent)."""
    CourseRun = apps.get_model("courses", "CourseRun")
    today = date.today()
    for course_run in CourseRun.objects.filter(status__isnull=True):
        course_run.status = "completed" if course_run.end_date < today else "active"
        course_run.save(update_fields=["status"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_testresult_points_to_percentage"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text='e.g., "2026-WS" or "2026-SS"',
                max_length=20,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                choices=[("BIF", "BIF"), ("BWI", "BWI")],
                help_text="Study program of this run (e.g., BIF, BWI)",
                max_length=20,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                help_text="Course level of this run (e.g., PRO-1, PRO-2)",
                max_length=20,
                null=True,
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
                related_name="assigned_course_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                help_text="Lifecycle status of this run",
                max_length=20,
                null=True,
            ),
        ),
        migrations.RunPython(set_run_status, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="active",
                help_text="Lifecycle status of this run",
                max_length=20,
            ),
        ),
    ]
