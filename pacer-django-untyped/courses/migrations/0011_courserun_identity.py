"""
Migration to transform CourseRun into identity-bearing entities.

Adds four identity attributes (semester, study_program, course_level, instructor)
and a status field to the CourseRun model.

Idempotent data migration infers ACTIVE/COMPLETED status based on date context
while leaving identity fields unset ("Needs review" state).
"""

from django.db import migrations, models
from django.utils import timezone


def backfill_status(apps, schema_editor):
    """
    Safely set status for existing CourseRuns based on their dates.
    
    - If end_date is in the past → COMPLETED
    - If start_date is in the future or currently ongoing → ACTIVE  
    - Otherwise (edge case) → ACTIVE
    
    Identity fields are left blank (Needs review state).
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    now = timezone.now().date()
    
    for run in CourseRun.objects.all():
        # Skip if already has non-default status set
        if run.status not in ("", None):
            continue
            
        if run.end_date and run.end_date < now:
            run.status = "completed"
        else:
            run.status = "active"
        
        run.save(update_fields=["status"])


def reverse_backfill(apps, schema_editor):
    """
    Reset status back to default for reversibility.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    CourseRun.objects.all().update(status="draft")


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_testresult_percentage_and_more"),
    ]

    operations = [
        # Step 1: Add identity-bearing fields with blank=True for safe migration
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text='Academic semester (e.g., "WS 2025/26")',
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                help_text="Study program name",
                max_length=100,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[
                    ("beginner", "Beginner"),
                    ("intermediate", "Intermediate"),
                    ("advanced", "Advanced"),
                ],
                help_text="Level of the course",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.CharField(
                blank=True,
                help_text="Instructor name",
                max_length=150,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[
                    ("draft", "Draft"),
                    ("active", "Active"),
                    ("completed", "Completed"),
                ],
                default="draft",
                help_text="Current status of the course run",
                max_length=10,
            ),
        ),
        
        # Step 2: Run data migration to infer active/completed status from dates
        migrations.RunPython(
            code=backfill_status,
            reverse_code=reverse_backfill,
        ),
        
        # Step 3: Update ordering and add indexes for new fields
        migrations.AlterModelOptions(
            name="courserun",
            options={"ordering": ["-start_date", "start_date"]},
        ),
        migrations.AddIndex(
            model_name="courserun",
            index=models.Index(fields=["semester"], name="idx_courserun_semester"),
        ),
        migrations.AddIndex(
            model_name="courserun",
            index=models.Index(fields=["study_program"], name="idx_courserun_study_pr"),
        ),
    ]
