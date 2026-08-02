import re

from django import forms
from django.contrib.auth import get_user_model

from .models import CourseRun, CourseUser

User = get_user_model()


SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.Form):
    """Form for creating and editing course runs."""

    title = forms.CharField(
        label="Title",
        max_length=255,
        widget=forms.TextInput(
            attrs={"placeholder": "e.g. 2026-WS_BIF_PRO-1"}
        ),
    )
    semester = forms.CharField(
        label="Semester",
        max_length=9,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "e.g. 2026-WS"}),
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("", "— select —"), *CourseRun.StudyProgram.choices],
        required=False,
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("", "— select —"), *CourseRun.CourseLevel.choices],
        required=False,
    )
    instructor = forms.ChoiceField(
        label="Instructor",
        required=False,
        widget=forms.Select,
    )
    status = forms.ChoiceField(
        label="Status",
        choices=CourseRun.Status.choices,
        initial=CourseRun.Status.ACTIVE,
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
        label="Excluded weeks",
        required=False,
        widget=forms.TextInput(
            attrs={"placeholder": "Comma-separated week numbers, e.g. 5,7"}
        ),
    )
    test_date_count = forms.IntegerField(
        label="Test date count",
        initial=6,
        min_value=0,
    )

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course
        if course is not None:
            self._build_instructor_choices()

    def _build_instructor_choices(self):
        """Build instructor select with staff users + course instructors."""
        assert self.course is not None
        candidates = set()

        # All staff users
        candidates.update(User.objects.filter(is_staff=True).values_list("id", flat=True))

        # All instructors of this course
        course_instructor_ids = CourseUser.objects.filter(
            course=self.course, is_instructor=True
        ).values_list("user_id", flat=True)
        candidates.update(course_instructor_ids)

        # Always include the currently assigned instructor if editing
        instance = self.instance if hasattr(self, "instance") else None
        if instance is not None and getattr(instance, "instructor_id", None):
            candidates.add(instance.instructor_id)

        users = User.objects.filter(id__in=candidates).order_by("username")
        self.fields["instructor"].choices = [
            ("", "— select —"), *[(u.id, u.username) for u in users]
        ]

    def clean(self):
        cleaned = super().clean()
        semester = cleaned.get("semester", "").strip()
        status = cleaned.get("status", "")

        # Semester format validation — exempt for Demo runs
        if semester and status != CourseRun.Status.DEMO and not SEMESTER_PATTERN.match(semester):
            self.add_error(
                "semester",
                "Semester must look like 2026-WS or 2026-SS.",
            )

        # Date validation
        start = cleaned.get("start_date")
        end = cleaned.get("end_date")
        if start and end and end < start:
            self.add_error("end_date", "End date must be after start date.")

        return cleaned

    def clean_excluded_weeks(self):
        raw = self.cleaned_data.get("excluded_weeks", "").strip()
        if not raw:
            return []
        try:
            return [int(w.strip()) for w in raw.split(",") if w.strip()]
        except ValueError:
            raise forms.ValidationError(
                "Enter comma-separated week numbers."
            ) from None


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
