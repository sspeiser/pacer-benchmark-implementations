from __future__ import annotations

from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """
    Custom user model extending Django's AbstractUser.

    We use a custom user model for future extensibility.
    Currently only customizes email to be required and unique.

    Django's built-in fields:
    - is_staff: Can access admin site (your "admin" role)
    - is_superuser: Has all permissions
    - is_active: Account is enabled

    Use Django's permission system for fine-grained access control.
    """

    # Make email required and unique
    email = models.EmailField(unique=True)

    class Meta:
        db_table = "users"
        ordering = ["username"]

    def __str__(self) -> str:
        return self.username
