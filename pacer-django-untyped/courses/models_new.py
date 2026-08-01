"""Course models for the Pacer application. Core domain entities."""


from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import models, transaction
from django.utils.text import slugify


def _get_scale_for_test(test):
    """Get conversion divisor (points per test position)."""
    if not hasattr(test, 'running_number') or test.running_number < 1:
        return None
