"""
Migration to add identity-bearing fields to CourseRun.

Adds: semester, study_program, course_level, instructor, status
Sets existing runs' status based on whether their end_date has passed.
Leaves other identity attributes unset (Needs review).
"""

from __future__ import annotations

from datetime import date

from django.conf import settings
from django.db import migrations, models
import django.utils.timezone


def set_run_statuses(apps, schema_editor):
    """
    Set status for existing CourseRun instances.
    - Completed if end_date has passed (is in the past)
    - Active otherwise
    Leaves other identity attributes unset.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    now = django.utils.timezone.now().date()
    for run in CourseRun.objects.all():
        if run.end_date < now:
            run.status = "completed"
        else:
            run.status = "active"
        # Don't set semester, study_program, course_level, instructor - they stay NULL


def reverse_statuses(apps, schema_editor):
    """Reverse is a no-op — we don't know the original state."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0011_alter_material_material_type_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add new identity fields to CourseRun
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                default="",
                help_text="e.g., 2026-SS or 2026-WS",
                max_length=7,
            ),
            preserve_default=False,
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
            preserve_default=False,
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
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=models.SET_NULL,
                related_name="supervised_course_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="active",
                max_length=10,
            ),
        ),
        # Set status for existing runs based on end_date
        migrations.RunPython(set_run_statuses, reverse_code=reverse_statuses),
    ]
