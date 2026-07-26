import re

from django import forms

from .models import CourseRun, CourseUser

SEMBER_REGEX = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing course runs.

    Validates semester format (unless status is Demo), populates instructor
    candidates from staff users plus course instructors.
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
        if course is not None:
            self._populate_instructor_choices()
        # Default values for new runs
        if not self.instance.pk:
            self.fields["weeks"].initial = 12
            self.fields["test_date_count"].initial = 6
            self.fields["excluded_weeks"].initial = []
            self.fields["status"].initial = CourseRun.Status.ACTIVE

    def _populate_instructor_choices(self):
        """Offer every staff user plus every instructor of the course."""
        from django.contrib.auth import get_user_model

        _user_model = get_user_model()
        # Start with staff users
        candidates = set(
            _user_model.objects.filter(is_staff=True).values_list("id", flat=True)
        )
        # Add course instructors (may not be staff)
        course_instructor_ids = CourseUser.objects.filter(
            course=self.course, is_instructor=True
        ).values_list("user_id", flat=True)
        candidates.update(course_instructor_ids)
        # Always include the run's currently assigned instructor
        if self.instance.pk and self.instance.instructor_id:
            candidates.add(self.instance.instructor_id)
        # Build sorted choice list by username
        users = _user_model.objects.filter(id__in=candidates).order_by("username")
        self.fields["instructor"].queryset = users

    def clean(self):
        cleaned = super().clean()
        semester = cleaned.get("semester", "") or ""
        status = cleaned.get("status", CourseRun.Status.ACTIVE)
        # Demo runs are exempt from semester format validation
        if (
            status != CourseRun.Status.DEMO
            and semester
            and not SEMBER_REGEX.match(semester)
        ):
            self.add_error(
                "semester",
                "Semester must look like 2026-WS or 2026-SS.",
            )
        # Normalize excluded_weeks: empty string should become empty list
        ew = cleaned.get("excluded_weeks")
        if not ew:
            cleaned["excluded_weeks"] = []
        return cleaned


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
