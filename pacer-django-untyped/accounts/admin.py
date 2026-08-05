from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    """
    Custom user admin.

    Uses Django's built-in UserAdmin with email customization.

    Role/Permission Guide:
    - is_staff: Can access admin site
    - is_superuser: Has all permissions
    - Use Groups/Permissions for fine-grained control
    """

    list_display = ("username", "email", "is_staff", "is_superuser", "is_active")
    list_filter = ("is_staff", "is_superuser", "is_active", "groups")
    search_fields = ("username", "email", "first_name", "last_name")

    # Email is now required, add it to the user creation form
    add_fieldsets = (
        *BaseUserAdmin.add_fieldsets,
        ("Contact Info", {"fields": ("email",)}),
    )
