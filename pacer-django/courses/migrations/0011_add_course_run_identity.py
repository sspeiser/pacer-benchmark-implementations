"""
Migration 0011 — Course runs become identity-bearing, addressable entities.

Adds the four identity attributes (semester, study_program, course_level,
instructor) and a status field to the CourseRun model. Existing runs are
migrated with status derived from their end_date, other attributes null.
"""

from __future__ import annotations

from django.db import migrations, models
import django.utils.timezone


def set_status_for_existing_runs(apps, schema_editor):
    """
    Set status for pre-existing course runs:
    - Completed if the run's end_date has passed
    - Active otherwise
    
    Leaves semester, study_program, course_level, and instructor unset.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    now = django.utils.timezone.now().date()

    for run in CourseRun.objects.all():
        if run.end_date < now:
            run.status = "completed"
        else:
            run.status = "active"
        # Leave other identity attributes as None (Needs review)
        run.save(update_fields=["status"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_convert_points_to_percentage"),
        ("accounts", "0001_initial"),
    ]

    operations = [
        # Add new nullable identity fields
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="Semester identifier, e.g. 2026-WS or 2026-SS",
                max_length=50,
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
                help_text="Instructor assigned to supervise this run",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="taught_course_runs",
                to="accounts.user",
            ),
        ),
        # Status field has a default so it's not nullable
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="active",
                help_text="Current status of this course run",
                max_length=10,
            ),
        ),
        # Run data migration to set status based on dates
        migrations.RunPython(set_status_for_existing_runs, migrations.RunPython.noop),
    ]
