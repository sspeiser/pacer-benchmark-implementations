
from typing import Any

from django.contrib.auth.backends import ModelBackend
from django.http import HttpRequest

from accounts.models import User


class EmailBackend(ModelBackend):
    """Authenticate using email address instead of username."""

    def authenticate(
        self,
        request: HttpRequest | None = None,
        username: str | None = None,
        password: str | None = None,
        **kwargs: Any,
    ) -> User | None:
        try:
            user = User.objects.get(email=username)  # type: ignore[arg-type]
        except User.DoesNotExist:
            return None
        if password and user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
