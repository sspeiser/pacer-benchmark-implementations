"""
Instructor-specific views for course management.

All views in this file require instructor role, enforced by
@with_course_context(require_instructor=True).

The ctx object provides:
- ctx.course: The course being managed
- ctx.is_instructor: Always True in this file
- ctx.is_staff, ctx.is_superuser: Global permissions
"""


import csv
import json
import math
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db.models import Count, Max
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from .decorators import with_course_context
from .forms import CourseRunForm, CreateTestDatesForm
from django.contrib.auth import get_user_model

from .models import (
    CourseAccessRequest,
    CourseRun,
    CourseRunEnrollment,
    CourseUser,
    Test,
    TestDate,
    TestRegistration,
    TestResult,
    Unit,
)
from .services import ProgressCalculator


@login_required
@with_course_context(require_instructor=True)
def instructor_dashboard(
    request, slug, ctx = None
):
    """
    Instructor dashboard for a course.

    Shows:
    - Pending access requests
    - Course statistics
    - Quick actions
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    # Get pending access requests
    pending_requests = CourseAccessRequest.objects.filter(course=course).select_related(
        "user"
    )

    # Get course statistics
    stats = {
        "total_participants": CourseUser.objects.filter(
            course=course, is_participant=True
        ).count(),
        "total_instructors": CourseUser.objects.filter(
            course=course, is_instructor=True
        ).count(),
        "pending_requests": pending_requests.count(),
        "total_units": course.units.count(),
    }

    # Get participants grouped by pace
    participants_by_pace = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .values("pace")
        .annotate(count=Count("id"))
    )

    pace_breakdown = {
        item["pace"]: item["count"] for item in participants_by_pace
    }

    calc = ProgressCalculator(course)
    overview = calc.get_participant_overview()
    stats2 = calc.get_summary_stats()

    return render(
        request,
        "courses/instructor_dashboard.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "dashboard",
            "pending_requests": pending_requests,
            "stats": stats,
            "pace_breakdown": pace_breakdown,
            "pace_choices": CourseUser.PaceLevel.choices,
            "overview": overview,
            "stats2": stats2,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def manage_access_requests(
    request, slug, ctx = None
):
    """
    View and manage course access requests.

    Instructors can approve or reject requests here.
    """
    assert ctx is not None

    pending_requests = (
        CourseAccessRequest.objects.filter(course=ctx.course)
        .select_related("user")
        .order_by("-requested_at")
    )

    return render(
        request,
        "courses/manage_access_requests.html",
        {
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_access",
            "pending_requests": pending_requests,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def approve_access_request(
    request, slug, request_id, ctx = None
):
    """
    Approve a course access request and enroll user as participant.

    Creates a CourseUser with participant role and specified pace level.
    """
    assert ctx is not None

    if request.method != "POST":
        return redirect("courses:instructor_dashboard", slug=slug)

    access_request = get_object_or_404(
        CourseAccessRequest, id=request_id, course=ctx.course
    )

    # Get pace level from form (default to NORMAL)
    pace = request.POST.get("pace", CourseUser.PaceLevel.NORMAL)

    # Validate pace level
    valid_paces = [choice[0] for choice in CourseUser.PaceLevel.choices]
    if pace not in valid_paces:
        messages.error(request, f"Invalid pace level: {pace}")
        return redirect("courses:instructor_dashboard", slug=slug)

    # Create CourseUser enrollment
    CourseUser.objects.create(
        user=access_request.user, course=ctx.course, is_participant=True, pace=pace
    )

    # Delete the access request
    username = access_request.user.username
    access_request.delete()

    messages.success(
        request, f"Approved! {username} is now enrolled as a participant ({pace} pace)."
    )

    return redirect("courses:instructor_dashboard", slug=slug)


@login_required
@with_course_context(require_instructor=True)
def reject_access_request(
    request, slug, request_id, ctx = None
):
    """
    Reject a course access request.

    Deletes the access request without creating enrollment.
    """
    assert ctx is not None

    if request.method != "POST":
        return redirect("courses:instructor_dashboard", slug=slug)

    access_request = get_object_or_404(
        CourseAccessRequest, id=request_id, course=ctx.course
    )

    username = access_request.user.username
    access_request.delete()

    messages.info(request, f"Rejected access request from {username}.")

    return redirect("courses:instructor_dashboard", slug=slug)


@login_required
@with_course_context(require_instructor=True)
def manage_participants(
    request, slug, ctx = None
):
    """
    View and manage course participants.

    Shows list of all enrolled participants with their pace levels.
    Allows removing participants or changing their pace.
    """
    assert ctx is not None

    participants = (
        CourseUser.objects.filter(course=ctx.course, is_participant=True)
        .select_related("user")
        .order_by("user__username")
    )

    return render(
        request,
        "courses/manage_participants.html",
        {
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_participants",
            "participants": participants,
            "pace_choices": CourseUser.PaceLevel.choices,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def remove_participant(
    request, slug, course_user_id, ctx = None
):
    """
    Remove a participant from the course.

    If user is also an instructor, only removes participant role.
    Otherwise, deletes the CourseUser entirely.
    """
    assert ctx is not None

    if request.method != "POST":
        return redirect("courses:manage_participants", slug=slug)

    course_user = get_object_or_404(
        CourseUser, id=course_user_id, course=ctx.course, is_participant=True
    )

    username = course_user.user.username

    # If user is only a participant (not also instructor), delete entirely
    if not course_user.is_instructor:
        course_user.delete()
        messages.success(request, f"Removed {username} from the course.")
    else:
        # User is also instructor, just remove participant role
        course_user.is_participant = False
        course_user.pace = ""
        course_user.save()
        messages.success(
            request, f"Removed participant role from {username} (still an instructor)."
        )

    return redirect("courses:manage_participants", slug=slug)


@login_required
@with_course_context(require_instructor=True)
def change_participant_pace(
    request, slug, course_user_id, ctx = None
):
    """
    Change a participant's pace level.

    Validates the new pace and updates the CourseUser record.
    """
    assert ctx is not None

    if request.method != "POST":
        return redirect("courses:manage_participants", slug=slug)

    course_user = get_object_or_404(
        CourseUser, id=course_user_id, course=ctx.course, is_participant=True
    )

    new_pace = request.POST.get("pace")
    valid_paces = [choice[0] for choice in CourseUser.PaceLevel.choices]

    if new_pace in valid_paces:
        course_user.pace = new_pace
        course_user.save()
        messages.success(
            request, f"Changed {course_user.user.username}'s pace to {new_pace}."
        )
    else:
        messages.error(request, "Invalid pace level.")

    return redirect("courses:manage_participants", slug=slug)


@login_required
@with_course_context()
def manage_course_runs(
    request, slug, ctx = None
):
    """
    View and manage course runs.

    Lists all course runs in a table with semester, study program, course level,
    title, instructor, status, test dates count, enrolled count and actions.
    Supports filtering by status and scope (my runs / all runs).
    Default: no filter, every run of the course.
    """
    assert ctx is not None

    status_filter = request.GET.get("status", "")
    scope = request.GET.get("scope", "all")

    # Build queryset
    course_runs = CourseRun.objects.filter(course=ctx.course)

    if status_filter and status_filter != "all":
        course_runs = course_runs.filter(status=status_filter)

    if scope == "mine":
        course_runs = course_runs.filter(instructor=request.user)

    # Collect with counts (exclude staff from enrollment counts per Requirement 6)
    runs_with_counts = []
    for run in course_runs:
        test_date_count = TestDate.objects.filter(course_run=run).count()
        enrollment_count = CourseRunEnrollment.objects.filter(
            course_run=run
        ).exclude(user__is_staff=True).count()
        runs_with_counts.append({
            "run": run,
            "test_date_count": test_date_count,
            "enrollment_count": enrollment_count,
        })

    # Sort: semester descending (unset last within descending = very last),
    # then study_program ascending, course_level ascending
    def sort_key(item):
        r = item["run"]
        sem = r.semester if r.semester else ""
        has_sem = 0 if sem else 1
        return (has_sem, sem, r.study_program or "", r.course_level or "")

    runs_with_counts.sort(key=sort_key)
    # Reverse the non-unset ones for descending semester
    has_sem = [x for x in runs_with_counts if x["run"].semester]
    no_sem = [x for x in runs_with_counts if not x["run"].semester]
    has_sem.reverse()
    runs_with_counts = has_sem + no_sem

    return render(
        request,
        "courses/manage_course_runs.html",
        {
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "runs_with_counts": runs_with_counts,
            "status_filter": status_filter,
            "scope": scope,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def course_run_create(
    request, slug, ctx = None
):
    """
    Create a new course run for this course.
    """
    assert ctx is not None

    if request.method == "POST":
        form = CourseRunForm(request.POST, course=ctx.course)
        if form.is_valid():
            excluded = []
            ew = form.cleaned_data.get("excluded_weeks", "").strip()
            if ew:
                try:
                    excluded = [int(x.strip()) for x in ew.split(",") if x.strip()]
                except ValueError:
                    pass

            CourseRun.objects.create(
                course=ctx.course,
                title=form.cleaned_data["title"],
                semester=form.cleaned_data.get("semester", ""),
                study_program=form.cleaned_data.get("study_program", ""),
                course_level=form.cleaned_data.get("course_level", ""),
                instructor=form.cleaned_data.get("instructor"),
                status=form.cleaned_data["status"],
                start_date=form.cleaned_data["start_date"],
                end_date=form.cleaned_data["end_date"],
                weeks=form.cleaned_data["weeks"],
                excluded_weeks=excluded,
                test_date_count=form.cleaned_data["test_date_count"],
            )
            messages.success(request, "Course run created.")
            return redirect("courses:manage_course_runs", slug=slug)
    else:
        form = CourseRunForm(course=ctx.course)

    return render(
        request,
        "courses/course_run_form.html",
        {
            "form": form,
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "is_edit": False,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def course_run_edit(
    request, slug, course_run_id, ctx = None
):
    """
    Edit an existing course run.
    """
    assert ctx is not None
    course_run = get_object_or_404(CourseRun, id=course_run_id, course=ctx.course)

    if request.method == "POST":
        form = CourseRunForm(request.POST, course=ctx.course, initial={
            "title": course_run.title,
            "semester": course_run.semester,
            "study_program": course_run.study_program,
            "course_level": course_run.course_level,
            "instructor": course_run.instructor_id if course_run.instructor else None,
            "status": course_run.status,
            "start_date": course_run.start_date,
            "end_date": course_run.end_date,
            "weeks": course_run.weeks,
            "excluded_weeks": ",".join(str(x) for x in (course_run.excluded_weeks or [])),
            "test_date_count": course_run.test_date_count,
        })
        # Set from POST instead
        form = CourseRunForm(request.POST, course=ctx.course)
        if form.is_valid():
            excluded = []
            ew = form.cleaned_data.get("excluded_weeks", "").strip()
            if ew:
                try:
                    excluded = [int(x.strip()) for x in ew.split(",") if x.strip()]
                except ValueError:
                    pass

            course_run.title = form.cleaned_data["title"]
            course_run.semester = form.cleaned_data.get("semester", "")
            course_run.study_program = form.cleaned_data.get("study_program", "")
            course_run.course_level = form.cleaned_data.get("course_level", "")
            course_run.instructor = form.cleaned_data.get("instructor")
            course_run.status = form.cleaned_data["status"]
            course_run.start_date = form.cleaned_data["start_date"]
            course_run.end_date = form.cleaned_data["end_date"]
            course_run.weeks = form.cleaned_data["weeks"]
            course_run.excluded_weeks = excluded
            course_run.test_date_count = form.cleaned_data["test_date_count"]
            course_run.save()
            messages.success(request, "Course run updated.")
            return redirect("courses:manage_course_runs", slug=slug)
    else:
        initial = {
            "title": course_run.title,
            "semester": course_run.semester,
            "study_program": course_run.study_program,
            "course_level": course_run.course_level,
            "instructor": course_run.instructor_id if course_run.instructor else None,
            "status": course_run.status,
            "start_date": course_run.start_date,
            "end_date": course_run.end_date,
            "weeks": course_run.weeks,
            "excluded_weeks": ",".join(str(x) for x in (course_run.excluded_weeks or [])),
            "test_date_count": course_run.test_date_count,
        }
        form = CourseRunForm(initial=initial, course=ctx.course)

    return render(
        request,
        "courses/course_run_form.html",
        {
            "form": form,
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "is_edit": True,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def course_run_test_dates(
    request, slug, course_run_id, ctx = None
):
    """
    Test dates page for a specific course run.

    Shows test dates, offers recording results, exporting registrations,
    and generating new test dates.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    test_dates = TestDate.objects.filter(course_run=course_run).order_by("scheduled_at")

    return render(
        request,
        "courses/course_run_test_dates.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "current_course_run_id": course_run.id,
            "course_run": course_run,
            "test_dates": test_dates,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def create_test_dates(
    request, slug, course_run_id, ctx = None
):
    """
    Generate test dates for a course run.

    Handles form submission to bulk-create test dates with regular intervals.
    """
    assert ctx is not None

    if request.method == "POST":
        form = CreateTestDatesForm(request.POST)
        if form.is_valid():
            course_run = get_object_or_404(CourseRun, id=course_run_id)

            course_run.generate_test_dates(
                first_date=form.cleaned_data["first_date"],
                first_time=form.cleaned_data["first_time"],
                interval_weeks=form.cleaned_data["interval"],
                number_of_tests=form.cleaned_data["number_of_tests"],
                skip_dates=form.get_skip_dates(),
                remove_existing=form.cleaned_data["remove_existing_test_dates"],
            )
            return redirect("courses:manage_course_runs", slug=slug)
    else:
        form = CreateTestDatesForm()

    return render(
        request,
        "courses/create_test_dates.html",
        {
            "form": form,
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
        },
    )


@login_required
@with_course_context(require_instructor=True)
def export_test_date_registrations(
    request, slug, test_date_id, ctx = None
):
    """
    Export CSV of participants registered for a test date.

    CSV includes:
    - Participant data (id, username, email, first_name, last_name)
    - Test date
    - Test number
    - JSON field with user's test history (past dates and tests)
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run__course=course
    )

    # Get all registrations for this test date
    registrations = TestRegistration.objects.filter(
        test_date=test_date
    ).select_related("user", "test", "test_date").order_by("user__username")

    # Get all user IDs to fetch their past registrations
    user_ids = [reg.user_id for reg in registrations]
    
    # Fetch all past registrations for all users in a single query to avoid N+1
    past_registrations_qs = TestRegistration.objects.filter(
        user_id__in=user_ids,
        test__course=course,
        test_date__scheduled_at__lt=test_date.scheduled_at,
    ).select_related("test", "test_date", "result").order_by("user_id", "test_date__scheduled_at")
    
    # Group past registrations by user_id
    past_registrations_by_user = {}
    for past_reg in past_registrations_qs:
        if past_reg.user_id not in past_registrations_by_user:
            past_registrations_by_user[past_reg.user_id] = []
        past_registrations_by_user[past_reg.user_id].append(past_reg)

    # Create CSV response
    response = HttpResponse(content_type="text/csv")
    filename = f"test_date_{test_date.scheduled_at.strftime('%Y%m%d_%H%M')}_registrations.csv"
    response["Content-Disposition"] = f'attachment; filename="{filename}"'

    writer = csv.writer(response)
    
    # Write header
    writer.writerow([
        "User ID",
        "Username",
        "Email",
        "First Name",
        "Last Name",
        "Test Date",
        "Test Number",
        "Test Title",
        "History (JSON)",
    ])

    # Write data rows
    for reg in registrations:
        user = reg.user
        
        # Get user's test history from prefetched data
        past_registrations = past_registrations_by_user.get(user.id, [])
        
        history = []
        for past_reg in past_registrations:
            history_entry = {
                "date": past_reg.test_date.scheduled_at.isoformat(),
                "test_number": past_reg.test.running_number,
                "test_title": past_reg.test.title,
            }
            if hasattr(past_reg, "result"):
                history_entry["attended"] = past_reg.result.attended
                history_entry["passed"] = past_reg.result.passed
                history_entry["score_percentage"] = past_reg.result.percentage
            history.append(history_entry)
        
        history_json = json.dumps(history)
        
        writer.writerow([
            user.id,
            user.username,
            user.email,
            user.first_name,
            user.last_name,
            test_date.scheduled_at.strftime("%Y-%m-%d %H:%M"),
            reg.test.running_number,
            reg.test.title,
            history_json,
        ])

    return response


@login_required
@with_course_context(require_instructor=True)
def participant_overview(
    request, slug, ctx = None
):
    """
    Instructor overview of all participants.

    Shows a table with comprehensive participant data including:
    - Unit and test completion with percentages
    - Failed tests count
    - Earliest course run enrolled
    - Pace level
    - Next unit and test
    - Overall status (green/yellow/red)

    Supports CSV export via ?format=csv query parameter.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    calc = ProgressCalculator(course)
    participants = calc.get_instructor_overview()

    # Handle CSV export
    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        filename = f"{course.slug}_participant_overview.csv"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'

        writer = csv.writer(response)
        writer.writerow([
            "Name",
            "Username",
            "Email",
            "Pace",
            "Earliest Course Run",
            "Units Completed",
            "Units Due",
            "Units %",
            "Tests Completed",
            "Tests Due",
            "Tests %",
            "Tests Failed",
            "Next Unit",
            "Next Test",
            "Overdue Units",
            "Overdue Tests",
            "Status",
        ])

        for p in participants:
            writer.writerow([
                p.display_name,
                p.username,
                p.email,
                p.pace,
                p.earliest_course_run or "",
                p.units_completed,
                p.units_due,
                f"{p.units_percentage}%",
                p.tests_completed,
                p.tests_due,
                f"{p.tests_percentage}%",
                p.tests_failed,
                f"Unit {p.next_unit_number}" if p.next_unit_number else "",
                f"Test {p.next_test_number}" if p.next_test_number else "",
                p.overdue_units,
                p.overdue_tests,
                p.status.label,
            ])

        return response

    # Get summary stats for the header
    total = len(participants)
    green_count = sum(1 for p in participants if p.status.name == "GREEN")
    yellow_count = sum(1 for p in participants if p.status.name == "YELLOW")
    red_count = sum(1 for p in participants if p.status.name == "RED")

    return render(
        request,
        "courses/participant_overview.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "participant_overview",
            "participants": participants,
            "stats": {
                "total": total,
                "green": green_count,
                "yellow": yellow_count,
                "red": red_count,
            },
        },
    )


@login_required
@with_course_context()
def course_run_overview(
    request, slug, course_run_id, ctx = None
):
    """
    Instructor overview of participants enrolled in a specific course run.

    Shows a table with the same per-participant data as the course-wide
    overview, but scoped to only those users enrolled in this run.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    calc = ProgressCalculator(course)
    participants = calc.get_run_participant_overview(course_run)

    # Handle CSV export
    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        filename = f"{course_run.title}_participant_overview.csv"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'

        writer = csv.writer(response)
        writer.writerow([
            "Name",
            "Username",
            "Email",
            "Pace",
            "Units Completed",
            "Units Due",
            "Units %",
            "Tests Completed",
            "Tests Due",
            "Tests %",
            "Tests Failed",
            "Next Unit",
            "Next Test",
            "Overdue Units",
            "Overdue Tests",
            "Status",
        ])

        for p in participants:
            writer.writerow([
                p.display_name,
                p.username,
                p.email,
                p.pace,
                p.units_completed,
                p.units_due,
                f"{p.units_percentage}%",
                p.tests_completed,
                p.tests_due,
                f"{p.tests_percentage}%",
                p.tests_failed,
                f"Unit {p.next_unit_number}" if p.next_unit_number else "",
                f"Test {p.next_test_number}" if p.next_test_number else "",
                p.overdue_units,
                p.overdue_tests,
                p.status.label,
            ])

        return response

    # Get summary stats for the header
    total = len(participants)
    green_count = sum(1 for p in participants if p.status.name == "GREEN")
    yellow_count = sum(1 for p in participants if p.status.name == "YELLOW")
    red_count = sum(1 for p in participants if p.status.name == "RED")

    return render(
        request,
        "courses/course_run_overview.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": f"courserun_{course_run_id}_overview",
            "current_course_run_id": course_run.id,
            "course_run": course_run,
            "participants": participants,
            "stats": {
                "total": total,
                "green": green_count,
                "yellow": yellow_count,
                "red": red_count,
            },
        },
    )


@login_required
@with_course_context()
def course_run_enrollments(
    request, slug, course_run_id, ctx = None
):
    """
    Manage enrollments for a specific course run.

    Shows participants enrolled in this run (non-staff), allows enrolling new ones
    from the course and removing or moving existing ones.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    # Get participants enrolled in this run (exclude staff)
    enrolled_enrollments = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .exclude(user__is_staff=True)
        .order_by("user__username")
    )

    # Get course participants NOT enrolled in this run (for the enroll select, exclude staff)
    all_course_participant_ids = set(
        CourseUser.objects.filter(course=course, is_participant=True).exclude(user__is_staff=True).values_list("user_id", flat=True)
    )
    enrolled_user_ids = set(
        CourseRunEnrollment.objects.filter(course_run=course_run).values_list("user_id", flat=True)
    )
    available_users = (
        CourseUser.objects
        .filter(course=course, is_participant=True, user_id__in=all_course_participant_ids - enrolled_user_ids)
        .select_related("user")
        .order_by("user__username")
    )

    # Get all course runs (for move target options)
    all_runs = list(CourseRun.objects.filter(course=course).order_by("start_date"))

    # Build per-enrollment data: run counts and moveable target runs
    enrolled_user_ids_list = [e.user_id for e in enrolled_enrollments]
    user_all_run_ids = {}
    user_run_counts = {}
    enrollment_move_options = {enrollment.id: [] for enrollment in enrolled_enrollments}

    if enrolled_user_ids_list:
        all_enr = CourseRunEnrollment.objects.filter(
            course_run__course=course, user_id__in=enrolled_user_ids_list
        ).values_list("user_id", "course_run_id")
        for uid, rid in all_enr:
            if uid not in user_all_run_ids:
                user_all_run_ids[uid] = set()
            user_all_run_ids[uid].add(rid)

    for uid, run_ids in user_all_run_ids.items():
        user_run_counts[uid] = len(run_ids)

    for enrollment in enrolled_enrollments:
        uid = enrollment.user_id
        current_run_ids = user_all_run_ids.get(uid, set())
        target_runs = [r for r in all_runs if r.id not in current_run_ids]
        enrollment_move_options[enrollment.id] = target_runs

    return render(
        request,
        "courses/course_run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": f"courserun_{course_run_id}_enrollments",
            "current_course_run_id": course_run.id,
            "course_run": course_run,
            "enrolled_enrollments": enrolled_enrollments,
            "available_users": available_users,
            "user_run_counts": user_run_counts,
            "enrollment_move_options": enrollment_move_options,
        },
    )


@login_required
@with_course_context()
def enroll_participant_in_run(
    request, slug, course_run_id, ctx = None
):
    """
    Enroll a participant who is not yet in this run.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method != "POST":
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)
    course_user_id = request.POST.get("course_user_id")

    if not course_user_id:
        messages.error(request, "No participant selected.")
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    course_user = get_object_or_404(CourseUser, id=course_user_id, course=course, is_participant=True)

    # Check if already enrolled in this run
    existing = CourseRunEnrollment.objects.filter(
        user=course_user.user, course_run=course_run
    ).exists()

    if existing:
        messages.info(request, f"{course_user.user.username} is already enrolled in {course_run.title}.")
    else:
        # Check what runs they're already in for sequence ordering
        current_max_sequence = (
            CourseRunEnrollment.objects.filter(user=course_user.user)
            .aggregate(max_seq=Max("sequence"))
        )
        next_sequence = (current_max_sequence["max_seq"] or 0) + 1

        CourseRunEnrollment.objects.create(
            user=course_user.user,
            course_run=course_run,
            sequence=next_sequence,
        )
        messages.success(request, f"Enrolled {course_user.user.username} in {course_run.title}.")

    return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)


@login_required
@with_course_context()
def remove_participant_from_run(
    request, slug, course_run_id, enrollment_id, ctx = None
):
    """
    Remove a participant from this specific run.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method != "POST":
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    enrollment = get_object_or_404(
        CourseRunEnrollment,
        id=enrollment_id,
        course_run_id=course_run_id,
        course_run__course=course,
    )

    run_title = enrollment.course_run.title
    username = enrollment.user.username
    enrollment.delete()
    messages.success(request, f"Removed {username} from {run_title}.")

    return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)


@login_required
@with_course_context()
def move_participant_to_run(
    request, slug, course_run_id, enrollment_id, ctx = None
):
    """
    Move a participant from one run to another.
    Test results are preserved because they are linked to registrations,
    not to the enrollment itself.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method != "POST":
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    enrollment = get_object_or_404(
        CourseRunEnrollment,
        id=enrollment_id,
        course_run_id=course_run_id,
        course_run__course=course,
    )

    target_run_id = request.POST.get("target_run_id")
    if not target_run_id:
        messages.error(request, "No target run selected.")
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    target_run = get_object_or_404(CourseRun, id=target_run_id, course=course)

    # Should not happen given the UI filters, but safety check
    if target_run.id == enrollment.course_run.id:
        messages.info(request, f"Participant is already enrolled in this run.")
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    username = enrollment.user.username
    source_title = enrollment.course_run.title

    # Delete the source enrollment (test results are NOT deleted - they're on registrations)
    enrollment.delete()

    # Create enrollment in target run
    current_max_sequence = (
        CourseRunEnrollment.objects.filter(user=enrollment.user)
        .aggregate(max_seq=Max("sequence"))
    )
    next_sequence = (current_max_sequence["max_seq"] or 0) + 1

    CourseRunEnrollment.objects.create(
        user=enrollment.user,
        course_run=target_run,
        sequence=next_sequence,
    )

    messages.success(request, f"Moved {username} to {target_run.title}.")

    return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)


class WeekScheduleCell:
    """A cell in the schedule grid showing what's due for a pace/run combination."""

    def __init__(self, units, tests):
        self.units = units
        self.tests = tests


class WeekRow:
    """A row in the schedule grid representing one calendar week."""

    def __init__(self, week_number, sunday_date, is_excluded, cells):
        self.week_number = week_number
        self.sunday_date = sunday_date
        self.is_excluded = is_excluded
        # Cells keyed by column name (e.g., "normal_1", "sprint", "marathon_2")
        self.cells = cells


def _build_schedule_grid(
    course, course_run
):
    """
    Build a grid showing what's due each week for each pace/run combination.

    The grid shows:
    - Rows: Calendar weeks of the specified course run
    - Columns: Different pace/run combinations
    - Cells: Units and tests due that week for that pace/run

    The schedule is calculated assuming all course runs have the same structure
    (same number of weeks, same excluded weeks) as the specified course run.

    Args:

    Returns:
        Tuple of (list of WeekRow objects, list of column headers)
    """
    template_run = course_run

    # Get units and tests
    units = list(Unit.objects.filter(course=course).order_by("running_number"))
    tests = list(Test.objects.filter(course=course).order_by("running_number"))

    weeks_per_run = template_run.weeks
    excluded_weeks_set = set(template_run.excluded_weeks or [])

    # Build list of non-excluded calendar weeks (1-indexed)
    non_excluded_weeks = [w for w in range(1, weeks_per_run + 1) if w not in excluded_weeks_set]
    actual_weeks_per_run = len(non_excluded_weeks)

    # Calculate Sunday of first week
    start_date = template_run.start_date
    days_until_sunday = (6 - start_date.weekday()) % 7
    first_sunday = start_date + timedelta(days=days_until_sunday)

    # Define pace configurations: (col_key, num_runs_for_pace, run_offset)
    pace_configs = [
        ("sprint", "sprint", 0),
        ("normal_1", "normal", 0),
        ("normal_2", "normal", 1),
        ("marathon_1", "marathon", 0),
        ("marathon_2", "marathon", 1),
        ("marathon_3", "marathon", 2),
    ]

    # Build week rows
    weeks = []
    for week_num in range(1, weeks_per_run + 1):
        sunday_date = first_sunday + timedelta(days=(week_num - 1) * 7)
        is_excluded = week_num in excluded_weeks_set

        cells = {}
        for col_key, pace_name, run_offset in pace_configs:
            cells[col_key] = WeekScheduleCell(units=[], tests=[])

        weeks.append(
            WeekRow(
                week_number=week_num,
                sunday_date=sunday_date,
                is_excluded=is_excluded,
                cells=cells,
            )
        )

    # Calculate for each pace/run combination
    for col_key, pace_name, run_offset in pace_configs:
        num_course_runs = course.get_course_runs_for_pace(pace_name)
        total_actual_weeks = actual_weeks_per_run * num_course_runs

        if total_actual_weeks == 0:
            continue

        # Build mapping: logical_week (1-indexed) -> (run_index, calendar_week)
        # This represents all weeks across all runs for this pace
        week_mapping = []
        for run_idx in range(num_course_runs):
            for calendar_week in non_excluded_weeks:
                week_mapping.append((run_idx, calendar_week))

        # Distribute units across logical weeks
        # Marathon uses ceiling (more time per unit), others use floor
        # Also build a mapping of unit_id -> (run_idx, calendar_week) for test placement
        unit_week_mapping = {}
        total_units = len(units)
        if total_units > 0:
            for i, unit in enumerate(units):
                weeks_per_unit = total_actual_weeks / total_units
                if pace_name == "marathon":
                    # Marathon: use ceiling, unit 1 due week 2, unit 2 due week 3, etc.
                    logical_week = min(math.ceil((i + 1) * weeks_per_unit), total_actual_weeks)
                else:
                    # Sprint/Normal: use floor
                    logical_week = min(math.floor(i * weeks_per_unit) + 1, total_actual_weeks)
                logical_week_idx = logical_week - 1  # Convert to 0-indexed

                if logical_week_idx < len(week_mapping):
                    run_idx, calendar_week = week_mapping[logical_week_idx]
                    unit_week_mapping[unit.id] = (run_idx, calendar_week)

                    # Only show in grid if it's in the specified run
                    if run_idx == run_offset:
                        for row in weeks:
                            if row.week_number == calendar_week:
                                row.cells[col_key].units.append(unit)
                                break

        # Place tests in the same week as their after_unit
        # Tests are due when the required unit content has been covered
        for test in tests:
            after_unit_id = test.after_unit_id
            if after_unit_id in unit_week_mapping:
                run_idx, calendar_week = unit_week_mapping[after_unit_id]

                if run_idx == run_offset:
                    for row in weeks:
                        if row.week_number == calendar_week:
                            row.cells[col_key].tests.append(test)
                            break

    columns = ["Sprint", "Normal 1", "Normal 2", "Marathon 1", "Marathon 2", "Marathon 3"]
    return weeks, columns


@login_required
@with_course_context(require_instructor=True)
def course_run_schedule(
    request,
    slug,
    course_run_id,
    ctx = None,
):
    """
    Display a schedule overview showing what's due each week for each pace level.

    Shows a grid with:
    - Rows: weeks (including excluded weeks marked)
    - Columns: Normal Run 1, Normal Run 2, Sprint, Marathon Run 1/2/3
    - Cells: units and tests due that week
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)
    weeks, columns = _build_schedule_grid(course, course_run)

    return render(
        request,
        "courses/course_run_schedule.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "current_course_run_id": course_run.id,
            "weeks": weeks,
            "columns": columns,
            "course_run": course_run,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def record_test_results(
    request,
    slug,
    test_date_id,
    ctx = None,
):
    """
    Record or edit test results for all registrations on a test date.
    
    Also allows adding walk-in participants and changing registration tests.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run__course=course
    )

    registrations = (
        TestRegistration.objects.filter(test_date=test_date)
        .select_related("user", "test", "result")
        .order_by("user__last_name", "user__first_name", "user__username")
    )

    if request.method == "POST":
        has_error = False
        for reg in registrations:
            prefix = f"reg_{reg.id}"
            attended = request.POST.get(f"{prefix}_attended") == "on"
            percentage_str = request.POST.get(f"{prefix}_percentage", "").strip()
            passed_str = request.POST.get(f"{prefix}_passed", "")
            notes = request.POST.get(f"{prefix}_notes", "").strip()

            percentage_val = None
            if percentage_str:
                try:
                    percentage_val = float(percentage_str)
                except ValueError:
                    has_error = True
                    messages.error(
                        request,
                        f"Invalid score for {reg.user.get_full_name() or reg.user.username}: must be a number."
                    )
                    continue
                if percentage_val < 0 or percentage_val > 100:
                    has_error = True
                    messages.error(
                        request,
                        f"Score for {reg.user.get_full_name() or reg.user.username} is outside valid range (0-100). Entry not saved."
                    )
                    continue

            passed = None
            if passed_str == "true":
                passed = True
            elif passed_str == "false":
                passed = False
            
            # Check if there's actual user data to save for this registration.
            # For checkbox: checked=True, unchecked=False (always submitted with a value)
            # For percentage: only non-empty submissions have values  
            # For passed: only explicit "true"/"false" submissions
            # For notes: any text including empty string is meaningful

            # Build defaults dict - only include fields that need updating
            update_fields = {
                "attended": attended,
                "recorded_by": request.user,
            }
            
            if percentage_val is not None:
                update_fields["percentage"] = percentage_val
            
            if passed_str in ("true", "false"):
                # Only set passed explicitly submitted; leave existing value otherwise  
                update_fields["passed"] = passed
            
            # Always include notes (even empty string clears it)
            update_fields["notes"] = notes

            # Check if there's meaningful data to save
            has_result = hasattr(reg, "result") and reg.result is not None
            existing_attended = reg.result.attended if has_result else False
            existing_percentage = reg.result.percentage if has_result else None  
            existing_passed = reg.result.passed if has_result else None
            existing_notes = reg.result.notes if has_result else ""

            has_data = (
                not has_result or  # No existing result - need to create one
                attended != existing_attended or
                (percentage_val is not None and percentage_val != existing_percentage) or
                (passed_str in ("true", "false") and passed != existing_passed) or
                notes != existing_notes
            )
            
            if has_data:
                TestResult.objects.update_or_create(
                    test_registration=reg,
                    defaults=update_fields,
                )

        if not has_error:
            messages.success(request, "Test results saved successfully.")
            return redirect(
                "courses:record_test_results",
                slug=slug,
                test_date_id=test_date_id,
            )

    # Re-fetch registrations in case we need to re-render after an error
    registrations = (
        TestRegistration.objects.filter(test_date=test_date)
        .select_related("user", "test", "result")
        .order_by("user__last_name", "user__first_name", "user__username")
    )

    # Get all tests of the course for change-test dropdown
    course_tests = list(Test.objects.filter(course=course).order_by("running_number"))

    # Calculate next-not-yet-passed test for each registered participant (for change-test default)
    next_test_map = {}
    for reg in registrations:
        next_test_map[reg.user_id] = _get_next_not_yet_passed_test(reg.user, course)

    # Get all existing registrations on this date to track duplicates
    registered_combinations = set()
    for reg in registrations:
        # Track (user_id, test_id) combinations already registered on this date
        registered_combinations.add((reg.user_id, reg.test_id))

    # Get ALL course participants for the walk-in dropdown
    # The duplicate check happens at submit time per Requirement 9
    all_participants_qs = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .select_related("user")
        .order_by("user__username")
    )

    # Build available participants data with their next-not-yet-passed test
    available_participants = []
    for cp in all_participants_qs:
        next_test = _get_next_not_yet_passed_test(cp.user, course)
        available_participants.append({
            "user_id": cp.user_id,
            "user": cp.user,
            "course_user": cp,
            "next_test": next_test,
        })

    return render(
        request,
        "courses/instructor/record_test_results.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "test_date": test_date,
            "registrations": registrations,
            "available_participants": available_participants,
            "course_tests": course_tests,
            "next_test_map": next_test_map,
        },
    )


def _get_next_not_yet_passed_test(user, course):
    """
    Get the next not-yet-passed test for a user in a course.
    
    A passing result is one where the participant attended and was graded as having passed.
    Returns None if all tests have been passed.
    """
    from courses.models import TestRegistration
    
    # Get all tests in order
    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    
    for test in tests:
        # Check if user has ANY passing result for this test
        # A test is considered "passed" if any registration shows attended+passed=True
        registrations = TestRegistration.objects.filter(
            user=user, test=test
        ).select_related("result")
        
        is_passed = any(
            hasattr(reg, "result") and 
            reg.result is not None and
            getattr(reg.result, "attended", False) and 
            getattr(reg.result, "passed", None) == True
            for reg in registrations
        )
        
        if not is_passed:
            return test
    
    return None


@login_required
@with_course_context(require_instructor=True)
def add_walk_in_registration(
    request,
    slug,
    test_date_id,
    ctx = None,
):
    """
    Add a walk-in participant registration for a test date.
    
    Creates a new TestRegistration for a participant who showed up but wasn't registered.
    Does not affect any existing grades or results.
    No deadline restrictions apply - works on past dates too.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method != "POST":
        messages.error(request, "Invalid request method.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run__course=course
    )

    user_id = request.POST.get("participant_id")
    test_id = request.POST.get("test_id")

    if not user_id:
        messages.error(request, "No participant selected.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    # If no specific test chosen, use next not-yet-passed test as default
    User = get_user_model()
    user = get_object_or_404(User, id=user_id)
    
    # Get course participants - ensure this user is a participant of the course
    course_participant = CourseUser.objects.filter(
        user_id=user_id, course=course, is_participant=True
    ).first()
    
    if not course_participant:
        messages.error(request, f"{user.username} is not a participant of this course.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    # If no test selected, use next not-yet-passed test
    if not test_id:
        default_test = _get_next_not_yet_passed_test(user, course)
        if default_test is None:
            messages.error(
                request, 
                f"{user.username} has passed all tests. Please select a specific test."
            )
            return redirect(
                "courses:record_test_results",
                slug=slug,
                test_date_id=test_date_id,
            )
        test_id = default_test.id

    test = get_object_or_404(Test, id=test_id, course=course)

    # Check for duplicate registration (Requirement 9)
    existing = TestRegistration.objects.filter(
        user=user, test=test, test_date=test_date
    ).exists()

    if existing:
        messages.error(
            request,
            f"{user.username} is already registered for {test.title} on this date."
        )
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    # Create the registration - no result/TestResult created
    try:
        TestRegistration.objects.create(
            user=user, test=test, test_date=test_date
        )
    except IntegrityError:
        messages.error(
            request,
            f"{user.username} is already registered for {test.title} on this date."
        )
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    messages.success(
        request,
        f"Registered {user.username} for {test.title} on this date."
    )

    return redirect(
        "courses:record_test_results",
        slug=slug,
        test_date_id=test_date_id,
    )


@login_required
@with_course_context(require_instructor=True)
def change_registration_test(
    request,
    slug,
    registration_id,
    ctx = None,
):
    """
    Change a registration's test while keeping it on the same date.
    
    Only changes which test the registration is for; attendance, score, pass/fail, and notes are preserved.
    No deadline restrictions apply - works on past dates too.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method != "POST":
        messages.error(request, "Invalid request method.")
        return redirect("courses:manage_course_runs", slug=slug)

    registration = get_object_or_404(
        TestRegistration, id=registration_id, test__course=course
    )

    new_test_id = request.POST.get("test_id")
    
    if not new_test_id:
        messages.error(request, "No test selected.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=registration.test_date_id,
        )

    new_test = get_object_or_404(Test, id=new_test_id, course=course)
    
    # If this is the same test, nothing to change
    if registration.test_id == new_test.id:
        messages.info(
            request,
            f"Registration is already for {registration.test.title}."
        )
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=registration.test_date_id,
        )

    # Check for duplicate (Requirement 9) - would this create a second registration 
    # for the same user/test/date combination?
    existing = TestRegistration.objects.filter(
        user=registration.user, test=new_test, test_date=registration.test_date
    ).exclude(id=registration.id).exists()

    if existing:
        messages.error(
            request,
            f"{registration.user.username} is already registered for {new_test.title} on this date."
        )
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=registration.test_date_id,
        )

    # Change the test - preserves all result data (attended, score, pass/fail, notes)
    old_test_title = registration.test.title
    try:
        registration.test = new_test
        registration.save(update_fields=["test"])
    except IntegrityError:
        messages.error(
            request,
            f"{registration.user.username} is already registered for {new_test.title} on this date."
        )
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=registration.test_date_id,
        )

    messages.success(
        request,
        f"Moved {registration.user.username}'s registration from {old_test_title} to {new_test.title}."
    )

    return redirect(
        "courses:record_test_results",
        slug=slug,
        test_date_id=registration.test_date_id,
    )
