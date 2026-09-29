"""
Add identity attributes and status to CourseRun.

Pre-existing runs get a status derived purely from their dates (Completed if
the offering period has ended, otherwise Active) and leave the four identity
attributes (semester, study program, course level, instructor) unset — no
value is fabricated or derived.
"""

from __future__ import annotations

from datetime import date

from django.conf import settings
from django.db import migrations, models


def assign_status(apps, schema_editor):
    CourseRun = apps.get_model("courses", "CourseRun")
    today = date.today()
    CourseRun.objects.filter(end_date__lt=today).update(status="completed")
    CourseRun.objects.filter(end_date__gte=today).update(status="active")


class Migration(migrations.Migration):
    dependencies = [
        ("courses", "0010_testresult_points_to_percentage"),
    ]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(blank=True, default="", max_length=20),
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
                on_delete=models.deletion.SET_NULL,
                related_name="assigned_course_runs",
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
        migrations.RunPython(assign_status, migrations.RunPython.noop),
    ]
