from __future__ import annotations

from datetime import date

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def set_existing_run_statuses(apps, schema_editor):
    CourseRun = apps.get_model("courses", "CourseRun")
    today = date.today()
    CourseRun.objects.filter(end_date__lt=today).update(status="completed")
    CourseRun.objects.filter(end_date__gte=today).update(status="active")


class Migration(migrations.Migration):
    dependencies = [("courses", "0010_testresult_percentage")]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(blank=True, max_length=7, null=True),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(blank=True, choices=[("BIF", "BIF"), ("BWI", "BWI")], max_length=10, null=True),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(blank=True, choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")], max_length=10, null=True),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="supervised_course_runs", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")], default="active", max_length=10),
        ),
        migrations.RunPython(set_existing_run_statuses, migrations.RunPython.noop),
    ]
