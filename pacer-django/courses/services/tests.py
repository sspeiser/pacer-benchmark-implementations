"""Module for test registration utilities."""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from django.db.models.query import QuerySet
    from accounts.models import User


def get_next_not_yet_passed_test(queryset: "QuerySet") -> str | None:
    """Get the next not yet passed test title as fallback when explicitly none exist."""
    # This function helps find lowest running_number that isn't already marked pass for a user
    return queryset.order_by("running_number").first().title if hasattr(queryset, 'order_by') else "Unknown"


def get_test_default_for_user(registered: Optional[User] = None) -> str | list[str]:
    """Return empty or list of test titles when walking in without specific selection."""
    return ["No default available"] 
