"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""


import re

from django import forms
from django.contrib.auth import get_user_model

from .models import CourseUser

User = get_user_model()


class CourseRunForm(forms.Form):
    """
    Form for creating and editing course runs.
    """

    SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")

    title = forms.CharField(
        label="Title",
        max_length=255,
        widget=forms.TextInput(attrs={"class": "form-input"}),
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("", "—"), ("BIF", "BIF"), ("BWI", "BWI")],
        required=False,
        widget=forms.Select(attrs={"class": "form-input"}),
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("", "—"), ("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        required=False,
        widget=forms.Select(attrs={"class": "form-input"}),
    )
    instructor = forms.ChoiceField(
        label="Instructor",
        choices=[],
        required=False,
        widget=forms.Select(attrs={"class": "form-input"}),
    )
    status = forms.ChoiceField(
        label="Status",
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        initial="active",
        widget=forms.Select(attrs={"class": "form-input"}),
    )
    semester = forms.CharField(
        label="Semester",
        required=False,
        widget=forms.TextInput(attrs={"class": "form-input", "placeholder": "e.g., 2026-WS"}),
    )
    start_date = forms.DateField(
        label="Start date",
        widget=forms.DateInput(attrs={"type": "date", "class": "form-input"}),
    )
    end_date = forms.DateField(
        label="End date",
        widget=forms.DateInput(attrs={"type": "date", "class": "form-input"}),
    )
    weeks = forms.IntegerField(
        label="Weeks",
        initial=12,
        widget=forms.NumberInput(attrs={"class": "form-input"}),
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks (comma-separated)",
        required=False,
        initial="",
        widget=forms.TextInput(attrs={"class": "form-input", "placeholder": "e.g., 7,8"}),
    )
    test_date_count = forms.IntegerField(
        label="Test date count",
        initial=6,
        widget=forms.NumberInput(attrs={"class": "form-input"}),
    )

    def __init__(self, *args, course=None, current_instructor_id=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course
        self.current_instructor_id = current_instructor_id

        # Build instructor choices: staff users + course instructors
        self._build_instructor_choices()

    def _build_instructor_choices(self):
        """
        Build instructor choices from:
        1. All staff users of the application
        2. All instructors of the course
        Plus ensure the current instructor (if any) is always included.
        """
        if self.course is None:
            return

        # Get all staff users
        staff_users = User.objects.filter(is_staff=True).order_by("username")

        # Get all course instructors
        course_instructors = CourseUser.objects.filter(
            course=self.course, is_instructor=True
        ).select_related("user")

        choices = [("", "—")]

        # Use a set to track already-added user ids
        added_user_ids = set()

        for staff in staff_users:
            if staff.id not in added_user_ids:
                choices.append((str(staff.id), staff.username))
                added_user_ids.add(staff.id)

        for cu in course_instructors:
            if cu.user_id not in added_user_ids:
                choices.append((str(cu.user_id), cu.user.username))
                added_user_ids.add(cu.user_id)

        # Ensure current instructor is included even if not yet a course instructor or staff
        if self.current_instructor_id and self.current_instructor_id not in added_user_ids:
            try:
                current = User.objects.get(id=self.current_instructor_id)
                choices.append((str(current.id), current.username))
                added_user_ids.add(current.id)
            except User.DoesNotExist:
                pass

        self.fields["instructor"].choices = choices

    def clean(self):
        """
        Cross-field validation: semester format check exempt from non-Demo runs.
        """
        cleaned = super().clean()
        semester = cleaned.get("semester", "").strip()
        status = cleaned.get("status", "active")

        # Store the stripped value back
        cleaned["semester"] = semester

        # If semester is empty, that's fine (optional)
        if not semester:
            return cleaned

        # Demo status exempts from format validation
        if status == "demo":
            return cleaned

        # Validate format for non-Demo runs
        if not self.SEMESTER_PATTERN.match(semester):
            self.add_error(
                "semester",
                "Semester must look like 2026-WS or 2026-SS.",
            )

        return cleaned

    def clean_excluded_weeks(self):
        """
        Parse excluded weeks from comma-separated string to list.
        """
        value = self.cleaned_data.get("excluded_weeks", "").strip()
        if not value:
            return []
        try:
            return [int(w.strip()) for w in value.split(",") if w.strip()]
        except ValueError as e:
            raise forms.ValidationError("Excluded weeks must be integers.") from e

    def get_cleaned_data(self):
        """
        Return cleaned data dict suitable for save.
        """
        data = self.cleaned_data.copy()
        # Convert study_program and course_level to None if empty
        if not data.get("study_program"):
            data["study_program"] = None
        if not data.get("course_level"):
            data["course_level"] = None
        # Convert instructor to None if empty or the placeholder
        instr = data.get("instructor", "")
        if not instr:
            data["instructor"] = None
        else:
            try:
                data["instructor"] = User.objects.get(id=int(instr))
            except (User.DoesNotExist, ValueError):
                data["instructor"] = None
        return data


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
