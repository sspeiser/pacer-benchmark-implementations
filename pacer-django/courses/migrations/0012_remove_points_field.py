from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0011_migrate_points_to_percentage'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='testresult',
            name='points',
        ),
    ]
