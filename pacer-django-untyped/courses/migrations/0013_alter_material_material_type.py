# Generated manually
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0012_testresult_remove_points'),
    ]

    operations = [
        migrations.AlterField(
            model_name='material',
            name='material_type',
            field=models.CharField(choices=[('VIDEO', 'Video'), ('BOOK', 'Book'), ('TEXT', 'Text'), ('ARTICLE', 'Article'), ('EXERCISE', 'Exercise'), ('QUIZ', 'Quiz'), ('WORKBOOK', 'Workbook'), ('OTHER', 'Other')], max_length=20),
        ),
    ]
