import django.db.models as models
from django.db import migrations
from django.utils import timezone


def assign_initial_status(apps, schema_editor):
    """Bring pre-existing course runs into the new shape.

    Assigns each pre-existing run a status derived purely from its existing
    dates: Completed if its offering period has already ended, otherwise
    Active. The four identity attributes are left unset - the migration
    fabricates no values; a person completes them through the edit form.

    Runs that already carry any identity attribute have been reviewed and
    are left untouched, so re-running this changes nothing observable.
    Does not touch results, registrations, enrollments or participants.
    """
    CourseModel = apps.get_model("courses", "CourseRun")
    today = timezone.now().date()
    for run in CourseModel.objects.all():
        if run.semester or run.study_program or run.course_level or run.instructor_id:
            continue
        if run.end_date < today and run.status != "completed":
            run.status = "completed"
            run.save(update_fields=["status"])


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    initial = False

    dependencies = [
        ("accounts", "0001_initial"),
        ("courses", "0012_remove_testresult_points"),
    ]

    operations = [
        migrations.AlterField(
            model_name="courserun",
            name="title",
            field=models.CharField(
                help_text='e.g., "2026-WS_BIF_PRO-1"', max_length=255
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Four-digit year, a hyphen, then SS or WS (e.g., 2026-WS)",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                choices=[("BIF", "BIF"), ("BWI", "BWI")],
                default="",
                help_text="Study program this run belongs to",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                default="",
                help_text="Course level this run offers",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                help_text="Instructor assigned to supervising this run",
                null=True,
                on_delete=models.deletion.SET_NULL,
                related_name="assigned_course_runs",
                to="accounts.user",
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
                help_text="Current status of this run",
                max_length=20,
            ),
        ),
        migrations.RunPython(assign_initial_status, noop),
    ]
