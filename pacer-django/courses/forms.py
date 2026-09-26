"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

import re
from datetime import date
from typing import TYPE_CHECKING, Any

from django import forms
from django.conf import settings

if TYPE_CHECKING:
    from .models import Course, CourseRun


class CreateTestDatesForm(forms.Form):
    """
    Form for generating test dates for a course run.

    This form collects scheduling parameters and allows instructors
    to bulk-create test dates with regular intervals.

    Attributes:
        first_date: Date of the first test
        first_time: Time of day for all tests
        interval: Weeks between tests (1-30)
        number_of_tests: Total tests to generate (1-30)
        skip_date_1/2/3: Optional dates to skip
        remove_existing_test_dates: Clear existing unregistered dates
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

    def get_skip_dates(self) -> set[date]:
        """
        Get all specified skip dates as a set.

        Returns:
            Set of dates to skip during test date generation
        """
        skip_dates: set[date] = set()
        for field_name in ("skip_date_1", "skip_date_2", "skip_date_3"):
            skip_date = self.cleaned_data.get(field_name)
            if skip_date:
                skip_dates.add(skip_date)
        return skip_dates


class CourseRunForm(forms.Form):
    """
    Form for creating or editing a course run.

    Collects identity attributes and scheduling parameters
    for course runs.
    """

    SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")
    SEMESTER_ERROR = "Semester must look like 2026-WS or 2026-SS."

    title = forms.CharField(
        label="Title",
        max_length=255,
        widget=forms.TextInput(attrs={"placeholder": "e.g., 2026-WS_BIF_PRO-1"}),
    )
    semester = forms.CharField(
        label="Semester",
        required=False,
        max_length=7,
        widget=forms.TextInput(attrs={"placeholder": "e.g., 2026-SS or 2026-WS"}),
    )
    study_program = forms.ChoiceField(
        label="Study program",
        required=False,
        choices=[("", "—"), ("BIF", "BIF"), ("BWI", "BWI")],
    )
    course_level = forms.ChoiceField(
        label="Course level",
        required=False,
        choices=[("", "—"), ("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
    )
    instructor = forms.ModelChoiceField(
        label="Instructor",
        required=False,
        queryset=None,  # Set in __init__
    )
    status = forms.ChoiceField(
        label="Status",
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        initial="active",
    )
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
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "Comma-separated, e.g. 3,7,10"}),
    )
    test_date_count = forms.IntegerField(
        label="Test date count",
        initial=6,
    )

    def __init__(
        self,
        *args: Any,
        course: Course | None = None,
        courserun: CourseRun | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.course: Course | None = course
        self.courserun: CourseRun | None = courserun

        # Build instructor queryset: staff users + course instructors
        from accounts.models import User as AccountUser
        from .models import CourseUser  # type: ignore[cyclic-import]

        staff_users = AccountUser.objects.filter(is_staff=True)
        course_instructors = (
            CourseUser.objects.filter(course=course, is_instructor=True)
            .values_list("user_id", flat=True)
        )
        # Union of staff users and course instructors
        instructor_pks = set(staff_users.values_list("id", flat=True)) | set(
            course_instructors
        )
        self.fields["instructor"].queryset = AccountUser.objects.filter(
            pk__in=instructor_pks
        ).distinct()

        # If editing, ensure current instructor is in the options
        if courserun and courserun.instructor_id:
            existing_instructor_pks = set(
                self.fields["instructor"].queryset.values_list("id", flat=True)
            )
            if courserun.instructor_id not in existing_instructor_pks:
                current_qs = AccountUser.objects.filter(pk=courserun.instructor_id)
                self.fields["instructor"].queryset = (
                    self.fields["instructor"].queryset.union(current_qs).distinct()
                )

        # Pre-populate if editing
        if courserun:
            self.fields["title"].initial = courserun.title
            self.fields["semester"].initial = courserun.semester or ""
            self.fields["study_program"].initial = courserun.study_program or ""
            self.fields["course_level"].initial = courserun.course_level or ""
            self.fields["status"].initial = courserun.status
            self.fields["start_date"].initial = courserun.start_date
            self.fields["end_date"].initial = courserun.end_date
            self.fields["weeks"].initial = courserun.weeks
            self.fields["excluded_weeks"].initial = ",".join(
                map(str, courserun.excluded_weeks)
            ) if courserun.excluded_weeks else ""
            self.fields["test_date_count"].initial = courserun.test_date_count

    def clean_semester(self) -> str:
        """
        Validate semester format unless status is Demo.

        A Demo run is exempt from the semester format rule.
        """
        semester = self.cleaned_data.get("semester", "")
        status = self.cleaned_data.get("status", "active")

        # Empty semester is always fine (allows Needs review state)
        if not semester:
            return semester

        # Demo runs are exempt from format validation
        if status == "demo":
            return semester

        # Validate pattern: YYYY-SS or YYYY-WS
        if not self.SEMESTER_PATTERN.match(semester):
            raise forms.ValidationError(self.SEMESTER_ERROR)

        return semester

    def clean_excluded_weeks(self) -> list[int]:
        """Parse excluded weeks from comma-separated string."""
        value = self.cleaned_data.get("excluded_weeks", "")
        if not value.strip():
            return []
        try:
            return [int(w.strip()) for w in value.split(",") if w.strip()]
        except ValueError:
            raise forms.ValidationError("Excluded weeks must be comma-separated integers.")

    def save(self, course: "Course") -> "CourseRun":
        """
        Save the course run to the database.

        Args:
            course: The course this run belongs to

        Returns:
            The saved CourseRun instance
        """
        from .models import CourseRun as CR  # type: ignore[cyclic-import]
        
        data = self.cleaned_data.copy()
        # Ensure semester is stored as empty string if not provided
        if not data.get("semester"):
            data["semester"] = ""
        if not data.get("study_program"):
            data["study_program"] = ""
        if not data.get("course_level"):
            data["course_level"] = ""

        if self.courserun:
            # Update existing run
            for field, value in data.items():
                setattr(self.courserun, field, value)
            self.courserun.save()
            return self.courserun
        else:
            # Create new run
            data["course"] = course
            return CR.objects.create(**data)
