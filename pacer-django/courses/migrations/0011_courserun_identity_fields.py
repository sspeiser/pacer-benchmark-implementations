"""
Migration: Add identity attributes and status to CourseRun.

This migration:
1. Adds semester, study_program, course_level (identity fields) - all nullable
2. Adds instructor FK to User (nullable)
3. Adds status field (active/completed/demo) with default active
4. Sets pre-existing runs' status based on their dates:
   - If end_date is in the past -> Completed
   - Otherwise -> Active
5. Leaves identity attributes unset for pre-existing runs
6. Is idempotent — safe to run multiple times
"""

from django.db import migrations, models
import django.db.models.deletion
from django.conf import settings
from django.utils import timezone


def set_initial_status(apps, schema_editor):
    """
    Set status on existing CourseRuns based on their end_date.
    
    If the run has no status field yet (hasn't been migrated), set it:
    - Completed if end_date is in the past
    - Active otherwise
    
    This function is idempotent — runs that already have a status are not changed.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    
    now = timezone.now()
    
    # Get all runs that need updating (null or empty status)
    runs_to_update = list(CourseRun.objects.filter(
        models.Q(status="") | models.Q(status__isnull=True)
    ))
    
    for run in runs_to_update:
        if run.end_date < now.date():
            run.status = "completed"
        else:
            run.status = "active"
        run.save()


def reverse_migration(apps, schema_editor):
    """Reverse: remove the new fields."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_convert_points_to_percentage"),
        ("accounts", "0001_initial"),
    ]

    operations = [
        # Add semester field (nullable)
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                max_length=20,
                null=True,
                help_text="Semester identifier (e.g., 2026-WS)",
            ),
        ),
        # Add study_program field (nullable)
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                max_length=10,
                null=True,
                choices=[("BIF", "BIF"), ("BWI", "BWI")],
            ),
        ),
        # Add course_level field (nullable)
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                max_length=10,
                null=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
            ),
        ),
        # Add instructor FK (nullable)
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                to=settings.AUTH_USER_MODEL,
                related_name="assigned_course_runs",
                help_text="Assigned instructor for this run",
            ),
        ),
        # Add status field (initially nullable for migration)
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                blank=True,
                max_length=20,
                null=True,
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
            ),
        ),
        # Set status on existing runs based on dates
        migrations.RunPython(set_initial_status, reverse_migration),
        # Now make status non-nullable with default
        migrations.AlterField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="active",
                max_length=20,
            ),
        ),
    ]
