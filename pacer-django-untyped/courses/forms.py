import re

from django import forms
from django.contrib.auth import get_user_model

from .models import CourseRun, CourseUser


class CourseRunForm(forms.ModelForm):
    """Form for creating and editing a course run with identity attributes."""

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
        }

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course
        if course:
            self._populate_instructor_choices()
        # Make semester optional
        self.fields["semester"].required = False

    def _populate_instructor_choices(self):
        """Populate instructor choices with staff users and course instructors."""
        User = get_user_model()
        candidates = set()

        # All staff users
        candidates.update(User.objects.filter(is_staff=True).values_list("id", flat=True))

        # All instructors of the course
        if self.course:
            instructor_ids = CourseUser.objects.filter(
                course=self.course, is_instructor=True
            ).values_list("user_id", flat=True)
            candidates.update(instructor_ids)

        # Always include current run's instructor if any
        if self.instance and self.instance.instructor_id:
            candidates.add(self.instance.instructor_id)

        # Build choices
        users = User.objects.filter(id__in=candidates).order_by("username")
        choices = [("", "—")] + [(u.id, u.username) for u in users]
        self.fields["instructor"].choices = choices

    def clean(self):
        cleaned = super().clean()
        semester = cleaned.get("semester")
        status = cleaned.get("status")

        # Demo runs are exempt from semester format validation
        if status != CourseRun.Status.DEMO and semester:
            pattern = re.compile(r"^\d{4}-(SS|WS)$")
            if not pattern.match(semester):
                self.add_error(
                    "semester",
                    "Semester must look like 2026-WS or 2026-SS.",
                )
        return cleaned

    def save(self, commit=True):
        instance = super().save(commit=False)
        # Set the course from context (not in form fields)
        if self.course:
            instance.course = self.course
        if commit:
            instance.save()
        return instance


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
