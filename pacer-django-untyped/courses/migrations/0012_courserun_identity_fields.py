"""
Migration adding identity-bearing attributes to CourseRun.

Adds semester, study_program, course_level, instructor, and status fields.
Sets initial status for existing runs (Completed if end_date has passed, else Active).
Leaves identity attributes unset (Needs review) for person to complete via UI.
"""

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def set_default_status(apps, schema_editor):
    """
    Set status for existing runs based on their end_date.
    
    If the run's offering period has ended (end_date < now), mark as Completed.
    Otherwise, mark as Active.
    
    Leaves semester, study_program, course_level, and instructor unset.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    from django.utils import timezone

    now = timezone.now().date()
    for run in CourseRun.objects.all():
        # Only set status if it's not already set (for idempotency)
        # But since this is adding a new field with default='active', all runs should have 'active'
        # We need to update based on end_date logic
        if run.end_date < now:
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
        # Add semester field
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="Semester identifier, e.g. '2026-WS' or '2026-SS'",
                max_length=20,
                null=True,
            ),
        ),
        # Add study_program field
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
        # Add course_level field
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
        # Add instructor field (FK to User)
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
        # Add status field with default Active (will be updated by data migration)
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
        # Set correct initial status based on end_date
        migrations.RunPython(set_default_status, migrations.RunPython.noop),
    ]
