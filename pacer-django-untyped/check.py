import django; from courses.models import CourseRun, models as M
fields = [f for f in CourseRun._meta.get_fields()]
for f in fields: print(f.name) 

