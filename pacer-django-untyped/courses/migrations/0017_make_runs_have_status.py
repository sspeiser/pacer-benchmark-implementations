from django.db import migrations, models as DJModels  

def set_initial_run_dates_to_statuses(apps,schema_editor): # RunPython will populate status for existing rows
    CR = apps.get_model("courses", "CourseRun")
    
# migration schema add operations below

class Migration(migrations.Migration): 
   dependencies=[  ("courses","0016_identity_fields")+]  

operations= []  
ENDOFMIGFILECONTENT && cat courses/migrations/0017_make_runs_have_status.py 
