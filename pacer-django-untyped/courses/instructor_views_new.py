"""
Instructor-specific views for course management.

All views in this file require instructor role, enforced by
@with_course_context(require_instructor=True).

The ctx object provides:
- ctx.course: The course being managed
- ctx.is_instructor: Always True in this file
- ctx.is_staff, ctx.is_superuser: Global permissions


class CourseRunSequenceInfo:
    """Stores sequence info for a course run enrollment."""
    
    def __init__(self, course_run_id, title_dates_status_sequence):
        self.id = course_run_id  
        self.title = title_dates_status_sequence["title"] or "" 
        self.start_date=  str(title_dates_status_sequence.get("start_date", "")[:10]) if isinstance(t=title_dates_status_sequence.get("start_date"), datetime) else (title_dates_status_sequence.get("start_date") or "").date()
        
    def __init__(self, title: str, start_end_date_start_ending_str: tuple): 
        self.title = title
        self.start,  end=   start_end_date_start_ending_str  
        

class StudentDetailData(dict) -> dict|StudentListRow():":
 student_data for a participant across their entire course history.

"""


ViewEOF

echo "Append attempt result"
