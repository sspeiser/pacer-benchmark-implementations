# Give course runs an identity: semester, study program, course level,
# assigned instructor, and a status.
#
# The data step assigns a status to every pre-existing run based purely on
# its scheduled offering period:
# - end date already in the past -> "completed"
# - otherwise                     -> "active"
#
# The four identity attributes are left unset on purpose: no value is
# fabricated or derived, and the real values are entered through the edit
# form. The step is a pure function of the existing dates, so it applies
# identically to production data, test fixtures, or an empty database, and
# re-running it changes nothing observable.

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.utils import timezone


def assign_run_statuses(apps, schema_editor):
    CourseRun = apps.get_model("courses", "CourseRun")
    today = timezone.localdate()
    CourseRun.objects.filter(end_date__lt=today).update(status="completed")
    CourseRun.objects.filter(end_date__gte=today).update(status="active")


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0011_testresult_points_to_percentage'),
        ('accounts', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='courserun',
            name='semester',
            field=models.CharField(
                blank=True,
                default='',
                help_text='Semester, e.g. "2026-WS"; free-form for demo runs',
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='study_program',
            field=models.CharField(
                blank=True,
                choices=[('BIF', 'BIF'), ('BWI', 'BWI')],
                default='',
                help_text='Study program the run is offered in',
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='course_level',
            field=models.CharField(
                blank=True,
                choices=[('PRO-1', 'PRO-1'), ('PRO-2', 'PRO-2')],
                default='',
                help_text='Course level the run is offered at',
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='instructor',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='supervised_course_runs',
                to=settings.AUTH_USER_MODEL,
                help_text='Instructor supervising this run',
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='status',
            field=models.CharField(
                choices=[
                    ('active', 'Active'),
                    ('completed', 'Completed'),
                    ('demo', 'Demo'),
                ],
                default='active',
                max_length=20,
            ),
        ),
        migrations.RunPython(assign_run_statuses, migrations.RunPython.noop),
    ]
