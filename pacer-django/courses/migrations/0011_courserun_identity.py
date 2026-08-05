from __future__ import annotations

from datetime import date

from django.conf import settings
from django.db import migrations, models


def set_existing_run_statuses(apps, schema_editor):
    CourseRun = apps.get_model("courses", "CourseRun")
    CourseRun.objects.filter(end_date__lt=date.today()).update(status="completed")


class Migration(migrations.Migration):
    dependencies = [("courses", "0010_testresult_percentage")]

    operations = [
        migrations.AddField(
            model_name="courserun", name="semester",
            field=models.CharField(max_length=7, null=True, blank=True),
        ),
        migrations.AddField(
            model_name="courserun", name="study_program",
            field=models.CharField(max_length=20, null=True, blank=True),
        ),
        migrations.AddField(
            model_name="courserun", name="course_level",
            field=models.CharField(max_length=20, null=True, blank=True),
        ),
        migrations.AddField(
            model_name="courserun", name="instructor",
            field=models.ForeignKey(null=True, blank=True, on_delete=models.SET_NULL, related_name="supervised_course_runs", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name="courserun", name="status",
            field=models.CharField(max_length=10, choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")], default="active"),
        ),
        migrations.RunPython(set_existing_run_statuses, migrations.RunPython.noop),
    ]
