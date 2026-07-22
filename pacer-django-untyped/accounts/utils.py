"""
Authentication utilities for the accounts app.

This module provides type-safe utilities for accessing authenticated users
in Django views that are protected by @login_required.
"""




def get_authenticated_user(request):
    """
    Get the authenticated user from a request.

    Use this in views protected by @login_required to get a properly
    typed User object instead of User | AnonymousUser.

    Args:

    Returns:
        The authenticated User object

    Raises:

    Example:
        @login_required
        def my_view(request):
            user = get_authenticated_user(request)
            # user is now typed as User, not User | AnonymousUser
            courses = Course.objects.filter(users=user)
    """

    assert request.user.is_authenticated, "User must be authenticated"
    # The assert narrows the type at runtime, django-stubs understands this
    return request.user
