"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

import re

from django import forms
from django.contrib.auth import get_user_model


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


class CourseRunForm(forms.Form):
    """
    Form for creating and editing course runs.

    Includes fields for identity attributes (semester, study program,
    course level, instructor), status, and scheduling parameters.
    """

    SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")

    # Identity fields
    title = forms.CharField(
        label="Title",
        max_length=255,
        widget=forms.TextInput(attrs={"placeholder": "e.g., 2026-WS_BIF_PRO-1"}),
    )
    semester = forms.CharField(
        label="Semester",
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "e.g., 2026-WS"}),
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("", "--- Select ---")] + [
            ("BIF", "BIF"),
            ("BWI", "BWI"),
        ],
        required=False,
        widget=forms.Select(),
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("", "--- Select ---")] + [
            ("PRO-1", "PRO-1"),
            ("PRO-2", "PRO-2"),
        ],
        required=False,
        widget=forms.Select(),
    )
    instructor = forms.ChoiceField(
        label="Instructor",
        choices=[],  # Will be populated dynamically
        required=False,
        widget=forms.Select(),
    )
    status = forms.ChoiceField(
        label="Status",
        choices=[
            ("active", "Active"),
            ("completed", "Completed"),
            ("demo", "Demo"),
        ],
        initial="active",
        widget=forms.Select(),
    )

    # Scheduling fields
    start_date = forms.DateField(
        label="Start date",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    end_date = forms.DateField(
        label="End date",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    weeks = forms.IntegerField(
        label="Weeks",
        initial=12,
        min_value=1,
        max_value=52,
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        initial="",
        help_text="Comma-separated week numbers to exclude (e.g., 3,7)",
    )
    test_date_count = forms.IntegerField(
        label="Test date count",
        initial=6,
        min_value=0,
        max_value=30,
    )

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course
        
        if course:
            self._populate_instructor_choices()

    def _populate_instructor_choices(self):
        """
        Populate instructor field with candidates.

        Candidates are every staff user of the application together with
        every instructor of the course.
        """
        User = get_user_model()
        
        if not self.course:
            return
        
        # Get all staff users
        staff_users = User.objects.filter(is_staff=True)
        
        # Get all instructors for this course
        from courses.models import CourseUser
        course_instructors = User.objects.filter(
            course_users__course=self.course,
            course_users__is_instructor=True,
        )
        
        # Combine both sets
        combined_users = staff_users | course_instructors
        
        combined_users = combined_users.distinct().order_by('username')
        
        # Build choices with username as both value and display text
        choices = [("", "--- Select ---")]
        for user in combined_users:
            choices.append((str(user.pk), user.username))
        
        self.fields["instructor"].choices = choices

    def clean(self):
        """Cross-field validation."""
        cleaned = super().clean()
        
        # Validate semester format - cross-field check with status
        semester = cleaned.get("semester", "").strip() if cleaned.get("semester") else ""
        status = cleaned.get("status", "active")
        
        # Only validate if semester is provided (empty allows Needs review state)
        if semester:
            # Demo runs are exempt from format validation (Requirement 7)
            if status != "demo":
                if not self.SEMESTER_PATTERN.match(semester):
                    self.add_error(
                        "semester",
                        "Semester must look like 2026-WS or 2026-SS."
                    )
        
        # Normalize empty semester to None
        cleaned["semester"] = semester if semester else None
        
        # Cross-validate: if instructor is in data, ensure it's valid
        if cleaned.get("instructor"):
            try:
                int(cleaned["instructor"])
            except (ValueError, TypeError):
                self.add_error("instructor", "Invalid instructor selected.")
        
        return cleaned
