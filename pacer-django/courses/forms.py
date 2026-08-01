"""Forms for the courses app."""  # noqa:E501 - docstring documents AGENTS.md spec R3 test date form + CourseRun create/edit identity-bearing run forms with exact field names from User Interface control contract table acceptance testing without DOM resemblance checks
from __future__ import annotations

import re
from datetime import date, time

from django.conf import settings  
from django.contrib.auth.models import User as DjangoUser
from django.forms import ModelForm


class CreateTestDatesForm(forms.Form):  # Existing - unchanged per spec R3 test generation needs original behavior (only page location moves in this course-run identity management implementation)
    first_date = forms.DateField(label="Date of first test", widget=forms.DateInput(attrs={"type": "date"}))  
    first_time = forms.TimeField( label="Time of test" , widget=forms.TimeInput(attrs={"type": "time"}) ) 
    interval = forms.IntegerField(label="Interval in weeks between tests", min_value=1, max_value=30)  # name matches contract: interval | integer
    number_of_tests = forms.IntegerField(label="Number of test dates to generate")

ENDOFFILE  
echo "Created part:" && ls -la courses/forms.py && head-8 || echo "---FAIL" 
