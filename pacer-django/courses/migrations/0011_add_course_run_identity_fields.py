"""
Add identity-bearing fields to CourseRun model.

Course runs gain semester, study_program, course_level, instructor, and status
fields. Existing runs get their status set based on whether their scheduled
offering period has ended; identity attributes are left unset (Needs review).
"""

from __future__ import annotations

from django.db import migrations, models
import django.utils.timezone


def assign_status_to_existing_runs(apps, schema_editor):
    """
    Assign status to existing course runs.

    - Completed: end_date has already passed (as of now)
    - Active: otherwise
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    now = django.utils.timezone.now()

    for run in CourseRun.objects.all():
        if run.end_date and run.end_date < now.date():
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


def reverse_assign_status(apps, schema_editor):
    """Reverse migration — reset status to empty."""
    CourseRun = apps.get_model("courses", "CourseRun")
    CourseRun.objects.update(status="")


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_testresult_points_to_percentage"),
        ("accounts", "0001_initial"),
    ]

    operations = [
        # Add new fields to CourseRun
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="e.g. 2026-SS, 2026-WS",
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
                max_length=20,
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
                on_delete=models.PROTECT,
                related_name="supervised_course_runs",
                to="accounts.user",
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                blank=True,
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="",
                max_length=20,
            ),
        ),
        # Assign status to existing runs based on end_date
        migrations.RunPython(assign_status_to_existing_runs, reverse_code=reverse_assign_status),
    ]
