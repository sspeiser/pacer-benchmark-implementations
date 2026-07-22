from django.urls import path

from . import views

app_name = 'legal'

urlpatterns = [
    path('impressum', views.impressum, name='impressum'),
    path('privacy', views.privacy, name='privacy'),
    path('consent', views.consent, name='consent'),
]