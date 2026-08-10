from __future__ import annotations

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.utils import timezone


def set_initial_status(apps, schema_editor):
    """
    Set status for pre-existing runs from their dates alone:
    Completed if the offering period has already ended, otherwise Active.

    Identity attributes (semester, study program, course level, instructor)
    are deliberately left unset; they are entered later through the UI.
    Idempotent: re-running produces the same result.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    today = timezone.localdate()
    CourseRun.objects.filter(end_date__lt=today).update(status="completed")
    CourseRun.objects.filter(end_date__gte=today).update(status="active")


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
                help_text='e.g., "2026-WS" (format enforced except for demo runs)',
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
                help_text="Assigned instructor supervising this run",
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
                max_length=10,
            ),
        ),
        migrations.AlterField(
            model_name="courserun",
            name="title",
            field=models.CharField(
                help_text='e.g., "2026-WS_BIF_PRO-1"', max_length=255
            ),
        ),
        migrations.RunPython(set_initial_status, migrations.RunPython.noop),
    ]
