# Add identity-bearing fields to CourseRun: semester, study_program, course_level,
# instructor, and status. Populate existing runs with an appropriate status based on
# their end date (completed if the offering period has ended, active otherwise).

from django.db import migrations, models


def _set_existing_run_statuses(apps, schema_editor):
    """Give every pre-existing run a status of Completed if its end_date is in the past."""
    from django.db import connection

    cursor = connection.cursor()
    cursor.execute("SELECT id, end_date FROM course_runs WHERE end_date < CURRENT_DATE")
    rows = cursor.fetchall()
    for row in rows:
        cursor.execute(
            "UPDATE course_runs SET status = 'completed' WHERE id = %s AND status != 'completed'",
            [row[0]],
        )


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0001_initial"),
        ("courses", "0013_alter_material_material_type"),
    ]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Semester identifier (e.g., 2026-WS). Empty for Demo runs.",
                max_length=20,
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
                help_text="Status of this course run",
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
                help_text="Course level",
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
                help_text="Study program",
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                help_text="Assigned instructor / supervisor",
                null=True,
                on_delete=models.SET_NULL,
                related_name="instructor_runs",
                to="accounts.user",
            ),
        ),
        migrations.RunPython(
            code=_set_existing_run_statuses,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
