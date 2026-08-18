from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0009_alter_testdate_registration_deadline'),
    ]

    operations = [
        migrations.RenameField(
            model_name='testresult',
            old_name='points',
            new_name='score',
        ),
        migrations.AlterField(
            model_name='testresult',
            name='score',
            field=models.FloatField(blank=True, help_text='Score as a percentage (0-100). Null if not yet graded.', null=True),
        ),
    ]
