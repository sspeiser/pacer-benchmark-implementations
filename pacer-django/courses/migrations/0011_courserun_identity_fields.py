"""
Give course runs identity: semester, study program, course level,
assigned instructor and status.

The data migration assigns every pre-existing run a status that is a pure
function of its existing dates: *Completed* if its offering period has
already ended, otherwise *Active*. The four identity attributes are left
unset (no value is fabricated or derived); they are completed afterward
through the edit form. Nothing else - results, registrations, enrollments
or participants - is touched. The operation is idempotent: applying it
again yields the same status values and changes nothing observable.
"""

from __future__ import annotations

from django.conf import settings
from django.db import migrations, models


def set_run_status(apps, schema_editor):
    """Assign status based on whether the run's offering period has ended."""
    CourseRun = apps.get_model("courses", "CourseRun")
    from django.utils import timezone

    today = timezone.localdate()
    CourseRun.objects.filter(end_date__lt=today).update(status="completed")
    CourseRun.objects.filter(end_date__gte=today).update(status="active")


def unset_run_status(apps, schema_editor):
    """Reverse is a no-op: pre-migration runs had no status at all."""


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_testresult_points_to_percentage"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                default="",
                help_text='Four-digit year plus SS or WS, e.g. "2026-WS". Free-form for demo runs.',
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                default="",
                help_text='e.g. "BIF" or "BWI".',
                max_length=50,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                default="",
                help_text='e.g. "PRO-1" or "PRO-2".',
                max_length=50,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=models.SET_NULL,
                related_name="assigned_course_runs",
                to=settings.AUTH_USER_MODEL,
                help_text="Instructor assigned to this course run.",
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
        migrations.RunPython(set_run_status, unset_run_status),
    ]
