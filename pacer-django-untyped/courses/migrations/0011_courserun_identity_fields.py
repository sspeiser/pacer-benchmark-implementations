"""
Migration to add identity-bearing attributes to CourseRun.

Adds semester, study_program, course_level, instructor (FK to User), and status fields.
Sets existing runs' status based on whether their end_date has passed, leaving identity
attributes unset so they show "Needs review" until manually filled through the UI.
"""

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion

SEMESTER_VALID_RE = r"^\d{4}-(SS|WS)$"


def migrate_forward(apps, schema_editor):
    """
    Add identity fields and set status for existing runs.
    
    - Status is computed: 'completed' if end_date < now, else 'active'.
    - semester, study_program, course_level, instructor are left unset (NULL).
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    from django.utils import timezone

    for run in CourseRun.objects.all():
        if run.end_date < timezone.now().date():
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_convert_points_to_percentage"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add new fields to CourseRun
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                max_length=20,
                help_text="Semester in format YYYY-SS or YYYY-WS (e.g. 2026-WS)",
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                choices=[("BIF", "BIF"), ("BWI", "BWI")],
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
                related_name="supervised_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                default="active",
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                max_length=10,
            ),
        ),
        # Set status for existing runs based on whether end_date has passed
        migrations.RunPython(migrate_forward, elidable=True),
    ]
