from __future__ import annotations

from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("courses", "0010_testresult_points_to_percentage"),
    ]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(blank=True, max_length=16),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=models.PROTECT,
                related_name="assigned_course_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                default="active",
                max_length=16,
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
            ),
        ),
    ]
