# Course runs gain identity attributes (semester, study program, course
# level, instructor) and a status. Pre-existing runs get a status derived
# purely from their end date; the four identity attributes are left unset
# (Needs review) for a person to complete through the edit form.

import django.db.models.deletion
from django.db import migrations, models


def assign_initial_status(apps, schema_editor):
    from django.utils import timezone

    course_run = apps.get_model("courses", "CourseRun")
    today = timezone.now().date()
    course_run.objects.filter(end_date__lt=today).update(status="completed")
    course_run.objects.filter(end_date__gte=today).update(status="active")


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_testresult_score'),
    ]

    operations = [
        migrations.AddField(
            model_name='courserun',
            name='semester',
            field=models.CharField(blank=True, default='', help_text='Four-digit year, hyphen, then SS or WS (e.g., 2026-WS). Free-form for Demo runs.', max_length=8),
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
            field=models.ForeignKey(blank=True, help_text='Instructor assigned to this course run', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='supervised_course_runs', to='accounts.user'),
        ),
        migrations.AddField(
            model_name='courserun',
            name='status',
            field=models.CharField(choices=[('active', 'Active'), ('completed', 'Completed'), ('demo', 'Demo')], default='active', max_length=20),
        ),
        migrations.RunPython(assign_initial_status, migrations.RunPython.noop),
    ]
