"""
Migration: Add identity fields to CourseRun.

Adds semester, study_program, course_level, instructor, and status fields.
Sets default status for existing runs based on whether the offering period has ended.
Leaves identity attributes unset (None) for existing runs — no fabricating values.
"""

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def set_initial_status_for_existing_runs(apps, schema_editor):
    """
    Set status for pre-existing runs: Completed if end_date has passed, else Active.
    Leaves semester, study_program, course_level, and instructor as NULL/None.
    """
    from django.utils import timezone

    CourseRun = apps.get_model("courses", "CourseRun")
    now = timezone.now().date()

    for run in CourseRun.objects.all():
        if run.end_date <= now:
            run.status = "completed"
        else:
            run.status = "active"
        # Do NOT set semester, study_program, course_level, or instructor
        # They remain NULL so the UI shows "Needs review"

    CourseRun.objects.bulk_update(CourseRun.objects.all(), ["status"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_convert_points_to_percentage"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add new identity fields to CourseRun
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="e.g., 2026-WS or 2026-SS",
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
                default=None,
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
                default=None,
                max_length=10,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                help_text="Assigned instructor/supervisor for this run",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="taught_course_runs",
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
        # Run data migration to set status for existing runs
        migrations.RunPython(
            set_initial_status_for_existing_runs,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
