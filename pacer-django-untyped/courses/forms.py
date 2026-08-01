"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views, including CourseRun creation and editing.
"""


from django import forms
from django.core.exceptions import ValidationError

# Use accounts.User model directly (this is how it's used elsewhere in this codebase)
try:
    from accounts.models import User as AccountsUser
except ImportError:
    # Fall back to Django built-in if needed, though we need the custom user fields
    pass


from .models import CourseRun


class CreateCourseRunForm(forms.ModelForm):
    """Form for creating a new course run."""

    class Meta:
        model = CourseRun
        fields = [
            "title",
            "semester",
            "study_program",
            "course_level",
            "instructor",
            "status",
            "start_date",
            "end_date",
            "weeks",
            "excluded_weeks",
            "test_date_count",
        ]

    def __init__(self, *args, **kwargs):
        self.course = kwargs.pop("course", None)
        super().__init__(*args, **kwargs)

        # Populate study_program and course_level with allowed options only (R14)
        self.fields["study_program"].choices = [
            ("BIF", "BIF"),
            ("BWI", "BWI"),
        ]
        self.fields["course_level"].choices = [
            ("PRO-1", "PRO-1"),
            ("PRO-2", "PRO-2"),
        ]

        # Configure instructor field (R6) - show all staff users plus course instructors
        if hasattr(self, 'fields') and 'instructor' in self.fields:
            self.fields['instructor'].widget = forms.Select(attrs={"class": "form-control"})


class EditCourseRunForm(forms.ModelForm):
    """Form for editing an existing course run."""

    class Meta:
        model = CourseRun
        fields = [
            "title",
            "semester",
            "study_program",
            "course_level",
            "instructor",
            "status",
            "start_date",
            "end_date",
            "weeks",
            "excluded_weeks",
            "test_date_count",
        ]

    def __init__(self, *args, **kwargs):
        self.course = kwargs.pop("course", None)
        super().__init__(*args, **kwargs)

        # Populate study_program and course_level with allowed options only (R14)
        self.fields["study_program"].choices = [
            ("BIF", "BIF"),
            ("BWI", "BWI"),
        ]
        self.fields["course_level"].choices = [
            ("PRO-1", "PRO-1"),
            ("PRO-2", "PRO-2"),
        ]

    def clean_semester(self):
        """Validate semester format (R7: Demo runs can have any semester)."""
        from django.core.exceptions import ValidationError as DjangoValidationError

        semester = self.cleaned_data.get("semester")
        course_run = self.instance

        # If status is Demo, skip format validation for semester (R14)
        if hasattr(course_run.status, 'value') and str(course_run.status.value).lower() == "demo":
            return semester or ""

        # Validate semester format: YYYY-SS or YYYY-WS (e.g., 2026-WS, 2026-SS)
        import re
        pattern = r"^\d{4}-(SS|WS)$"
        if not semester or not re.match(pattern, str(semester)):
            raise DjangoValidationError("Semester must look like 2026-WS or 2026-SS.")

        return semester


class CreateTestDatesForm(forms.Form):
    """Form for generating test dates for a course run."""

    first_date = forms.DateField(label="First date", widget=forms.DateInput(attrs={"type": "date"}))
    first_time = forms.TimeField(
        label="Time of the first test (local time)", widget=forms.TimeInput(attrs={"type": "time"})
    )
    interval = forms.IntegerField(label="Weeks between tests", min_value=1, max_value=52)
    number_of_tests = forms.IntegerField(label="Number of test dates", min_value=1, max_value=30)
