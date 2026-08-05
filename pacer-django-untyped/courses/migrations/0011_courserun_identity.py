import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.utils import timezone


def set_statuses(apps, schema_editor):
    CourseRun = apps.get_model("courses", "CourseRun")
    today = timezone.now().date()
    CourseRun.objects.filter(end_date__lt=today).update(status="completed")
    CourseRun.objects.filter(end_date__gte=today).update(status="active")


class Migration(migrations.Migration):
    dependencies = [("courses", "0010_percentage_test_results")]
    operations = [
        migrations.AddField(model_name="courserun", name="semester", field=models.CharField(max_length=20, null=True, blank=True)),
        migrations.AddField(model_name="courserun", name="study_program", field=models.CharField(max_length=20, null=True, blank=True, choices=[("BIF", "BIF"), ("BWI", "BWI")])),
        migrations.AddField(model_name="courserun", name="course_level", field=models.CharField(max_length=20, null=True, blank=True, choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")])),
        migrations.AddField(model_name="courserun", name="instructor", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="supervised_course_runs", to=settings.AUTH_USER_MODEL)),
        migrations.AddField(model_name="courserun", name="status", field=models.CharField(default="active", max_length=20, choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")])),
        migrations.RunPython(set_statuses, migrations.RunPython.noop),
    ]
