"""
Add identity fields to CourseRun and backfill status based on dates.

This migration:
- Adds semester, study_program, course_level, instructor fields (nullable, no default)
- Adds status field with 'Planning' as default
- Backfills status for existing records based on start_date/end_date vs now
- Is idempotent - safe to run multiple times
"""

from __future__ import annotations

from django.db import migrations, models
from django.utils import timezone


def backfill_courserun_status(apps, schema_editor):
    """
    Backfill the status field for existing CourseRun records.

    Rules:
        - If end_date < now: Completed
        - If start_date <= now <= end_date: Active
        - Otherwise (start_date > now): Planning
    
    New identity fields are left NULL to trigger "Needs review" in UI.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    
    now = timezone.now().date() if hasattr(timezone.now(), 'date') else timezone.now()
    
    for run in CourseRun.objects.all():
        old_status = run.status  # Will be None initially or already set
        new_status = None
        
        if run.end_date < now:
            new_status = "Completed"
        elif run.start_date <= now <= run.end_date:
            new_status = "Active"
        else:
            new_status = "Planning"
        
        # Only update if status changed (idempotency)
        if old_status != new_status:
            run.status = new_status
            run.save(update_fields=["status"])


def reverse_backfill(apps, schema_editor):
    """No-op for reversal - data safety."""
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("courses", "0010_testresult_percentage"),
    ]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="e.g., 'Fall 2025', 'Spring 2026'",
                max_length=30,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                help_text="e.g., 'Computer Science', 'Data Analytics'",
                max_length=100,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[
                    ("Introductory", "Introductory"),
                    ("Intermediate", "Intermediate"),
                    ("Advanced", "Advanced"),
                ],
                help_text="Academic level of the course run",
                max_length=20,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.CharField(
                blank=True,
                help_text="Primary instructor for this run",
                max_length=255,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[
                    ("Planning", "Planning"),
                    ("Active", "Active"),
                    ("Completed", "Completed"),
                    ("Archived", "Archived"),
                ],
                default="Planning",
                help_text="Current status of the course run",
                max_length=20,
            ),
        ),
        migrations.RunPython(backfill_courserun_status, reverse_backfill),
    ]
