"""
Migration to add identity-bearing attributes to CourseRun.

Adds: semester, study_program, course_level, instructor, status.

For existing runs:
- Sets status to 'completed' if end_date < today, else 'active'
- Leaves semester, study_program, course_level, instructor as NULL (Needs review)
- Does not alter any enrollments, registrations, results, or participants
"""

from django.db import migrations, models


def set_initial_status(apps, schema_editor):
    """
    Set status for existing CourseRun instances.

    Runs whose end_date has already passed get 'completed', others get 'active'.
    All other identity fields remain NULL.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    from django.utils import timezone

    now = timezone.now().date()

    # Set Completed for runs whose end_date < today
    CourseRun.objects.filter(end_date__lt=now).update(status="completed")

    # Set Active for all remaining (those with end_date >= today)
    CourseRun.objects.filter(end_date__gte=now).update(status="active")


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_points_to_percentage"),
        ("accounts", "0001_initial"),
    ]

    operations = [
        # Add new identity fields (all nullable except status which has default)
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="Semester identifier, e.g., 2026-WS or 2026-SS",
                max_length=9,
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
                help_text="Assigned instructor/supervisor for this run",
                null=True,
                on_delete=models.SET_NULL,
                related_name="taught_course_runs",
                to="accounts.User",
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
        # Set initial status for existing runs
        migrations.RunPython(set_initial_status),
    ]
