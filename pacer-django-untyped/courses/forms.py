"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""



from django import forms
from django.contrib.auth import get_user_model

from .models import CourseRun


class CourseRunForm(forms.ModelForm):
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

    study_program = forms.ChoiceField(
        choices=[("", "---------"), ("BIF", "BIF"), ("BWI", "BWI")], required=False
    )
    course_level = forms.ChoiceField(
        choices=[("", "---------"), ("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")], required=False
    )
    excluded_weeks = forms.CharField(required=False, help_text="Comma-separated week numbers")

    def __init__(self, *args, course, **kwargs):
        super().__init__(*args, **kwargs)
        users = get_user_model().objects.filter(is_staff=True)
        instructors = get_user_model().objects.filter(
            course_users__course=course, course_users__is_instructor=True
        )
        users = users | instructors
        if self.instance.instructor_id:
            users = users | get_user_model().objects.filter(id=self.instance.instructor_id)
        self.fields["instructor"].queryset = users.distinct().order_by("username")
        self.fields["instructor"].required = False
        if self.instance.pk:
            self.initial["excluded_weeks"] = ", ".join(
                str(week) for week in self.instance.excluded_weeks or []
            )

    def clean_semester(self):
        semester = self.cleaned_data.get("semester", "")
        status = self.cleaned_data.get("status")
        if status != CourseRun.Status.DEMO and semester:
            import re

            if not re.fullmatch(r"\d{4}-(SS|WS)", semester):
                raise forms.ValidationError("Semester must look like 2026-WS or 2026-SS.")
        elif status != CourseRun.Status.DEMO and not semester:
            raise forms.ValidationError("Semester must look like 2026-WS or 2026-SS.")
        return semester or None

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("status") == CourseRun.Status.DEMO:
            self.errors.pop("semester", None)
            cleaned_data["semester"] = self.data.get("semester", "").strip() or None
        return cleaned_data

    def clean_excluded_weeks(self):
        value = self.cleaned_data["excluded_weeks"].strip()
        if not value:
            return []
        try:
            return [int(week.strip()) for week in value.split(",")]
        except ValueError as error:
            raise forms.ValidationError("Enter comma-separated week numbers.") from error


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
