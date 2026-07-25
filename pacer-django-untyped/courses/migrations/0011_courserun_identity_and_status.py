import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.utils import timezone


def set_status_for_existing_runs(apps, schema_editor):
    """
    Assign each pre-existing course run a status of Completed if its
    scheduled offering period has already ended, otherwise Active.

    A pure function of the run's own start/end dates - fabricates no
    identity attribute, derives no value from data that doesn't determine it.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    today = timezone.now().date()

    for run in CourseRun.objects.all():
        new_status = "completed" if run.end_date < today else "active"
        if run.status != new_status:
            run.status = new_status
            run.save(update_fields=["status"])


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_test_result_percentage'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='courserun',
            name='semester',
            field=models.CharField(blank=True, default='', help_text='Format: YYYY-SS or YYYY-WS, e.g. 2026-WS', max_length=20),
        ),
        migrations.AddField(
            model_name='courserun',
            name='study_program',
            field=models.CharField(blank=True, choices=[('BIF', 'BIF'), ('BWI', 'BWI')], default='', max_length=20),
        ),
        migrations.AddField(
            model_name='courserun',
            name='course_level',
            field=models.CharField(blank=True, choices=[('PRO-1', 'PRO-1'), ('PRO-2', 'PRO-2')], default='', max_length=20),
        ),
        migrations.AddField(
            model_name='courserun',
            name='instructor',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='instructed_course_runs', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='courserun',
            name='status',
            field=models.CharField(choices=[('active', 'Active'), ('completed', 'Completed'), ('demo', 'Demo')], default='active', max_length=20),
        ),
        migrations.RunPython(set_status_for_existing_runs, noop),
    ]
