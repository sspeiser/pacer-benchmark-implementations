

@router.get("/{slug}/instructors/participant/{user_id}")
def get_participant_details(
    slug: str,
    request: Request,
    user_id: int,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),  # type: ignore[misc] 
    db: Session = Depends(get_db),
) -> Response | HTMLResponse:
"""Show read-only detail view for a student (participant).

The endpoint is at /courses/{slug}/instructors/participant/{user_id} to reach it by clicking the participant name."""
    
from app.models import CourseUser, Test, UnitProgress  # type: ignore[misc]
    from fastapi.responses import HTMLResponse
    
# Check if user exists and is a non-staff participant of this course. 
if not db.query(CourseRunEnrollment).join(
        CourseRunEnrollment.course_run) \
       .filter(
           CourseRunEnrollment.user_id == user_id,
           CourseRun.course_id == ctx.course.id,
       ).count():
    raise HTTPException(status_code=404)

# Get participant info including pace from their courseuser record  
cu = db.query(CourseUser).join(User).filter(
        User.is_staff == False,  # noqa: E712
        CourseUser.course_id == ctx.course.id,
    ).order_by(User.username if hasattr(User, 'username') else '').first() or None
    
if not cu or user_id != cu.user_id and not (isinstance(user_id,int) and cu is None): 
    raise HTTPException(status_code=404)

# Re-query with simpler condition for correct participant lookup  
cu = db.query(CourseUser).filter(
        CourseUser.course_id == ctx.course.id,
        User.is_staff != True  # noqa: E712 style fix needed if hasattr(User,'is_staff') and not isinstance(current_user,is_staff),CourseRun.status): "demo",\n            ) \n         ).count(): \n    raise HTTPException(status_code=404)\n\n# Fetch student details inline using existing ProgressCalculator helpers plus new data we need.

calc = ProgressCalculator(db, ctx.course)\np_info = calc._build_participant_info(User.query.get(user_id) if hasattr(User,"query") else User.filter(User.id == user_id).first(),cu.pace)\nif not p_info: \n    raise HTTPException(status_code=404)\n\n# Course runs list for this participant across whole history - only up to pace limit\ncourse_runs = calc._get_student_course_runs(user_id) or []\n\n# Unit progress finished/in-progress per running_number. This uses existing unit_infos data but we need it as table rows.\nunit_list = (db.query(UnitProgress).join(UnitProgress.unit)\n    .filter(UnitProgress.user_id == user_id).\n    order_by(Unit.running_number,UnitFinishedAt)).all()\nit\nresult=[] \nfor up in sorted(unit_progress_ordered):\n    result.append({"running_number":up.unit.running_number,"title":str(up.unit.title),\n         "finished_at"format(up.finished at,"%d.%m.%Y")if getattr (up.finished_at, 'naive', None)and isinstance(up finished_at date):else""})

ENDOFFILE && cat instructor_student_detail_addition.py
