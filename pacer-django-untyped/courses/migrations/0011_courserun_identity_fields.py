from django.conf import settings
from django.db import migrations, models


def assign_initial_status(apps, schema_editor):
    """
    Bring pre-existing runs into the new shape: status reflects the run's
    end date (Completed if the offering period has already ended, Active
    otherwise). The identity attributes are left unset; no values are
    fabricated or derived.
    """
    from django.utils import timezone

    CourseRun = apps.get_model("courses", "CourseRun")
    today = timezone.localdate()
    CourseRun.objects.filter(status="active", end_date__lt=today).update(
        status="completed"
    )


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_testresult_points_to_percentage"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Four-digit year, hyphen, then SS (summer) or WS (winter), e.g. 2026-WS",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                choices=[("BIF", "BIF"), ("BWI", "BWI")],
                default="",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                default="",
                max_length=20,
            ),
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
                verbose_name="Instructor",
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[
                    ("active", "Active"),
                    ("completed", "Completed"),
                    ("demo", "Demo"),
                ],
                default="active",
                max_length=20,
            ),
        ),
        migrations.RunPython(assign_initial_status, noop),
    ]
