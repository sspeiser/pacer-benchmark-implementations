from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0011_courserun_identity'),
    ]

    operations = []
    
    # This migration is for documentation purposes only - 
    # no model changes are needed. The "course runs count" feature
    # uses existing CourseRunEnrollment relationship and filters:
    #   1. Excludes enrollments where user.is_staff=True  
    #   2. Excludes enrollments in Demo-status course runs
    
