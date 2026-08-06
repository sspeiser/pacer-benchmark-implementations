# Generated migration: add identity attributes and status to CourseRun

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_convert_points_to_percentage"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add semester field
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True, default="", max_length=7
            ),
        ),
        # Add study_program field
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
        # Add course_level field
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
        # Add instructor ForeignKey
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="instructor_courseruns",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        # Add status with default 'active'
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="active", max_length=10,
            ),
        ),
    ]
