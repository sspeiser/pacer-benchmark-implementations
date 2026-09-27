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
    path('<slug:slug>/tests/register/', views.register_for_test, name='register_for_test'),
    path('<slug:slug>/tests/unregister/<int:registration_id>/', views.unregister_from_test, name='unregister_from_test'),

    # Instructor views
    path('<slug:slug>/instructor/', instructor_views.instructor_dashboard, name='instructor_dashboard'),
    # Course-wide overview removed from sidebar per spec, but route kept for backward compat
    path('<slug:slug>/instructor/overview/', instructor_views.participant_overview, name='participant_overview'),
    path('<slug:slug>/instructor/requests/', instructor_views.manage_access_requests, name='manage_access_requests'),
    path('<slug:slug>/instructor/requests/<int:request_id>/approve/', instructor_views.approve_access_request, name='approve_access_request'),
    path('<slug:slug>/instructor/requests/<int:request_id>/reject/', instructor_views.reject_access_request, name='reject_access_request'),
    # Participant management (legacy route kept)
    path('<slug:slug>/instructor/participants/', instructor_views.manage_participants, name='manage_participants'),
    path('<slug:slug>/instructor/participants/<int:course_user_id>/remove/', instructor_views.remove_participant, name='remove_participant'),
    path('<slug:slug>/instructor/participants/<int:course_user_id>/change-pace/', instructor_views.change_participant_pace, name='change_participant_pace'),

    # ----- RUN-NAMESPACED ROUTES (new per spec 003) -----
    # Run-level overview (showing only that run's participants)
    path(
        '<slug:slug>/instructor/courseruns/<int:course_run_id>/',
        instructor_views.run_participant_overview,
        name='run_participant_overview',
    ),

    # Course runs management (list page with View action)
    path('<slug:slug>/instructor/courseruns/', instructor_views.manage_course_runs, name='manage_course_runs'),
    path('<slug:slug>/instructor/courseruns/new/', instructor_views.create_course_run, name='create_course_run'),

    # Run-scoped schedule and test-dates pages
    path(
        '<slug:slug>/instructor/courseruns/<int:course_run_id>/edit/',
        instructor_views.edit_course_run,
        name='edit_course_run',
    ),
    path(
        '<slug:slug>/instructor/courseruns/<int:course_run_id>/schedule/',
        instructor_views.course_run_schedule,
        name='course_run_schedule',
    ),
    path(
        '<slug:slug>/instructor/courseruns/<int:course_run_id>/test-dates/',
        instructor_views.course_run_test_dates,
        name='course_run_test_dates',
    ),
    path(
        '<slug:slug>/instructor/courseruns/<int:course_run_id>/create-test-dates/',
        instructor_views.create_test_dates,
        name='create_test_dates',
    ),

    # Enrollments (run-scoped) -- show only this run's participants
    path(
        '<slug:slug>/instructor/courseruns/<int:course_run_id>/enrollments/',
        instructor_views.run_enrollments,
        name='run_enrollments',
    ),

    # Enrollment actions (POST from run enrollment pages)
    path(
        '<slug:slug>/instructor/courseruns/<int:course_run_id>/enrollment/add/',
        instructor_views.add_to_run_enrollment,
        name='add_run_enrollment',
    ),
    path(
        '<slug:slug>/instructor/courseruns/<int:course_run_id>/enrollment/remove/',
        instructor_views.remove_from_run_enrollment,
        name='remove_run_enrollment',
    ),

    # Test date exports / results (legacy)
    path(
        '<slug:slug>/instructor/test-dates/<int:test_date_id>/export/',
        instructor_views.export_test_date_registrations,
        name='export_test_date_registrations',
    ),
    path(
        '<slug:slug>/instructor/test-dates/<int:test_date_id>/results/',
        instructor_views.record_test_results,
        name='record_test_results',
    ),
]
