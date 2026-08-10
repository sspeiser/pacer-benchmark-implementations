import datetime

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def set_existing_statuses(apps, schema_editor):
    CourseRun = apps.get_model("courses", "CourseRun")
    today = datetime.date.today()
    CourseRun.objects.filter(status__isnull=True, end_date__lt=today).update(
        status="completed"
    )
    CourseRun.objects.filter(status__isnull=True).update(status="active")


def unset_statuses(apps, schema_editor):
    CourseRun = apps.get_model("courses", "CourseRun")
    CourseRun.objects.update(status=None)


class Migration(migrations.Migration):
    dependencies = [
        ("courses", "0010_test_results_percentage"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                max_length=20,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="supervised_course_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(blank=True, max_length=20, null=True),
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
                max_length=20,
                null=True,
            ),
        ),
        migrations.RunPython(set_existing_statuses, unset_statuses),
        migrations.AlterField(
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
    ]
