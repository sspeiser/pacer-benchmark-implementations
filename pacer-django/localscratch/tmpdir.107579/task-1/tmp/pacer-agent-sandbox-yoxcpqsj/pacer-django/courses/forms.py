"""Forms for the courses app."""

import re
from typing import TYPE_CHECKING, Optional, Union, cast

if TYPE_CHECKING:
    from .models import CourseRun


class CreateTestDatesForm(forms.Form):  # type: ignore[name-defined]