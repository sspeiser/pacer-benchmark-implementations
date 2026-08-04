from django.db import migrations, models
from django.conf import settings


def set_initial_status(apps, schema_editor):
    """Set status to Completed for runs whose offering period has ended."""
    CourseRun = apps.get_model('courses', 'CourseRun')
    from datetime import date

    today = date.today()

    for run in CourseRun.objects.all():
        if run.end_date < today:
            run.status = 'completed'
        else:
            run.status = 'active'
        run.save(update_fields=['status'])


def reverse_noop(apps, schema_editor):
    """No-op reverse migration."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_alter_testresult_score'),
    ]

    operations = [
        # Add new identity fields to CourseRun (nullable first)
        migrations.AddField(
            model_name='courserun',
            name='semester',
            field=models.CharField(blank=True, max_length=9, null=True),
        ),
        migrations.AddField(
            model_name='courserun',
            name='study_program',
            field=models.CharField(
                blank=True, choices=[('BIF', 'BIF'), ('BWI', 'BWI')],
                max_length=10, null=True
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='course_level',
            field=models.CharField(
                blank=True, choices=[('PRO-1', 'PRO-1'), ('PRO-2', 'PRO-2')],
                max_length=10, null=True
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='instructor',
            field=models.ForeignKey(
                blank=True, null=True,
                on_delete=models.SET_NULL,
                related_name='taught_course_runs',
                to=settings.AUTH_USER_MODEL
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='status',
            field=models.CharField(
                choices=[('active', 'Active'), ('completed', 'Completed'), ('demo', 'Demo')],
                default='active', max_length=20
            ),
        ),

        # Set initial status based on end_date for existing runs
        migrations.RunPython(set_initial_status, reverse_noop),

        # Make fields non-nullable with defaults after data migration
        migrations.AlterField(
            model_name='courserun',
            name='semester',
            field=models.CharField(blank=True, max_length=9, null=True),
        ),
    ]