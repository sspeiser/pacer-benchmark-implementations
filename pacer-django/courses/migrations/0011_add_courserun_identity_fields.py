"""
Add identity fields to CourseRun: semester, study_program, course_level, instructor, status.

Migration logic:
- Assigns every pre-existing run a status of *Completed* if its end_date is in the past,
  otherwise *Active*.
- Leaves semester, study_program, course_level and instructor unset (NULL).
- Is idempotent: running again changes nothing observable.
"""

from __future__ import annotations

from django.db import migrations, models
from django.utils import timezone


def backfill_status(apps, schema_editor):
    """Set status for existing runs that don't yet have one."""
    CourseRun = apps.get_model("courses", "CourseRun")
    now = timezone.now()

    for run in CourseRun.objects.filter(status=""):
        if run.end_date < now.date():
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


def reverse_backfill(apps, schema_editor):
    """Reverse — clear status from all runs."""
    CourseRun = apps.get_model("courses", "CourseRun")
    CourseRun.objects.all().update(status="")


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_testresult_points_to_percentage"),
    ]

    operations = [
        # Add new identity fields (all nullable, no fabrications)
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="Semester identifier, e.g. 2026-WS or 2026-SS (enforced except for Demo runs)",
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
                help_text="Study programme for this run",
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
                help_text="Assigned instructor / supervisor for this run",
                null=True,
                on_delete=models.SET_NULL,
                related_name="supervised_course_runs",
                to="accounts.user",
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="",
                help_text="Current status of the run",
                max_length=10,
            ),
        ),

        # Data migration: backfill status for existing runs
        migrations.RunPython(backfill_status, reverse_code=reverse_backfill),
    ]
