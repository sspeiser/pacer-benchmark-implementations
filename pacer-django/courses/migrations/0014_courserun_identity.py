# Manual migration for course run identity fields.

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def set_status_from_dates(apps, schema_editor):
    """Mark runs whose end date is in the past as Completed; others Active."""
    CourseRun = apps.get_model("courses", "CourseRun")
    from datetime import date as date_cls

    today = date_cls.today()
    updated: list[int] = []
    for run in CourseRun.objects.all():
        if run.end_date < today and run.status != "completed":
            run.status = "completed"
            updated.append(run.pk)
    if updated:
        to_update = [CourseRun(pk=pk, status="completed") for pk in updated]
        CourseRun.objects.filter(pk__in=updated).bulk_update(to_update, ["status"])


def unset_identity_attributes(apps, schema_editor):
    """Leave all identity attributes blank so pre-existing runs show 'Needs review'."""
    CourseRun = apps.get_model("courses", "CourseRun")
    CourseRun.objects.all().update(
        semester="",
        study_program="",
        course_level="",
        instructor_id=None,
    )


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0013_alter_material_material_type"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                default="",
                blank=True,
                max_length=10,
                help_text="Format: YYYY-SS or YYYY-WS (e.g. 2026-WS)",
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                default="",
                blank=True,
                choices=[("BIF", "BIF"), ("BWI", "BWI")],
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                default="",
                blank=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                null=True,
                blank=True,
                on_delete=django.db.models.deletion.SET_NULL,
                to=settings.AUTH_USER_MODEL,
                related_name="instructed_runs",
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                default="active",
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                max_length=10,
            ),
        ),
        migrations.RunPython(set_status_from_dates, migrations.RunPython.noop),
        migrations.RunPython(unset_identity_attributes, migrations.RunPython.noop),
    ]
