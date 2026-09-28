"""
URL patterns for course-related views.

Routes between app-specific pages including course detail, unit browsing,
instructor dashboard etc. All paths are namespaced under 'courses' prefix.
"""

from django.urls import path

import courses.instructor_views as instructor_views
import courses.views as views

app_name = "courses"

urlpatterns: list[path] = [
    # ------------------------------------------------------------------
    # 1) Course overview (read-only)
    # ------------------------------------------------------------------
    path(
        "",
        views.course_list,
        name="list",
    ),
    path(
        "<slug:slug>/",
        views.course_detail,
        name="detail",
    ),
    path(
        "<slug:slug>/units/",
        views.course_units,
        name="units",
    ),
    path(
        "<slug:slug>/units/<int:unit_id>/",
        views.unit_detail,
        name="unit_detail",
    ),
    path(
        "<slug:slug>/tests/",
        views.course_tests,
        name="tests",
    ),
    path(
        "<slug:slug>/help/",
        views.course_help,
        name="help",
    ),
    # ------------------------------------------------------------------
    # 2) Access & enrollment (POST only actions)
    # ------------------------------------------------------------------
    path(
        "<slug:slug>/units/<int:unit_id>/mark_learning_goal/",
        views.mark_learning_goal,
        name="mark_learning_goal",
    ),
    path(
        "<slug:slug>/units/<int:unit_id>/complete/",
        views.mark_unit_complete,
        name="mark_unit_complete",
    ),
    path(
        "<slug:slug>/units/<int:unit_id>/material_click/",
        views.log_material_click,
        name="log_material_click",
    ),
    path(
        "<slug:slug>/request_access/",
        views.request_course_access,
        name="request_access",
    ),
    path(
        "<slug:slug>/enroll_in_course_run/",
        views.enroll_in_course_run,
        name="enroll_in_course_run",
    ),
    path(
        "<slug:slug>/unenroll/<int:enrollment_id>/",
        views.unenroll_from_course_run,
        name="unenroll_from_course_run",
    ),
    # Test registration/unregistration
    path(
        "<slug:slug>/register_for_test/",
        views.register_for_test,
        name="register_for_test",
    ),
    path(
        "<slug:slug>/unregister_from_test/",
        views.unregister_from_test,
        name="unregister_from_test",
    ),
    # ------------------------------------------------------------------
    # 3) Instructor Dashboard - requires instructor role via @with_course_context
    # ------------------------------------------------------------------
    path(
        "<slug:slug>/instructor/dashboard/",
        instructor_views.instructor_dashboard,
        name="instructor_dashboard",
    ),
    # Access Request Management
    path(
        "<slug:slug>/instructor/access_requests/approve/<int:request_id>/",
        instructor_views.approve_access_request,
        name="approve_access_request",
    ),
    path(
        "<slug:slug>/instructor/access_requests/reject/<int:request_id>/",
        instructor_views.reject_access_request,
        name="reject_access_request",
    ),
    path(
        "<slug:slug>/instructor/access_requests/",
        instructor_views.manage_access_requests,
        name="manage_access_requests",
    ),
    # Participant Management - requires instructor role via @with_course_context
    path(
        "<slug:slug>/instructor/participants/overview/",
        instructor_views.participant_overview,
        name="participant_overview",
    ),
    path(
        "<slug:slug>/instructor/course_runs/",
        instructor_views.manage_participants,
        name="manage_participants",
    ),
    path(
        "<slug:slug>/instructor/remove_participant/<int:course_user_id>/",
        instructor_views.remove_participant,
        name="remove_participant",
    ),
    path(
        "<slug:slug>/instructor/change_pace/<int:course_user_id>/",
        instructor_views.change_participant_pace,
        name="change_participant_pace",
    ),
    # ------------------------------------------------------------------
    # 4) Course Run Management (NEW - relocated test dates & schedule)
    # ------------------------------------------------------------------
    path(
        "<slug:slug>/instructor/courseruns/",
        instructor_views.manage_course_runs,
        name="manage_course_runs",
    ),
    path(
        "<slug:slug>/instructor/courseruns/create/",
        instructor_views.create_course_run,
        name="create_course_run",
    ),
    path(
        "<slug:slug>/instructor/courseruns/<int:course_run_id>/edit/",
        instructor_views.edit_course_run,
        name="edit_course_run",
    ),
    path(
        "<slug:slug>/instructor/courseruns/<int:course_run_id>/testdates/",
        instructor_views.create_test_dates,
        name="create_test_dates",
    ),
    path(
        "<slug:slug>/instructor/courseruns/<int:course_run_id>/schedule/",
        instructor_views.course_run_schedule,
        name="course_run_schedule",
    ),
    # ------------------------------------------------------------------
    # 5) Test-date CSV export (instructor)
    # ------------------------------------------------------------------
    path(
        "<slug:slug>/test_dates/<int:test_date_id>/results/",
        instructor_views.record_test_results,
        name="record_test_results",
    ),
    path(
        "<slug:slug>/test_dates/<int:test_date_id>/csv_export/",
        instructor_views.export_test_date_registrations,
        name="export_csv",
    ),
]
