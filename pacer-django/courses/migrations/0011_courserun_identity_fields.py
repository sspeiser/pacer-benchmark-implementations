"""
Migration to add identity-bearing fields to CourseRun.

Adds semester, study_program, course_level, instructor (FK), and status fields.
Sets status for existing runs based on whether their end_date has passed.
Leaves the four identity attributes unset (null) — they are entered through UI.
"""

from django.db import migrations, models
import django.db.models.deletion
from datetime import date


SEVERAL_DAYS_AGO = None  # Will be set at runtime


def backfill_status(apps, schema_editor):
    """
    Set status for existing runs:
    - Completed if end_date < today
    - Active otherwise
    Leaves semester, study_program, course_level, instructor as null.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    today = date.today()

    # Get all existing runs and update their status
    for run in CourseRun.objects.all():
        if run.end_date < today:
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


def reverse_backfill(apps, schema_editor):
    """Reverse is a no-op — we just leave status as-is."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_testresult_points_to_percentage"),
        ("accounts", "0001_initial"),
    ]

    operations = [
        # Add new fields nullable first so we can backfill status
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                max_length=20,
                null=True,
                help_text="e.g., 2026-WS or 2026-SS",
            ),
        ),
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
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                to="accounts.user",
                related_name="supervised_course_runs",
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                default="active",
                max_length=10,
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
            ),
        ),
        # Backfill status for existing runs
        migrations.RunPython(backfill_status, reverse_backfill),
    ]
