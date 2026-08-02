from django.urls import path

from . import instructor_views, views as participant_views

app_name = 'courses'

urlpatterns = [
    # Course list
    path('', participant_views.course_list, name='list'),

    # Course views (with sidebar) - using lowercase naming to match the spec's snake_case conventions
    path('<slug:slug>/', participant_views.course_detail, name='detail'),
    path('<slug:slug>/request-access/', participant_views.request_course_access, name='request_access'),
    path('<slug:slug>/units/', participant_views.course_units, name='units'),
    path('<slug:slug>/units/<int:unit_number>/', participant_views.unit_detail, name='unit_detail'),
    path('<slug:slug>/tests/', participant_views.course_tests, name='tests'),
    path('<slug:slug>/help/', participant_views.course_help, name='help'),

    # Unit actions
    path('<slug:slug>/units/<int:unit_number>/complete/', participant_views.mark_unit_complete, name='mark_unit_complete'),
    path('<slug:slug>/units/<int:unit_number>/goals/<int:goal_id>/mark/', participant_views.mark_learning_goal, name='mark_learning_goal'),
    path('<slug:slug>/units/<int:unit_number>/materials/<int:material_id>/click/', participant_views.log_material_click, name='log_material_click'),

    # Course run enrollment (using snake_case names)
    path('<slug:slug>/tests/enroll/', participant_views.enroll_in_course_run, name='enroll_in_course_run'),
    path('<slug:slug>/tests/unenroll/<int:enrollment_id>/', participant_views.unenroll_from_course_run, name='unenroll_from_course_run'),

    # Test registration (using snake_case names)
    path('<slug:slug>/tests/register/', participant_views.register_for_test, name='register_for_test'),
    path('<slug:slug>/tests/unregister/<int:registration_id>/', participant_views.unregister_from_test, name='unregister_from_test'),

    # Instructor views - Dashboard and access requests (unchanged)
    path('<slug:slug>/instructor/', instructor_views.instructor_dashboard, name='instructor_dashboard'),
    path('<slug:slug>/instructor/requests/', instructor_views.manage_access_requests, name='manage_access_requests'),
    path('<slug:slug>/instructor/requests/<int:request_id>/approve/', instructor_views.approve_access_request, name='approve_access_request'),
    path('<slug:slug>/instructor/requests/<int:request_id>/reject/', instructor_views.reject_access_request, name='reject_access_request'),

    # Participants management (course-wide - unchanged)
    path('<slug:slug>/instructor/participants/', instructor_views.manage_participants, name='manage_participants'),
    path('<slug:slug>/instructor/participants/<int:course_user_id>/remove/', instructor_views.remove_participant, name='remove_participant'),
    path('<slug:slug>/instructor/participants/<int:course_user_id>/change-pace/', instructor_views.change_participant_pace, name='change_participant_pace'),

    # Course runs management (unchanged)
    path('<slug:slug>/instructor/courseruns/', instructor_views.manage_course_runs, name='manage_course_runs'),
    path('<slug:slug>/instructor/courseruns/new/', instructor_views.create_course_run, name='create_course_run'),
    path('<slug:slug>/instructor/courseruns/<int:course_run_id>/edit/', instructor_views.edit_course_run, name='edit_course_run'),

    # Course run overview and enrollments (new) - per-participant management scoped to a specific run
    path('<slug:slug>/instructor/courseruns/<int:course_run_id>/', participant_views.run_overview, name='run_overview'),
    path('<slug:slug>/instructor/courseruns/<int:course_run_id>/testdates/', instructor_views.course_run_test_dates, name='course_run_test_dates'),

    # Instructor schedule (using snake_case names)
    path('<slug:slug>/instructor/courseruns/<int:course_run_id>/schedule/', participant_views.schedule_page_view, name='run_schedule'),

    # Course run enrollments page - per-participant manage scoped to this specific run
    path('<slug:slug>/instructor/courseruns/<int:course_run_id>/enrollments/', instructor_views.run_enrollments, name='run_enrollments'),

    # Create test dates and export (unchanged)
    path('<slug:slug>/instructor/courseruns/<int:course_run_id>/create-test-dates/', instructor_views.create_test_dates, name='create_test_dates'),
    path('<slug:slug>/instructor/test-dates/<int:test_date_id>/export/', instructor_views.export_test_date_registrations, name='export_test_date_registrations'),

]
