"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

import re

from django import forms

from .models import CourseRun


class CreateTestDatesForm(forms.Form):
    """
    Form for generating test dates for a course run.

    This form collects scheduling parameters and allows instructors
    to bulk-create test dates with regular intervals.

    Attributes:
        skip_date_1/2/3: Optional dates to skip
    """

    first_date = forms.DateField(
        label="Date of first test", widget=forms.DateInput(attrs={"type": "date"})
    )
    first_time = forms.TimeField(
        label="Time of test", widget=forms.TimeInput(attrs={"type": "time"})
    )
    interval = forms.IntegerField(
        label="Interval in weeks between tests", min_value=1, max_value=30
    )
    number_of_tests = forms.IntegerField(
        label="Number of test dates", min_value=1, max_value=30
    )
    skip_date_1 = forms.DateField(
        label="Optional: First skip date",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    skip_date_2 = forms.DateField(
        label="Optional: Second skip date",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    skip_date_3 = forms.DateField(
        label="Optional: Third skip date",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    remove_existing_test_dates = forms.BooleanField(
        label="Remove existing test dates without registrations", required=False
    )

    def get_skip_dates(self):
        """
        Get all specified skip dates as a set.

        Returns:
            Set of dates to skip during test date generation
        """
        skip_dates = set()
        for field_name in ("skip_date_1", "skip_date_2", "skip_date_3"):
            skip_date = self.cleaned_data.get(field_name)
            if skip_date:
                skip_dates.add(skip_date)
        return skip_dates


def _build_instructor_choices(course, current_instructor_id=None):
    """
    Build instructor choices: all staff users + all course instructors.

    The run's currently assigned instructor is always among the options.
    """
    from .models import CourseUser, User as AppUser

    # Get all staff users (including superusers)
    staff_users = AppUser.objects.filter(is_staff=True).order_by("username")

    # Get all instructors of this course
    course_instructors = AppUser.objects.filter(
        course_users__course=course,
        course_users__is_instructor=True
    ).distinct().order_by("username")

    # Combine: staff users + course instructors (union)
    candidate_ids = set(staff_users.values_list("id", flat=True)) | set(
        course_instructors.values_list("id", flat=True)
    )

    # Always include currently assigned instructor
    if current_instructor_id:
        candidate_ids.add(current_instructor_id)

    all_candidates = AppUser.objects.filter(id__in=candidate_ids).order_by("username")
    return [(u.id, u.username) for u in all_candidates]


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing course runs.

    Includes identity fields: semester, study_program, course_level,
    instructor, status. Also includes scheduling fields.
    """

    SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")

    class Meta:
        model = CourseRun
        fields = [
            "title", "semester", "study_program", "course_level",
            "instructor", "status", "start_date", "end_date",
            "weeks", "excluded_weeks", "test_date_count",
        ]
        widgets = {
            "title": forms.TextInput(attrs={"type": "text"}),
            "semester": forms.TextInput(attrs={"type": "text"}),
            "study_program": forms.Select(),
            "course_level": forms.Select(),
            "instructor": forms.Select(),
            "status": forms.Select(),
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "weeks": forms.NumberInput(),
            "excluded_weeks": forms.HiddenInput(),
            "test_date_count": forms.NumberInput(),
        }

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course

        # Build instructor choices
        current_instructor_id = None
        if self.instance and self.instance.pk:
            current_instructor_id = self.instance.instructor_id

        if course:
            self.fields["instructor"].choices = _build_instructor_choices(
                course, current_instructor_id
            )

        # Set defaults for new runs
        if not self.instance.pk:
            if "status" not in kwargs.get("initial", {}):
                self.fields["status"].initial = CourseRun.Status.ACTIVE

    def clean_semester(self):
        """
        Validate semester format unless status is Demo.

        A Demo run may have any semester (or none).
        For other statuses, must match YYYY-(SS|WS).
        
        Note: The actual cross-field validation happens in clean() because
        field validators are called in field definition order and status
        may not be cleaned yet when clean_semester runs.
        """
        semester = self.cleaned_data.get("semester", "")
        # Trim whitespace
        if semester:
            return semester.strip()
        return semester

    def clean(self):
        """
        Cross-field validation: semester format depends on status.
        
        A Demo run may have any semester (or none).
        For other statuses, must match YYYY-(SS|WS).
        """
        cleaned = super().clean()
        
        semester = cleaned.get("semester", "")
        status = cleaned.get("status", CourseRun.Status.ACTIVE)
        
        # Demo runs are exempt from format validation
        if status != CourseRun.Status.DEMO:
            # Empty semester is allowed (will show Needs review)
            if semester and semester.strip() != "":
                cleaned_semester = semester.strip()
                if not self.SEMESTER_PATTERN.match(cleaned_semester):
                    self.add_error(
                        "semester", 
                        forms.ValidationError("Semester must look like 2026-WS or 2026-SS.")
                    )
        
        return cleaned
