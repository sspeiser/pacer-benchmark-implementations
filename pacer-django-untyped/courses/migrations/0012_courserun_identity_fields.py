"""
Migration: Course runs become identity-bearing entities.

Adds semester, study_program, course_level, instructor (FK), and status fields
to CourseRun. Sets status for existing runs based on end_date.
Leaves identity attributes unset so every pre-existing run shows Needs review.
"""

from django.conf import settings
import django.db.models.deletion
from django.db import migrations, models


def set_status_for_existing_runs(apps, schema_editor):
    """
    Set status for existing CourseRuns.
    
    - If end_date has passed -> Completed
    - Otherwise -> Active
    
    Leaves semester, study_program, course_level, instructor unset (NULL).
    """
    from django.utils import timezone
    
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
        ("courses", "0011_convert_points_to_percentages"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add new fields with null/blank defaults
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="Semester in format YYYY-SS or YYYY-WS, e.g. 2026-WS",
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
                help_text="Instructor assigned to supervise this run",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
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
                help_text="Status of this course run",
                max_length=10,
            ),
        ),
        # Set status for existing runs based on end_date
        migrations.RunPython(set_status_for_existing_runs, migrations.RunPython.noop),
    ]
