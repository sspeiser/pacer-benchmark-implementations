

from django import forms
from django.contrib.auth import get_user_model
from django.db import models

from .models import CourseUser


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

    Exposes identity attributes, scheduling parameters, and enrollment
    settings via standard form controls.
    """

    title = forms.CharField(
        widget=forms.TextInput(attrs={"type": "text"}),
        label="Title",
    )
    semester = forms.CharField(
        widget=forms.TextInput(attrs={"type": "text"}),
        label="Semester",
        required=False,
    )
    study_program = forms.ChoiceField(
        choices=[("", ""), ("BIF", "BIF"), ("BWI", "BWI")],
        label="Study program",
        required=False,
    )
    course_level = forms.ChoiceField(
        choices=[("", ""), ("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        label="Course level",
        required=False,
    )
    instructor = forms.ModelChoiceField(
        queryset=get_user_model().objects.none(),
        label="Instructor",
        required=False,
    )
    status = forms.ChoiceField(
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        label="Status",
        initial="active",
    )
    start_date = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"}),
        label="Start date",
    )
    end_date = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"}),
        label="End date",
    )
    weeks = forms.IntegerField(
        initial=12,
        label="Weeks",
    )
    excluded_weeks = forms.CharField(
        required=False,
        label="Excluded weeks",
        widget=forms.TextInput(),
    )
    test_date_count = forms.IntegerField(
        initial=6,
        label="Test date count",
    )

    def __init__(self, *args, **kwargs):
        self._course = kwargs.pop("course", None)
        instance = kwargs.pop("instance", None)
        super().__init__(*args, **kwargs)
        if self._course is not None:
            self.fields["instructor"].queryset = self._get_instructor_choices()
        # Pre-populate form fields from instance (editing)
        if instance is not None and not self.data:
            self.initial["title"] = instance.title or ""
            self.initial["semester"] = instance.semester or ""
            self.initial["study_program"] = instance.study_program or ""
            self.initial["course_level"] = instance.course_level or ""
            if instance.instructor:
                self.initial["instructor"] = instance.instructor_id
            self.initial["status"] = instance.status
            self.initial["start_date"] = instance.start_date
            self.initial["end_date"] = instance.end_date
            self.initial["weeks"] = instance.weeks
            # excluded_weeks as comma-separated string for display
            ew = instance.excluded_weeks or []
            self.initial["excluded_weeks"] = ",".join(str(w) for w in ew) if ew else ""
            self.initial["test_date_count"] = instance.test_date_count

    def _get_instructor_choices(self):
        """Combine all staff users with course instructors."""
        User = get_user_model()
        staff_pks = CourseUser.objects.filter(
            course=self._course, is_instructor=True
        ).values_list("user_id", flat=True)
        return User.objects.filter(
            models.Q(is_staff=True) | models.Q(pk__in=staff_pks)
        ).distinct().order_by("username")

    def clean_semester(self):
        semester = self.cleaned_data.get("semester", "").strip()
        if not semester:
            return semester
        status = self.data.get("status", "")
        if status == "demo":
            return semester
        import re
        pattern = r"^\d{4}-(SS|WS)$"
        if not re.match(pattern, semester):
            raise forms.ValidationError(
                "Semester must look like 2026-WS or 2026-SS."
            )
        return semester
