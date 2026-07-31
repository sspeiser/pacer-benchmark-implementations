

from django import forms

class CreateTestDatesForm(forms.Form):
    """Form for generating test dates (existing functionality)."""

    first_date = forms.DateField(
        label="Date of first test", widget=forms.DateInput(attrs={"type": "date"})
    )
    first_time = forms.TimeField(
        label="Time of test", widget=forms.TimeInput(attrs={"type": "time"})
    )
    interval = forms.IntegerField(label="Interval in weeks between tests", min_value=1, max_value=30)


class CourseRunForm(forms.Form):
    """Base form for creating/editing course runs."""

    semester = forms.CharField(max_length=20, required=False)
