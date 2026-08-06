"""
Add identity-bearing fields to CourseRun.

Adds semester, study_program, course_level, instructor, and status fields.
Existing runs get their status set based on end_date (Completed if past, Active otherwise).
Identity attributes are left unset so they show as "Needs review" until filled via UI.
"""

from __future__ import annotations

import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


def set_status_for_existing_runs(apps, schema_editor):
    """
    Set status for pre-existing runs:
    - Completed if end_date is in the past
    - Active otherwise
    
    Does NOT fabricate any identity attributes (semester, study_program, course_level, instructor).
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    
    now = django.utils.timezone.now().date()
    
    for run in CourseRun.objects.all():
        if run.end_date is not None and run.end_date < now:
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


def reverse_set_status(apps, schema_editor):
    """Reverse is a no-op — we can't reliably determine original state."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_testresult_points_to_percentage"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add semester field
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="e.g., 2026-WS, 2026-SS",
                max_length=9,
                null=True,
            ),
        ),
        # Add study_program field
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                choices=[("BIF", "BIF"), ("BWI", "BWI")],
                max_length=10,
                null=True,
            ),
        ),
        # Add course_level field
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                max_length=10,
                null=True,
            ),
        ),
        # Add instructor FK field
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                help_text="The instructor assigned to supervise this run",
                null=True,
                on_delete=models.SET_NULL,
                related_name="assigned_course_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        # Add status field
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                default="active",
                max_length=10,
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
            ),
        ),
        # Data migration to set status based on end_date for pre-existing runs
        migrations.RunPython(set_status_for_existing_runs, reverse_code=reverse_set_status),
    ]
