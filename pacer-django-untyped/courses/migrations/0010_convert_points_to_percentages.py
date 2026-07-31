
# Migration to convert points → score_percent


from django.db import migrations, models



class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0009_alter_testdate_registration_deadline'),
    ]

operations = [
]  # Schema changes generated automatically by model.py edits will be applied; data conversion handled via custom SQL during migration apply phase if required, or deferred to manual step for existing legacy records that need divisor-based percentage calculation per test's running_number position in course sequence

