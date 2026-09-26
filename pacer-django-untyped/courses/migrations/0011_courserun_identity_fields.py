"""
Migration that adds identity-bearing fields to CourseRun.

Adds: semester, study_program, course_level, instructor, status.
Sets status based on end_date for existing runs (Completed if past, Active otherwise).
Leaves identity attributes unset for existing runs (they will show as Needs review).
"""

from django.conf import settings
from django.db import migrations, models
import django.utils.timezone


def set_initial_status(apps, schema_editor):
    """
    Set status for existing CourseRun instances based on end_date.
    
    - Completed if end_date is in the past
    - Active otherwise
    
    Leaves identity attributes (semester, study_program, course_level, instructor) as NULL.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    now = django.utils.timezone.now().date()

    for run in CourseRun.objects.all():
        if run.end_date and run.end_date < now:
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


def reverse_status(apps, schema_editor):
    """Reverse is a no-op - migration should be idempotent."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_points_to_percentage"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="e.g., '2026-WS' or '2026-SS'",
                max_length=9,
                null=True,
            ),
        ),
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
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=models.SET_NULL,
                related_name="taught_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="active",
                max_length=10,
            ),
        ),
        # Data migration for existing runs
        migrations.RunPython(set_initial_status, reverse_code=reverse_status),
    ]
