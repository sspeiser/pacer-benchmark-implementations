"""
Add identity attributes to CourseRun: semester, study_program, course_level,
instructor, and status. Set status for pre-existing runs based on dates.
"""

from django.db import migrations, models
import django.db.models


def set_status_for_existing_runs(apps, schema_editor):
    """
    Assign every pre-existing run a status of Completed if its end_date has
    already passed, otherwise Active. Leaves the four identity attributes unset.
    """
    from django.utils import timezone

    CourseRun = apps.get_model("courses", "CourseRun")
    now = timezone.now()

    completed = CourseRun.objects.filter(
        status="",  # only rows that haven't been set yet (default is 'active' but migration adds with no default for data mig)
        end_date__lt=now.date(),
    ).update(status="completed")

    active = CourseRun.objects.filter(
        status="",
        end_date__gte=now.date(),
    ).update(status="active")

    print(f"Migration: {completed} run(s) set to Completed, {active} run(s) set to Active.")


def reverse_status(apps, schema_editor):
    """Reverse: reset status to empty."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_testresult_percentage"),
        ("accounts", "0001_initial"),
    ]

    operations = [
        # Add identity fields
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="Semester identifier (e.g., 2026-WS)",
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
                help_text="Assigned instructor for this run",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="supervised_course_runs",
                to="accounts.User",
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                blank=True,
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="",
                max_length=10,
            ),
        ),
        # Data migration: set status for existing runs
        migrations.RunPython(set_status_for_existing_runs, reverse_status),
        # Now set the proper default for future rows
        migrations.AlterField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="active",
                max_length=10,
            ),
        ),
    ]
