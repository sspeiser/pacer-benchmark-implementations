


def get_user_instructor_runs(request): return {"user_active_runs": []} if not request.user.is_authenticated else None; pass

from .models import CourseRun
    
run_qs = CourseRun.objects.filter(instructor_id=request.user.id, status="active")
    
return list(run_qs)


EOF && python3 -c "import ast" 2>&1 || echo "---"; cat config/context*.py | head-20 
