"""
Add identity-bearing fields to CourseRun model.

Adds: semester, study_program, course_level, instructor (FK), status.
Backfills status for existing runs based on end_date comparison with today.
Leaves identity fields NULL to trigger "Needs review" UI logic.
"""

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def forward_status_backfill(apps, schema_editor):
    """
    Backfill status for existing CourseRun instances.

    If end_date is in the past -> 'completed'.
    Otherwise -> 'active'.
    Identity fields (semester, study_program, course_level, instructor) remain NULL.
    """
    from django.utils import timezone

    CourseRun = apps.get_model("courses", "CourseRun")
    now = timezone.now().date()

    # Update runs where end_date is in the past -> completed
    CourseRun.objects.filter(end_date__lt=now).update(status="completed")
    # All other runs -> active
    CourseRun.objects.filter(end_date__gte=now).update(status="active")


class Migration(migrations.Migration):
    dependencies = [
        ("courses", "0010_testresult_percentage_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Step 1: Add new nullable fields without defaults (they start NULL)
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="Format: YYYY-(SS|WS), e.g. 2025-SS or 2025-WS",
                max_length=10,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                choices=[("BIF", "BIF"), ("BWI", "BWI")],
                help_text="Study program: BIF or BWI",
                max_length=4,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                help_text="Course level: PRO-1 or PRO-2",
                max_length=5,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                help_text="Primary instructor for this course run",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="taught_course_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="active",
                help_text="Current status of this course run",
                max_length=10,
            ),
            preserve_default=False,  # We'll explicitly set the default in data migration
        ),
        # Step 2: Data migration to backfill status based on end_date
        migrations.RunPython(
            code=forward_status_backfill,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
