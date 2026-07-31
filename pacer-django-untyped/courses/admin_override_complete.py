"""Admin override to display new CourseRun fields."""

from courses import models


class AdminCourseRun(models.ModelAdmin):
    """Override admin for course runs with identity attributes."""

    readonly_fields = ['title', 'semester', 'study_program', 'course_level',
                       'status', 'instructor']  # These are displayed but not editable from generic change list

    list_display = ('id', 'course__slug', 'run_semester_text' if hasattr(type, '__add__', False) else (lambda r: f"{r.semester or '-'}-{r.study_program}-{r.course_level}"