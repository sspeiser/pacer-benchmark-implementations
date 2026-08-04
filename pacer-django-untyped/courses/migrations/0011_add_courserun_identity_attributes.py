# Generated migration for CourseRun identity attributes

from datetime import date
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def set_status_from_dates(apps, schema_editor):
    """
    Set status for existing course runs based on their end dates.
    
    Completed if the run has ended (end_date < today), otherwise Active.
    This follows the rule: Completed if scheduled offering period has already ended.
    """
    CourseRun = apps.get_model('courses', 'CourseRun')
    today = date.today()
    
    # Runs that have already ended get status "completed"
    CourseRun.objects.filter(end_date__lt=today).update(status='completed')


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_convert_points_to_percentage'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='courserun',
            options={'ordering': [models.OrderBy(models.F('semester'), descending=True, nulls_last=True), 'study_program', 'course_level']},
        ),
        migrations.AddField(
            model_name='courserun',
            name='course_level',
            field=models.CharField(blank=True, choices=[('PRO-1', 'PRO-1'), ('PRO-2', 'PRO-2')], help_text='Course level (PRO-1 or PRO-2)', max_length=10, null=True),
        ),
        migrations.AddField(
            model_name='courserun',
            name='instructor',
            field=models.ForeignKey(blank=True, help_text='Assigned instructor for this course run', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='taught_course_runs', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='courserun',
            name='semester',
            field=models.CharField(blank=True, help_text='Semester in format YYYY-SS or YYYY-WS (e.g., 2026-WS)', max_length=9, null=True),
        ),
        migrations.AddField(
            model_name='courserun',
            name='status',
            field=models.CharField(choices=[('active', 'Active'), ('completed', 'Completed'), ('demo', 'Demo')], default='active', help_text='Status of the course run (Active, Completed, or Demo)', max_length=20),
        ),
        migrations.AddField(
            model_name='courserun',
            name='study_program',
            field=models.CharField(blank=True, choices=[('BIF', 'BIF'), ('BWI', 'BWI')], help_text='Study program (BIF or BWI)', max_length=10, null=True),
        ),
        migrations.RunPython(set_status_from_dates),
        migrations.AddIndex(
            model_name='courserun',
            index=models.Index(fields=['status'], name='course_runs_status_b58f39_idx'),
        ),
        migrations.AddIndex(
            model_name='courserun',
            index=models.Index(fields=['instructor'], name='course_runs_instruc_1d8c4c_idx'),
        ),
    ]
