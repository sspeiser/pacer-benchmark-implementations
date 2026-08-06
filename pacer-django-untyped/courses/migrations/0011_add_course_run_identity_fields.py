"""
Add identity-bearing fields to CourseRun model.

Adds semester, study_program, course_level, instructor, and status fields.
Sets status based on whether the run's scheduled period has ended.
Leaves all other identity attributes unset (NULL).
"""

from datetime import date

from django.conf import settings
from django.db import migrations, models
import django.utils.timezone


def assign_status_to_existing_runs(apps, schema_editor):
    """
    Assign status to pre-existing runs based on whether their end_date has passed.
    Completed if the scheduled offering period has already ended, otherwise Active.
    Leaves semester, study_program, course_level, instructor unset (NULL).
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    now = django.utils.timezone.now().date()

    for run in CourseRun.objects.all():
        if run.end_date < now:
            run.status = "completed"
        else:
            run.status = "active"
        # Leave identity attributes unset - they will show as Needs review
        run.save(update_fields=["status"])


def reverse_status(apps, schema_editor):
    """Reverse is a no-op for data since we can't meaningfully undo."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_convert_points_to_percentage"),
    ]

    operations = [
        # Add the new fields
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="Semester identifier (e.g. 2026-WS)",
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
                on_delete=django.db.models.SET_NULL,
                related_name="instructed_course_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="active",
                help_text="Status of this course run",
                max_length=20,
            ),
        ),
        # Run data migration to set status based on end_date
        migrations.RunPython(
            code=assign_status_to_existing_runs,
            reverse_code=reverse_status,
        ),
    ]
