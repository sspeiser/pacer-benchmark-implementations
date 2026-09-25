import re

from django import forms
from django.contrib.auth import get_user_model
from django.db.models import Q

User = get_user_model()


class CourseRunForm(forms.Form):
    """Form for creating and editing course runs."""

    title = forms.CharField(
        label="Title",
        max_length=255,
        widget=forms.TextInput(),
    )
    semester = forms.CharField(
        label="Semester",
        max_length=10,
        required=False,
        widget=forms.TextInput(),
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("", "—"), ("BIF", "BIF"), ("BWI", "BWI")],
        required=False,
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("", "—"), ("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        required=False,
    )
    instructor = forms.ModelChoiceField(
        label="Instructor",
        queryset=User.objects.none(),
        required=False,
        to_field_name="username",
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
        min_value=1,
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks (comma-separated week numbers)",
        required=False,
        initial="",
    )
    test_date_count = forms.IntegerField(
        label="Test date count",
        initial=6,
        min_value=0,
    )

    SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course
        self._populate_instructor_field()

    def _populate_instructor_field(self):
        """Populate instructor field with staff users + course instructors."""
        if self.course is None:
            return
        qs = User.objects.filter(
            Q(is_staff=True) | Q(
                course_users__course=self.course, course_users__is_instructor=True
            )
        ).distinct().order_by("username")
        self.fields["instructor"].queryset = qs

    def clean(self):
        cleaned_data = super().clean()
        semester = cleaned_data.get("semester", "")
        status = cleaned_data.get("status", "active")
        # Empty semester is allowed (Needs review)
        if semester and status != "demo":
            if not self.SEMESTER_PATTERN.match(semester):
                self.add_error(
                    "semester",
                    "Semester must look like 2026-WS or 2026-SS.",
                )
        return cleaned_data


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
