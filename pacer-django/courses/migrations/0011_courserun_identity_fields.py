"""
Migration to add identity attributes and status to CourseRun.

Adds semester, study_program, course_level, instructor, and status fields.
For existing runs: sets status based on whether end_date has passed (Completed vs Active).
Leaves identity attributes unset — they will be filled through the edit form.
"""

from django.db import migrations, models
import django.db.models.deletion


def set_status_for_existing_runs(apps, schema_editor):
    """
    Set status for existing CourseRun records based on their end_date.

    - If end_date has already passed (before now), status is Completed.
    - Otherwise, status is Active.
    """
    from django.utils import timezone
    
    CourseRun = apps.get_model("courses", "CourseRun")
    # Compare just dates since end_date is DateField
    today = timezone.now().date()
    
    for run in CourseRun.objects.all():
        if run.end_date < today:
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


def reverse_set_status(apps, schema_editor):
    """Clear status on reverse."""
    CourseRun = apps.get_model("courses", "CourseRun")
    CourseRun.objects.all().update(status=None)


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_testresult_points_to_percentage"),
        ("accounts", "0001_initial"),
    ]

    operations = [
        # Add new fields with null support for backward compatibility
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Semester identifier (e.g. 2026-WS, 2026-SS)",
                max_length=20,
                null=True,
            ),
            preserve_default=False,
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
                related_name="supervised_runs",
                to="accounts.user",
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                blank=True,
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default=None,
                help_text='Run status: Active (ongoing), Completed (finished), or Demo (sample)',
                max_length=10,
                null=True,
            ),
        ),
        # Set status for existing runs based on dates
        migrations.RunPython(
            set_status_for_existing_runs,
            reverse_set_status,
        ),
    ]
