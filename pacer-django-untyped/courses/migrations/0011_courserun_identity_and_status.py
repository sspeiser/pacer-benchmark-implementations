from django.conf import settings
from django.db import migrations, models


def set_status_from_dates(apps, schema_editor):
    """
    Assign a status to every pre-existing course run based purely on its
    existing start and end dates: Completed if the scheduled offering period
    has already ended, otherwise Active.

    Does not touch the title or the identity attributes (semester, study
    program, course level, instructor) — those stay unset so the run is
    flagged "Needs review" until a person completes them through the edit
    form.
    """
    from django.utils import timezone

    CourseRun = apps.get_model("courses", "CourseRun")
    today = timezone.now().date()

    CourseRun.objects.filter(end_date__lt=today).update(status="completed")
    CourseRun.objects.filter(end_date__gte=today).update(status="active")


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
                help_text='Four-digit year, hyphen, SS or WS (e.g., "2026-WS")',
                max_length=10,
            ),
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
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=models.deletion.SET_NULL,
                related_name="assigned_course_runs",
                to=settings.AUTH_USER_MODEL,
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
        migrations.RunPython(set_status_from_dates, migrations.RunPython.noop),
    ]
