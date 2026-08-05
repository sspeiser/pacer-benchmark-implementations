from django.db import migrations, models
import django.db.models.deletion
from django.conf import settings
from django.utils import timezone


def set_status(apps, schema_editor):
    CourseRun = apps.get_model('courses', 'CourseRun')
    today = timezone.localdate()
    for run in CourseRun.objects.all():
        run.status = 'completed' if run.end_date < today else 'active'
        run.save(update_fields=['status'])

class Migration(migrations.Migration):
    dependencies = [('courses', '0010_percentage_test_results')]
    operations = [
        migrations.AddField(model_name='courserun', name='semester', field=models.CharField(max_length=20, null=True, blank=True)),
        migrations.AddField(model_name='courserun', name='study_program', field=models.CharField(max_length=20, null=True, blank=True, choices=[('BIF','BIF'),('BWI','BWI')])),
        migrations.AddField(model_name='courserun', name='course_level', field=models.CharField(max_length=20, null=True, blank=True, choices=[('PRO-1','PRO-1'),('PRO-2','PRO-2')])),
        migrations.AddField(model_name='courserun', name='instructor', field=models.ForeignKey(null=True, blank=True, on_delete=django.db.models.deletion.SET_NULL, related_name='supervised_course_runs', to=settings.AUTH_USER_MODEL)),
        migrations.AddField(model_name='courserun', name='status', field=models.CharField(max_length=20, default='active', choices=[('active','Active'),('completed','Completed'),('demo','Demo')])),
        migrations.RunPython(set_status, migrations.RunPython.noop),
    ]
