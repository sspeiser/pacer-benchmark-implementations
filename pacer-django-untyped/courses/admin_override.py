"""Admin override to display new CourseRun fields and apply ordering."""

from courses import models


class AdminCourseRun(models.ModelAdmin):
    """Override admin for course runs with identity attributes."""

    readonly_fields = ['title', 'semester', 'study_program', 'course_level',
                       'status', 'instructor']

    list_display = ('title', 'semester', 'study_program', 'course_level',
                    'status_badge', 'due_date')

    ordering = ['-start_date']


def status_badge(run):
