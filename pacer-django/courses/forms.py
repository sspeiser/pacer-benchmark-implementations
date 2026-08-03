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
from django.db.models import Q

from .models import CourseRun

if TYPE_CHECKING:
    from .models import Course

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.ModelForm):  # type: ignore[type-arg]
    """
    Create/edit form for a course run's identity, status and schedule.

    The run's course is fixed by the page and is not a form field. The
    instructor select offers every staff user together with every instructor
    of the course.
    """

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
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args: Any, course: Course, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.course = course

        from accounts.models import User

        candidates = Q(is_staff=True) | Q(
            course_users__course=course, course_users__is_instructor=True
        )
        if self.instance and self.instance.instructor_id:
            candidates |= Q(pk=self.instance.instructor_id)
        self.fields["instructor"].queryset = (  # type: ignore[attr-defined]
            User.objects.filter(candidates).distinct()
        )
        self.fields["instructor"].required = False

        # Identity attributes may be left unset ("Needs review").
        self.fields["semester"].required = False
        self.fields["study_program"].required = False
        self.fields["course_level"].required = False
        self.fields["excluded_weeks"].required = False

    def clean_excluded_weeks(self) -> list[int]:
        value = self.cleaned_data.get("excluded_weeks")
        if not value:
            return []
        return list(value)

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean() or {}
        status = cleaned.get("status")
        semester = cleaned.get("semester", "")
        # Demo runs are exempt from the semester format rule.
        if status != CourseRun.Status.DEMO and semester and not SEMESTER_RE.match(semester):
            self.add_error(
                "semester",
                "Semester must look like 2026-WS or 2026-SS.",
            )
        return cleaned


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


class AddWalkInForm(forms.Form):  # type: ignore[name-defined]
    """
    Form for adding a walk-in participant to register them on the current test date.

    Allows instructors to quickly add participants who showed up but weren't registered,
    or fix registrations that are pointing to wrong tests (by re-pointing to next not-yet-passed).
    """

    class Meta:
        model = None  # Not a ModelForm - just helper fields for inline select controls on page

    participant_select_name_prefix = "participant_id"  # Will be replaced with actual name like 'participants_1'
    test_select_name_prefix = "test_id"  # Same pattern - will use real prefix


class ChangeTestOnDateForm(forms.Form):  # type: ignore[name-defined]
    """
    Form for changing which test a registration points to on the current date.

    Each row has its own form with just 'test' select and change button; this class is shared pattern.
    Default value in each form will be "next not-yet-passed" if set, or empty requiring explicit choice.
    """

    test = forms.ModelChoiceField(
        queryset=None,  # Will be populated dynamically based on course from context
        label="Test",
        required=True,
        help_text="Change which test this registration is for (same date). Leave selection at default to use the next not-yet-passed.",
    )

    def __init__(self, *args: Any, all_tests_qs=None, current_test_id: int | None = None, **kwargs):  # noqa: UP006, A002 - intentional for dynamic setup
        super().__init__(*args, **kwargs)

        if all_tests_qs is not None:
            self.fields["test"].queryset = all_tests_qs.order_by("running_number")

    def clean(self):
        cleaned_data = super().clean() or {}
        # Check for duplicate test on same date by comparing with current registration's test
        return cleaned_data


class TestResultGridForm(forms.Form):  # type: ignore[name-defined]
    """
    Combined form that captures attendance, score, pass/fail, notes AND also
    new walk-ins and changes to existing registrations for a single test date.

    Fields per registration (indexed by registration id in 'reg_{id}_' prefix pattern). For each row:
        - reg_XXX_attended = checkbox
        - reg_XXX_percentage = score input
        - reg_XXX_passed = select (<empty, Yes>, No)
        - reg_XXX_notes = textarea

    Plus these controls at the top of page (not per-row):
        - walk_in_participant_id = new registration's participant
        - walk_in_test_id     = test for that participation
        These become available when instructor wants to add a row via "Add participant" button.

    Changing an existing registration's test uses ChangeTestOnDateForm which is rendered inline and posted
    separately with the result grid form (which doesn't change scores/pass/fail, only points to different test).


"""
