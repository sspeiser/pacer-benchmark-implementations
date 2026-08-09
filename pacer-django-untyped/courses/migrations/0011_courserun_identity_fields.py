"""
Give CourseRun identity attributes and a status.

Adds semester, study program, course level and assigned instructor as unset
identity attributes (all blank), plus a status that the data migration derives
from the run's existing schedule: a run whose offering period has already ended
is Completed, everything else is Active. No identity value is fabricated; the
real values are entered through the edit form afterwards.

The data step is a pure function of the run's start and end dates and is
idempotent: re-running it recomputes the same statuses for unchanged dates and
touches nothing else (results, registrations, enrollments are never altered).
"""

from datetime import date

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def set_initial_status(apps, schema_editor):
    """
    Set status from the run's schedule: Completed once the offering period
    (end date) has passed, otherwise Active.

    Re-running is a no-op for runs whose status already matches.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    today = date.today()
    for course_run in CourseRun.objects.all().iterator():
        if course_run.end_date < today:
            status = "completed"
        else:
            status = "active"
        if course_run.status != status:
            CourseRun.objects.filter(pk=course_run.pk).update(status=status)


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_testresult_percentage"),
    ]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                default="",
                help_text="e.g. 2026-WS (four-digit year, hyphen, SS or WS)",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                choices=[("BIF", "BIF"), ("BWI", "BWI")],
                default="",
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                default="",
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="instructed_course_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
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
                max_length=20,
            ),
        ),
        migrations.RunPython(set_initial_status, noop),
    ]
