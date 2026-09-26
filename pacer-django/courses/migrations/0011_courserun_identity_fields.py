"""
Migration: Add identity-bearing fields to CourseRun.

Adds semester, study_program, course_level, instructor, and status fields
to make course runs identity-bearing, addressable entities.

For existing runs:
- Sets status to 'completed' if end_date has passed, 'active' otherwise
- Leaves the four identity attributes unset (NULL) — no fabricated values
- Keeps existing title untouched
"""

from datetime import date

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def set_status_for_existing_runs(apps, schema_editor):
    """
    Set the status for pre-existing runs based on their end_date.
    
    - If end_date < today: status = 'completed'
    - Otherwise: status = 'active'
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
        ("courses", "0010_convert_points_to_percentage"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add semester field
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="Semester identifier (e.g., 2026-WS)",
                max_length=20,
                null=True,
            ),
        ),
        # Add study program field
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
        # Add course level field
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
        # Add instructor field (FK to User)
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                help_text="Instructor assigned to supervise this run",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="taught_course_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        # Add status field with default 'active'
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="active",
                help_text="Current status of the course run",
                max_length=20,
            ),
        ),
        # Run data migration to set correct status based on dates
        migrations.RunPython(
            set_status_for_existing_runs,
            lambda apps, schema_editor: None,  # idempotent reverse
        ),
    ]
