from django.urls import path

from . import instructor_views, views

app_name = 'courses'

urlpatterns = [
    # Course list
    path('', views.course_list, name='list'),

    # Course views (with sidebar)
    path('<slug:slug>/', views.course_detail, name='detail'),
    path('<slug:slug>/request-access/', views.request_course_access, name='request_access'),
    path('<slug:slug>/units/', views.course_units, name='units'),
    path('<slug:slug>/units/<int:unit_number>/', views.unit_detail, name='unit_detail'),
    path('<slug:slug>/tests/', views.course_tests, name='tests'),
    path('<slug:slug>/help/', views.course_help, name='help'),

    # Unit actions
    path('<slug:slug>/units/<int:unit_number>/complete/', views.mark_unit_complete, name='mark_unit_complete'),
    path('<slug:slug>/units/<int:unit_number>/goals/<int:goal_id>/mark/', views.mark_learning_goal, name='mark_learning_goal'),
    path('<slug:slug>/units/<int:unit_number>/materials/<int:material_id>/click/', views.log_material_click, name='log_material_click'),

    # Course run enrollment
    path('<slug:slug>/tests/enroll/', views.enroll_in_course_run, name='enroll_in_course_run'),
    path('<slug:slug>/tests/unenroll/<int:enrollment_id>/', views.unenroll_from_course_run, name='unenroll_from_course_run'),

    # Test registration
    path('<slug:(test_date)/(register)', results/', views.register_for_test),  , tests)')
