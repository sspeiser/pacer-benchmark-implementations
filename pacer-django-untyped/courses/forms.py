"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""


import re

from django import forms

from accounts.models import User

from .models import CourseRun, CourseUser

# A semester is a four-digit year, a hyphen, then SS (summer) or WS (winter):
SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")
SEMESTER_FORMAT_MESSAGE = "Semester must look like 2026-WS or 2026-SS."


class CourseRunForm(forms.ModelForm):
    """
    Create/edit form for a course run's identity and schedule.

    The run's course is fixed by the page it is rendered on and is not a
    field of this form. The semester format is enforced for every status
    except Demo, which may carry any semester text (or none).
    """

    semester = forms.CharField(
        required=False,
        max_length=10,
        label="Semester",
        help_text='e.g. "2026-WS" (summer: "2026-SS"). Demo runs may use any text.',
    )
    study_program = forms.ChoiceField(
        choices=[("", ""), *list(CourseRun.StudyProgram.choices)],
        required=False,
        label="Study program",
    )
    course_level = forms.ChoiceField(
        choices=[("", ""), *list(CourseRun.CourseLevel.choices)],
        required=False,
        label="Course level",
    )
    instructor = forms.ModelChoiceField(
        queryset=User.objects.none(),
        required=False,
        label="Instructor",
    )
    excluded_weeks = forms.CharField(
        required=False,
        label="Excluded weeks",
        help_text="Week numbers to omit from scheduling, comma-separated (e.g. 3, 7).",
    )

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

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)

        # Candidate instructors: every staff user together with every
        # instructor of the course. The currently assigned instructor is
        # always among the options.
        if course is None and self.instance and self.instance.pk:
            course = self.instance.course
        candidates = User.objects.filter(is_staff=True)
        if course is not None:
            instructor_ids = (
                CourseUser.objects.filter(course=course, is_instructor=True)
                .values_list("user_id", flat=True)
            )
            candidates = candidates | User.objects.filter(id__in=list(instructor_ids))
        assigned = self.instance.instructor if self.instance.pk else None
        if assigned is not None:
            candidates = candidates | User.objects.filter(pk=assigned.pk)
        self.fields["instructor"].queryset = candidates.order_by("username")

        if self.instance.pk:
            weeks = self.instance.excluded_weeks or []
            self.initial["excluded_weeks"] = ", ".join(str(week) for week in weeks)
            self.fields["excluded_weeks"].initial = self.initial["excluded_weeks"]
        else:
            self.fields["excluded_weeks"].initial = ""

    def clean(self):
        cleaned_data = super().clean()

        status = cleaned_data.get("status")
        semester = (cleaned_data.get("semester") or "").strip()
        if (
            status != CourseRun.Status.DEMO
            and semester
            and not SEMESTER_RE.match(semester)
        ):
            self.add_error("semester", SEMESTER_FORMAT_MESSAGE)

        raw_weeks = cleaned_data.get("excluded_weeks") or ""
        raw_weeks = raw_weeks.strip().strip("[]").strip()
        weeks = []
        valid = True
        for part in re.split(r"[,\s]+", raw_weeks):
            if not part:
                continue
            try:
                number = int(part)
            except ValueError:
                valid = False
                break
            if number < 1:
                valid = False
                break
            weeks.append(number)
        if not valid:
            self.add_error("excluded_weeks", "Excluded weeks must be week numbers, e.g. 3, 7.")
        else:
            cleaned_data["excluded_weeks"] = weeks
        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.excluded_weeks = sorted(
            set(self.cleaned_data.get("excluded_weeks") or [])
        )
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
