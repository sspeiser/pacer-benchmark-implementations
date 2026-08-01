"""Add identity attributes and status to CourseRun.

Pre-existing runs get their status set based on end_date:
- Completed if end_date has already passed
- Active otherwise
Identity attributes (semester, study_program, course_level, instructor) are left
unset — they start as Needs review until filled in via the edit form.
"""

from __future__ import annotations

from django.conf import settings
from django.db import migrations, models
from django.utils import timezone


def set_status_for_existing_runs(apps, schema_editor):
    """Set status for existing runs: Completed if ended, Active otherwise."""
    CourseRun = apps.get_model("courses", "CourseRun")
    now = timezone.now()
    for run in CourseRun.objects.all():
        if run.end_date < now.date():
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_testresult_score_from_points"),
    ]

    operations = [
        # Add identity attributes (all nullable, no fabrications)
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="Semester identifier (e.g., 2026-WS, 2026-SS)",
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
                on_delete=models.SET_NULL,
                related_name="assigned_course_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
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
        # Set status based on end_date
        migrations.RunPython(
            set_status_for_existing_runs,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
