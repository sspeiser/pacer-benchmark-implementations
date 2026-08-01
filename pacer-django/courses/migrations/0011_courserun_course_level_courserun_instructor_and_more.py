"""
Give course runs identity attributes and a status.

Adds semester, study program, course level, assigned instructor and status to
CourseRun, and assigns every pre-existing run a status of ``completed`` if its
scheduled offering period has already ended, otherwise ``active`` — a rule that
is a pure function of the run's existing start and end dates and tied to no
particular dataset.

The four identity attributes (semester, study program, course level,
instructor) are left unset; the migration fabricates no value and derives none
from data that does not determine it. The free-text title is kept untouched.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.utils import timezone


def set_initial_status(apps, schema_editor):
    CourseRun = apps.get_model("courses", "CourseRun")
    today = timezone.localdate()
    CourseRun.objects.filter(end_date__lt=today).update(status="completed")


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_testresult_points_to_percentage"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                help_text="Instructor supervising this course run",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="assigned_course_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text='Semester in the form "2026-WS" or "2026-SS" (enforced on the form)',
                max_length=20,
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
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                choices=[("BIF", "BIF"), ("BWI", "BWI")],
                max_length=10,
            ),
        ),
        migrations.RunPython(
            set_initial_status, reverse_code=migrations.RunPython.noop
        ),
    ]
