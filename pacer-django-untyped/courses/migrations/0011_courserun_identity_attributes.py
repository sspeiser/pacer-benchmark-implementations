"""
Give CourseRun identity attributes and a lifecycle status.

Adds semester, study program, course level and assigned instructor to
CourseRun, plus a status field. Every pre-existing run is assigned a
status of Completed if its scheduled offering period has already ended,
otherwise Active -- a pure function of the run's existing start and end
dates. The identity attributes are left unset (Needs review) so a person
can complete them through the edit form; nothing is fabricated or derived
from data that does not determine it, and no recorded result,
registration, enrollment or participant is touched.
"""

from datetime import date

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def assign_initial_statuses(apps, schema_editor):
    CourseRun = apps.get_model("courses", "CourseRun")
    today = date.today()
    for course_run in CourseRun.objects.all().iterator():
        if course_run.end_date < today:
            course_run.status = "completed"
        else:
            course_run.status = "active"
        course_run.save(update_fields=["status"])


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
                help_text='Semester in the form "2026-WS" or "2026-SS"',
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
                help_text="Study program this run belongs to",
                max_length=20,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                help_text="Course level of this run",
                max_length=20,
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
                related_name="supervised_course_runs",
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
                help_text="Lifecycle status of this run",
                max_length=20,
            ),
        ),
        migrations.RunPython(assign_initial_statuses, migrations.RunPython.noop),
    ]
