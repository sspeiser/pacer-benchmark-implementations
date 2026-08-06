"""
Migration to add identity attributes and status to CourseRun.

Adds:
  - semester (CharField, blank)
  - study_program (CharField with choices BIF/BWI, blank)
  - course_level (CharField with choices PRO-1/PRO-2, blank)
  - instructor (ForeignKey to User, nullable)
  - status (CharField with choices active/completed/demo, default=active)

Data migration: sets a run's status to "completed" if its end_date is before
today, otherwise "active".  Identity attributes are left blank so the UI
displays "Needs review" for each missing value.
"""

import datetime

from django.conf import settings
from django.db import migrations, models


def set_status_for_existing_runs(apps, schema_editor):
    """Set status on existing CourseRuns based on end_date."""
    today = datetime.date.today()
    CourseRun = apps.get_model("courses", "CourseRun")

    CourseRun.objects.filter(end_date__lt=today).update(status="completed")
    CourseRun.objects.filter(
        end_date__gte=today, status=""
    ).update(status="active")


def reverse_set_status(apps, schema_editor):
    """Reverse is a no-op since we don't know the original values."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_test_result_percentage"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(blank=True, default="", help_text='e.g., "2026-WS" or "2026-SS"', max_length=7),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(blank=True, choices=[("BIF", "BIF"), ("BWI", "BWI")], default="", max_length=10),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(blank=True, choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")], default="", max_length=10),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=models.SET_NULL,
                related_name="instructor_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                blank=False,
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="active",
                help_text="Current status of this course run",
                max_length=20,
            ),
        ),
        migrations.RunPython(set_status_for_existing_runs, reverse_set_status),
    ]
