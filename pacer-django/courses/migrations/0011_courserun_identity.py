"""
Migration 0011: Add identity attributes and status to CourseRun.

Fields added to CourseRun:
  - semester          CharField (blank, max_length=7)
  - study_program     CharField with choices BIF / BWI (blank)
  - course_level      CharField with choices PRO-1 / PRO-2 (blank)
  - instructor        ForeignKey to User, null allowed
  - status            CharField with choices active/completed/demo (default 'active')

Data migration:
  - Sets status = 'completed' for runs whose end_date is before today
  - Leaves semester, study_program, course_level, instructor blank/null

This migration is idempotent: re-running it does not change observable state.
Recorded results, registrations, enrollments and participants are untouched.
"""

import datetime

from django.db import migrations, models


def set_status_from_dates(apps, _schema_editor):
    """Set status on existing runs: Completed if end_date in the past, else Active."""
    CourseRun = apps.get_model("courses", "CourseRun")
    today = datetime.date.today()
    # Set all runs whose end_date is before today to 'completed'
    CourseRun.objects.filter(end_date__lt=today).update(status="completed")


def reverse_set_status(apps, schema_editor):
    """Reverse data migration: does nothing (status defaults to active)."""
    pass  # Status is a CharField with default; reverting is non-destructive.


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0001_initial"),
        ("courses", "0010_convert_points_to_percentage"),
    ]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[
                    ("active", "Active"),
                    ("completed", "Completed"),
                    ("demo", "Demo"),
                ],
                default="active",
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Format: YYYY-SS or YYYY-WS (e.g. 2026-WS)",
                max_length=7,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                choices=[("BIF", "BIF"), ("BWI", "BWI")],
                default="",
                max_length=5,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                default="",
                max_length=5,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=models.deletion.SET_NULL,
                related_name="instructor_course_runs",
                to="accounts.user",
            ),
        ),
        migrations.RunPython(set_status_from_dates, reverse_set_status),
    ]
