"""
Migration: Add identity fields to CourseRun and populate status from dates.

This migration is idempotent - it can be run multiple times safely.
It adds four identity-bearing fields (semester, study_program, course_level, instructor)
and backfills the status field based on existing date ranges relative to current date.

Identity attributes are explicitly left NULL/empty to trigger "Needs review" state.
"""

from __future__ import annotations

from datetime import date

from django.db import migrations, models
import django.utils.timezone


def calculate_status(apps, schema_editor):
    """
    Idempotent data migration: calculate status from existing test dates vs current date.
    
    Status is determined by comparing current date with course run date ranges:
    - 'active': Current date falls within start_date to end_date range (or any test
      dates have not yet passed)
    - 'completed': All test dates are in the past (end_date has passed)
    - 'planned': start_date is in the future
    
    Identity fields are deliberately left NULL to trigger "Needs review" state.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    TestDate = apps.get_model("courses", "TestDate")
    
    today = date.today()
    
    for run in CourseRun.objects.all():
        # Skip if status was already set by a previous migration run
        if run.status and run.status not in ("planned",):
            continue
            
        test_dates = TestDate.objects.filter(course_run=run)
        
        if not test_dates.exists():
            # No test dates - use date range comparison
            if today > run.end_date:
                run.status = "completed"
            elif today < run.start_date:
                run.status = "planned"
            else:
                run.status = "active"
        else:
            # Check test dates
            earliest_test = test_dates.earliest("scheduled_at")
            latest_test = test_dates.latest("scheduled_at")
            
            if today > latest_test.scheduled_at.date():
                # All tests are in the past
                run.status = "completed"
            elif today < earliest_test.scheduled_at.date():
                # All tests are in the future
                run.status = "planned"
            else:
                # Tests span current date or we're within test period
                run.status = "active"
        
        run.save(update_fields=["status"])


class Migration(migrations.Migration):
    dependencies = [
        ("courses", "0010_testresult_percentage"),
    ]

    operations = [
        # Add identity-bearing fields (nullable, blank)
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                default=None,
                help_text="Semester identifier (e.g., '2025-SS' or '2026-WS')",
                max_length=20,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                default=None,
                help_text="Study program this run belongs to",
                max_length=255,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                default=None,
                help_text="Level of the course (e.g., 'Beginner', 'Advanced')",
                max_length=50,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.CharField(
                blank=True,
                default=None,
                help_text="Course instructor name",
                max_length=255,
                null=True,
            ),
        ),
        # Add status field with choices
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                blank=False,
                choices=[
                    ("planned", "Planned"),
                    ("active", "Active"),
                    ("completed", "Completed"),
                    ("demo", "Demo"),
                ],
                default="planned",
                help_text="Current state of the course run",
                max_length=20,
            ),
        ),
        # Add database index on status for efficient filtering
        migrations.AddIndex(
            model_name="courserun",
            index=models.Index(fields=["status"], name="idx_courserun_status"),
        ),
        # Run data migration to backfill status (idempotent)
        migrations.RunPython(calculate_status, reverse_code=migrations.RunPython.noop),
    ]
