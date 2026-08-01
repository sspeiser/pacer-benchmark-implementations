"""Forms for the courses app."""

from __future__ import annotations

from datetime import date, time

from django.db import models  # type: ignore[attr-defined]
from accounts.models import User as AccountUser


class CreateTestDatesForm(forms.Form):
    """Form for generating test dates."""

    first_date = forms.DateField(
        label="Date of the first test", widget=forms.DateInput(attrs={"type": "date"})
    )
    first_time = forms.TimeField(
        label="Time of test", widget=forms.TimeInput(attrs={"type": "time"})
    )
    interval = forms.IntegerField(label="Interval in weeks between tests", min_value=1, max_value=30)
    number_of_tests = forms.IntegerField(label="Number of test dates to generate", min_value=1, max_value=30)


class CourseRunForm(forms.Form):
    """Course run identity form with title, semester (optional unless demo), 
    study program select, course level select, instructor selector showing all staff + course instructors by username as visible text,
    and status dropdown with values active/completed/demo."""

    class Status(models.TextChoices):  # type: ignore[name-defined]
        ACTIVE = "active", "Active"
        COMPLETED = "completed", "Completed"
        DEMO = "demo", "Demo"

    title = forms.CharField(label="Title", max_length=255, required=True)
    semester = forms.CharField(
        label="Semester (YYYY-SS or YYYY-WS)", 
        max_length=20, required=False, widget=forms.TextInput(attrs={"type": "text"})
    )
    study_program = forms.ChoiceField(label="Study program", choices=[("BIF","BIF"), ("BWI","BWI")])
    course_level = forms.ChoiceField(label="Course level", choices=[("PRO-1","PRO-1"), ("PRO-2","PRO-2")])
