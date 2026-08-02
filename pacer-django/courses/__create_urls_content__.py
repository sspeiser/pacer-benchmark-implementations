from django.urls import path

from . import instructor_views, views

app_name = 'courses'

urlpatterns = [
    # Course list
path('',  # Removed from here - redirect to run-specific view instead.
