"""
Authentication utilities for the accounts app.

This module provides type-safe utilities for accessing authenticated users
in Django views that are protected by @login_required.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.http import HttpRequest

if TYPE_CHECKING:
    from .models import User


def get_authenticated_user(request: HttpRequest) -> User:
    """
    Get the authenticated user from a request.

    Use this in views protected by @login_required to get a properly
    typed User object instead of User | AnonymousUser.

    Args:
        request: Django HttpRequest (must be from a @login_required view)

    Returns:
        The authenticated User object

    Raises:
        AssertionError: If called on an unauthenticated request (dev only)

    Example:
        @login_required
        def my_view(request: HttpRequest) -> HttpResponse:
            user = get_authenticated_user(request)
            # user is now typed as User, not User | AnonymousUser
            courses = Course.objects.filter(users=user)
    """

    assert request.user.is_authenticated, "User must be authenticated"
    # The assert narrows the type at runtime, django-stubs understands this
    return request.user
