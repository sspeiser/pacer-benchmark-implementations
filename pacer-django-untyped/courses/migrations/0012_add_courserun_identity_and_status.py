"""
Migration to add identity attributes and status to CourseRun.

New fields:
- semester: text matching YYYY-SS or YYYY-WS format (nullable)
- study_program: BIF or BWI (nullable)
- course_level: PRO-1 or PRO-2 (nullable)
- instructor: ForeignKey to User, nullable
- status: active/completed/demo with default active

Data migration: Sets status on existing runs based on end_date.
Runs whose end_date is in the past get "completed", others get "active".
"""

import datetime

from django.conf import settings
from django.db import migrations, models


def set_status_on_existing_runs(apps, schema_editor):
    """Set status for existing course runs based on their end dates."""
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "UPDATE course_runs SET status = 'completed' WHERE end_date < date('now')"
        )
        cursor.execute(
            "UPDATE course_runs SET status = 'active' "
            "WHERE status != 'completed'"
        )


def set_status_on_existing_runs_reverse(apps, schema_editor):
    """Cannot recover original value -- no-op."""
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
            field=models.CharField(
                blank=True,
                help_text="Semester in format YYYY-SS or YYYY-WS",
                max_length=7,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="active",
                help_text="Current status of the course run",
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                choices=[("BIF", "BIF"), ("BWI", "BWI")],
                help_text="Study program (BIF, BWI)",
                max_length=5,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                default=None,
                help_text="Assigned instructor for this course run",
                null=True,
                on_delete=models.SET_NULL,
                related_name="instructored_courseruns",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                help_text="Course level (PRO-1, PRO-2)",
                max_length=5,
                null=True,
            ),
        ),
        migrations.RunPython(
            set_status_on_existing_runs,
            set_status_on_existing_runs_reverse,
        ),
    ]
