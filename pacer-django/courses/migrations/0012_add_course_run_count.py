# Empty migration - all functionality changes use existing schema fields


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0011_courserun_course_level_courserun_instructor_and_more'),
    ]

    operations = []
    
