"""
Migration to add identity-bearing attributes to CourseRun.

Adds: semester, study_program, course_level, instructor, status
Backfills status field for existing records based on end_date.
Leaves identity fields (semester, study_program, course_level, instructor) unset for existing runs.
Is idempotent - safe to run multiple times.
"""

from django.db import migrations, models
from django.utils import timezone

import datetime


def backfill_status(apps, schema_editor):
    """
    Backfill the status field for existing CourseRun records.
    
    - If end_date is in the past: status = 'Completed'
    - Otherwise: status = 'Active'
    
    Identity fields (semester, study_program, course_level, instructor) 
    are left unset (NULL) for existing runs.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    
    now = timezone.now().date()
    
    # Set status for all existing CourseRuns that don't yet have it set
    # Using raw update to ensure idempotency
    past_runs = CourseRun.objects.filter(
        end_date__lt=now,
        status=""
    )
    past_runs.update(status="Completed")
    
    active_runs = CourseRun.objects.filter(
        end_date__gte=now,
        status=""
    )
    active_runs.update(status="Active")


def reverse_backfill(apps, schema_editor):
    """
    Reverse the backfill by clearing all status values.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    CourseRun.objects.update(status="")


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_testresult_percentage_and_more"),
    ]

    operations = [
        # Add semester field (nullable for existing runs)
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                max_length=20,
                help_text='Semester identifier, e.g., "2024-SS" or "2025-WS"',
            ),
        ),
        # Add study_program field (nullable for existing runs)
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                max_length=100,
                help_text="Study program associated with this course run",
            ),
        ),
        # Add course_level field (nullable for existing runs)
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                max_length=50,
                help_text="Academic level of the course (e.g., Bachelor, Master)",
            ),
        ),
        # Add instructor field (FK to User, nullable)
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=models.SET_NULL,
                related_name="taught_course_runs",
                to="auth.user",
                help_text="Primary instructor for this course run",
            ),
        ),
        # Add status field with choices
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                blank=True,
                default="",
                max_length=20,
                choices=[
                    ("Active", "Active"),
                    ("Completed", "Completed"),
                    ("Planned", "Planned"),
                    ("Cancelled", "Cancelled"),
                    ("Demo", "Demo"),
                ],
                help_text="Current status of the course run",
            ),
        ),
        # Run backfill for status field
        migrations.RunPython(
            code=backfill_status,
            reverse_code=reverse_backfill,
        ),
    ]
