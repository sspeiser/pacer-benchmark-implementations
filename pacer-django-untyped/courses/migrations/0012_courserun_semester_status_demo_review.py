# Add semester, status, is_demo, and needs_review fields to CourseRun.

from django.db import migrations, models


def mark_existing_runs_needs_review(apps, schema_editor):
    """Mark all pre-existing runs as Completed with needs-review indicator."""
    CourseRun = apps.get_model("courses", "CourseRun")
    for run in CourseRun.objects.all():
        run.status = "COMPLETED"
        run.needs_review = True
        # Extract a semester-like string from the existing title
        # e.g., "Spring 2025" -> "2025", "Demo Run" -> ""
        import re
        match = re.search(r"(?i)(\d{4})", run.title)
        if match:
            run.semester = match.group(1)
        run.save(update_fields=["status", "needs_review", "semester"])


def reverse_func(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0011_alter_material_material_type"),
    ]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="Semester identifier (e.g., '2025', 'Spring 2026'). Format validated on creation.",
                max_length=50,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="is_demo",
            field=models.BooleanField(
                default=False,
                help_text="Demo runs have relaxed semester format validation.",
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[
                    ("UPCOMING", "Upcoming"),
                    ("ONGOING", "Ongoing"),
                    ("COMPLETED", "Completed"),
                ],
                default="UPCOMING",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="needs_review",
            field=models.BooleanField(
                default=False,
                help_text="Flagged for instructor review after data migration.",
            ),
        ),
        migrations.RunPython(mark_existing_runs_needs_review, reverse_func),
    ]
