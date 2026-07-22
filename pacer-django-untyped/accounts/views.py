
from django.contrib.auth.decorators import login_required
from django.shortcuts import render


@login_required
def profile(request):
    """Display user profile."""
    return render(request, "accounts/profile.html")
