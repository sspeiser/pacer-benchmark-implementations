"""
Instructor-specific views for course management.

All views in this file require instructor role, enforced by
@with_course_context(require_instructor=True).

The ctx object provides:
- ctx.course: The course being managed
- ctx.is_instructor: Always True in this file
- ctx.is_staff, ctx.is_superuser: Global permissions
"""

from __future__ import annotations

import csv
import json
import math
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render

from .decorators import with_course_context
from .forms import CourseRunForm, CreateTestDatesForm
from .models import (
    Course,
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
from .services import ProgressCalculator, get_next_not_yet_passed_tests

if TYPE_CHECKING:
    from .context import CourseContext


@login_required
@with_course_context(require_instructor=True)
def instructor_dashboard(
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse:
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

    pace_breakdown: dict[str, int] = {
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
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse:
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
    request: HttpRequest, slug: str, request_id: int, ctx: CourseContext | None = None
) -> HttpResponseRedirect:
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
    request: HttpRequest, slug: str, request_id: int, ctx: CourseContext | None = None
) -> HttpResponseRedirect:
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
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse:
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
    request: HttpRequest, slug: str, course_user_id: int, ctx: CourseContext | None = None
) -> HttpResponseRedirect:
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
    request: HttpRequest, slug: str, course_user_id: int, ctx: CourseContext | None = None
) -> HttpResponseRedirect:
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
@with_course_context(require_instructor=True)
def manage_course_runs(
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    View and manage course runs.

    Lists every course run of the course by default. A status filter and a
    scope (all runs / my runs) narrow the table. Sorted by semester
    descending, then study program ascending, then course level ascending;
    runs with an unset semester sort last.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    status_filter = request.GET.get("status", "all")
    scope = request.GET.get("scope", "all")

    course_runs_qs = (
        CourseRun.objects.filter(course=course)
        .select_related("instructor")
        .annotate(
            num_test_dates=Count("test_dates", distinct=True),
            num_enrolled=Count(
                "enrollments",
                distinct=True,
                filter=Q(enrollments__user__is_staff=False),
            ),
        )
    )

    if status_filter in CourseRun.Status.values:
        course_runs_qs = course_runs_qs.filter(status=status_filter)

    if scope == "mine":
        course_runs_qs = course_runs_qs.filter(instructor=request.user)

    course_runs = list(course_runs_qs)
    course_runs.sort(key=lambda run: (run.study_program, run.course_level))
    course_runs.sort(key=lambda run: run.semester, reverse=True)

    return render(
        request,
        "courses/manage_course_runs.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_runs": course_runs,
            "status_filter": status_filter,
            "scope": scope,
            "status_choices": CourseRun.Status.choices,
        },
    )


@login_required
@with_course_context()
def create_course_run(
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse | HttpResponseRedirect:
    """Create a new course run for this course."""
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can create or edit course runs.")
        if request.method == "POST":
            return redirect("courses:manage_course_runs", slug=slug)
        return render(
            request,
            "courses/course_run_form.html",
            {
                "form": None,
                "course": course,
                "ctx": ctx,
                "active_tab": "manage_course_runs",
                "heading": "Create course run",
            },
        )

    if request.method == "POST":
        form = CourseRunForm(request.POST, course=course)
        if form.is_valid():
            course_run = form.save(commit=False)
            course_run.course = course
            course_run.save()
            messages.success(request, "Course run created.")
            return redirect("courses:manage_course_runs", slug=slug)
    else:
        form = CourseRunForm(course=course)

    return render(
        request,
        "courses/course_run_form.html",
        {
            "form": form,
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "heading": "Create course run",
        },
    )


@login_required
@with_course_context()
def edit_course_run(
    request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None
) -> HttpResponse | HttpResponseRedirect:
    """Edit an existing course run of this course."""
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can create or edit course runs.")
        if request.method == "POST":
            return redirect("courses:manage_course_runs", slug=slug)
        return render(
            request,
            "courses/course_run_form.html",
            {
                "form": None,
                "course": course,
                "ctx": ctx,
                "active_tab": "manage_course_runs",
                "heading": "Edit course run",
                "course_run": course_run,
            },
        )

    if request.method == "POST":
        form = CourseRunForm(request.POST, instance=course_run, course=course)
        if form.is_valid():
            form.save()
            messages.success(request, "Course run updated.")
            return redirect("courses:manage_course_runs", slug=slug)
    else:
        form = CourseRunForm(instance=course_run, course=course)

    return render(
        request,
        "courses/course_run_form.html",
        {
            "form": form,
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "heading": "Edit course run",
            "course_run": course_run,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def course_run_test_dates(
    request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None
) -> HttpResponse | HttpResponseRedirect:
    """
    A course run's own test-dates page.

    Lists the run's test dates (with links to record results and export
    registrations) and offers a form to generate new test dates.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if request.method == "POST":
        form = CreateTestDatesForm(request.POST)
        if form.is_valid():
            course_run.generate_test_dates(
                first_date=form.cleaned_data["first_date"],
                first_time=form.cleaned_data["first_time"],
                interval_weeks=form.cleaned_data["interval"],
                number_of_tests=form.cleaned_data["number_of_tests"],
                skip_dates=form.get_skip_dates(),
                remove_existing=form.cleaned_data["remove_existing_test_dates"],
            )
            return redirect("courses:course_run_test_dates", slug=slug, course_run_id=course_run_id)
    else:
        form = CreateTestDatesForm()

    test_dates = course_run.test_dates.prefetch_related("registrations").order_by("scheduled_at")

    return render(
        request,
        "courses/course_run_test_dates.html",
        {
            "form": form,
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_run": course_run,
            "test_dates": test_dates,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def export_test_date_registrations(
    request: HttpRequest, slug: str, test_date_id: int, ctx: CourseContext | None = None
) -> HttpResponse:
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
    past_registrations_by_user: dict[int, list[TestRegistration]] = {}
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
                history_entry["score"] = past_reg.result.score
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
def course_run_overview(
    request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    Instructor overview of the participants enrolled in a single course run.

    Shows a table with comprehensive participant data including:
    - Unit and test completion with percentages
    - Total and open (current-test) failure counts
    - Days since last attended test, and whether a future test is registered
    - Overall status (green/yellow/red)
    Plus a run-wide summary of which test each participant has up next.

    Supports CSV export via ?format=csv query parameter.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    calc = ProgressCalculator(course)
    participants = calc.get_instructor_overview(course_run=course_run)
    next_test_summary = calc.get_next_test_summary(participants)

    # Handle CSV export
    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        filename = f"{course.slug}_{course_run.id}_overview.csv"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'

        writer = csv.writer(response)
        writer.writerow([
            "Name",
            "Course Runs",
            "Username",
            "Email",
            "Pace",
            "Units Completed",
            "Units Due",
            "Units %",
            "Tests Completed",
            "Tests Due",
            "Tests %",
            "Test Failures",
            "Open Failures",
            "Days Since Last Attended",
            "Registered Ahead",
            "Overdue Units",
            "Overdue Tests",
            "Status",
        ])

        for p in participants:
            writer.writerow([
                p.display_name,
                p.course_runs_count,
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
                p.open_failures if p.open_failures is not None else "",
                p.days_since_last_attended
                if p.days_since_last_attended is not None
                else "",
                "Yes" if p.has_upcoming_registration else "",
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
            "active_tab": "course_run_overview",
            "course_run": course_run,
            "participants": participants,
            "next_test_summary": next_test_summary,
            "stats": {
                "total": total,
                "green": green_count,
                "yellow": yellow_count,
                "red": red_count,
            },
        },
    )


@login_required
@with_course_context(require_instructor=True)
def student_detail(
    request: HttpRequest, slug: str, user_id: int, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    Read-only detail page for a single student's whole history in the course.

    Gathers the headline statistics the run overview shows for this student,
    the course runs they are enrolled in, their finished/in-progress units,
    and their complete test history.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_user = get_object_or_404(
        CourseUser, user_id=user_id, course=course, is_participant=True
    )
    student = course_user.user

    calc = ProgressCalculator(course)
    overview = calc.get_instructor_overview()
    stats_row = next((p for p in overview if p.user_id == user_id), None)

    next_test: Test | None = None
    if stats_row is not None and stats_row.next_test_id is not None:
        next_test = Test.objects.filter(id=stats_row.next_test_id).first()

    enrollments = (
        CourseRunEnrollment.objects.filter(user_id=user_id, course_run__course=course)
        .exclude(course_run__status=CourseRun.Status.DEMO)
        .select_related("course_run")
        .order_by("sequence")
    )

    unit_statuses = calc.get_statuses_for_user(student, pace=course_user.pace)
    finished_units = [u for u in unit_statuses if u.finished_at is not None]
    in_progress_units = [
        u for u in unit_statuses if u.started_at is not None and u.finished_at is None
    ]

    registrations = (
        TestRegistration.objects.filter(user_id=user_id, test__course=course)
        .select_related("test", "test_date", "result")
        .order_by("test_date__scheduled_at")
    )

    return render(
        request,
        "courses/instructor/student_detail.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "course_run_overview",
            "student": student,
            "course_user": course_user,
            "stats_row": stats_row,
            "next_test": next_test,
            "enrollments": enrollments,
            "finished_units": finished_units,
            "in_progress_units": in_progress_units,
            "registrations": registrations,
        },
    )


@login_required
@with_course_context()
def course_run_enrollments(
    request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None
) -> HttpResponse | HttpResponseRedirect:
    """
    A course run's own enrollments page.

    Lists the participants enrolled in this run and offers a form to enroll
    a course participant who is not already enrolled in it.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        if request.method == "POST":
            return redirect(
                "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
            )

    if request.method == "POST" and ctx.is_instructor:
        course_user_id = request.POST.get("course_user_id")
        course_user = get_object_or_404(
            CourseUser, id=course_user_id, course=course, is_participant=True
        )

        already_enrolled = CourseRunEnrollment.objects.filter(
            user=course_user.user, course_run=course_run
        ).exists()

        if already_enrolled:
            messages.warning(
                request,
                f"{course_user.user.username} is already enrolled in {course_run.title}.",
            )
        else:
            CourseRunEnrollment.objects.create(
                user=course_user.user, course_run=course_run
            )
            messages.success(
                request,
                f"Enrolled {course_user.user.username} in {course_run.title}.",
            )

        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    enrollments = list(
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .order_by("user__username")
    )
    enrolled_user_ids = [e.user_id for e in enrollments]

    course_user_by_user_id = {
        cu.user_id: cu.id
        for cu in CourseUser.objects.filter(
            course=course, user_id__in=enrolled_user_ids
        )
    }
    for enrollment in enrollments:
        enrollment.course_user_id = course_user_by_user_id.get(enrollment.user_id)

    # Determine, for each enrolled participant, which of the course's other
    # runs they could be moved to (every run they're not already enrolled in).
    other_runs = list(CourseRun.objects.filter(course=course).exclude(id=course_run.id))
    user_run_ids: dict[int, set[int]] = {}
    for user_id, run_id in CourseRunEnrollment.objects.filter(
        user_id__in=enrolled_user_ids, course_run__course=course
    ).values_list("user_id", "course_run_id"):
        user_run_ids.setdefault(user_id, set()).add(run_id)

    for enrollment in enrollments:
        taken_run_ids = user_run_ids.get(enrollment.user_id, set())
        enrollment.candidate_runs = [
            run for run in other_runs if run.id not in taken_run_ids
        ]

    available_participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .exclude(user_id__in=enrolled_user_ids)
        .select_related("user")
        .order_by("user__username")
    )

    return render(
        request,
        "courses/course_run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "course_run_overview",
            "course_run": course_run,
            "enrollments": enrollments,
            "available_participants": available_participants,
        },
    )


@login_required
@with_course_context()
def remove_course_run_enrollment(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    course_user_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """Remove a participant's enrollment from this course run."""
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    if request.method != "POST":
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)
    course_user = get_object_or_404(CourseUser, id=course_user_id, course=course)
    enrollment = get_object_or_404(
        CourseRunEnrollment, user=course_user.user, course_run=course_run
    )

    username = course_user.user.username
    enrollment.delete()
    messages.success(request, f"Removed {username} from {course_run.title}.")

    return redirect(
        "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
    )


@login_required
@with_course_context()
def move_course_run_enrollment(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    course_user_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """Move a participant's enrollment from this course run to another run."""
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    if request.method != "POST":
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)
    course_user = get_object_or_404(CourseUser, id=course_user_id, course=course)
    enrollment = get_object_or_404(
        CourseRunEnrollment, user=course_user.user, course_run=course_run
    )

    target_run_id = request.POST.get("target_run_id")
    target_run = get_object_or_404(CourseRun, id=target_run_id, course=course)

    already_enrolled = (
        target_run.id == course_run.id
        or CourseRunEnrollment.objects.filter(
            user=course_user.user, course_run=target_run
        ).exists()
    )

    if already_enrolled:
        messages.warning(
            request,
            f"{course_user.user.username} is already enrolled in {target_run.title}.",
        )
    else:
        username = course_user.user.username
        enrollment.course_run = target_run
        enrollment.save()
        messages.success(request, f"Moved {username} to {target_run.title}.")

    return redirect(
        "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
    )


@dataclass
class WeekScheduleCell:
    """A cell in the schedule grid showing what's due for a pace/run combination."""

    units: list[Unit]
    tests: list[Test]


@dataclass
class WeekRow:
    """A row in the schedule grid representing one calendar week."""

    week_number: int  # 1-based week number within course run
    sunday_date: date
    is_excluded: bool
    # Cells keyed by column name (e.g., "normal_1", "sprint", "marathon_2")
    cells: dict[str, WeekScheduleCell]


def _build_schedule_grid(
    course: Course, course_run: CourseRun
) -> tuple[list[WeekRow], list[str]]:
    """
    Build a grid showing what's due each week for each pace/run combination.

    The grid shows:
    - Rows: Calendar weeks of the specified course run
    - Columns: Different pace/run combinations
    - Cells: Units and tests due that week for that pace/run

    The schedule is calculated assuming all course runs have the same structure
    (same number of weeks, same excluded weeks) as the specified course run.

    Args:
        course: The course
        course_run: The specific course run to build the schedule for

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
    weeks: list[WeekRow] = []
    for week_num in range(1, weeks_per_run + 1):
        sunday_date = first_sunday + timedelta(days=(week_num - 1) * 7)
        is_excluded = week_num in excluded_weeks_set

        cells: dict[str, WeekScheduleCell] = {}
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
        week_mapping: list[tuple[int, int]] = []
        for run_idx in range(num_course_runs):
            for calendar_week in non_excluded_weeks:
                week_mapping.append((run_idx, calendar_week))

        # Distribute units across logical weeks
        # Marathon uses ceiling (more time per unit), others use floor
        # Also build a mapping of unit_id -> (run_idx, calendar_week) for test placement
        unit_week_mapping: dict[int, tuple[int, int]] = {}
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
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponse:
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
            "weeks": weeks,
            "columns": columns,
            "course_run": course_run,
        },
    )


def _add_walkin_registration(
    request: HttpRequest, slug: str, course: Course, test_date: TestDate
) -> HttpResponseRedirect:
    """Register a participant who was not registered for a test on this date."""
    user_id = request.POST.get("participant_user_id")
    test_id = request.POST.get("test_id", "").strip()

    course_user = get_object_or_404(
        CourseUser, user_id=user_id, course=course, is_participant=True
    )
    user = course_user.user

    test: Test | None
    if test_id:
        test = get_object_or_404(Test, id=test_id, course=course)
    else:
        test = get_next_not_yet_passed_tests(course, [user])[user.id]
        if test is None:
            messages.error(
                request,
                f"{user.username} has no next not-yet-passed test. Choose a test explicitly.",
            )
            return redirect(
                "courses:record_test_results", slug=slug, test_date_id=test_date.id
            )

    if TestRegistration.objects.filter(
        user=user, test=test, test_date=test_date
    ).exists():
        messages.error(
            request,
            f"{user.username} is already registered for {test.title} on this date.",
        )
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date.id
        )

    TestRegistration.objects.create(user=user, test=test, test_date=test_date)
    messages.success(request, f"Registered {user.username} for {test.title}.")
    return redirect("courses:record_test_results", slug=slug, test_date_id=test_date.id)


def _change_registration_test(
    request: HttpRequest,
    slug: str,
    course: Course,
    test_date: TestDate,
    registration_id: str,
) -> HttpResponseRedirect:
    """Change which test an existing registration is for, on the same date."""
    test_id = request.POST.get(f"new_test_{registration_id}", "").strip()

    reg = get_object_or_404(
        TestRegistration, id=registration_id, test_date=test_date
    )

    test: Test | None
    if test_id:
        test = get_object_or_404(Test, id=test_id, course=course)
    else:
        test = get_next_not_yet_passed_tests(course, [reg.user])[reg.user_id]
        if test is None:
            messages.error(
                request,
                f"{reg.user.username} has no next not-yet-passed test. Choose a test explicitly.",
            )
            return redirect(
                "courses:record_test_results", slug=slug, test_date_id=test_date.id
            )

    if (
        TestRegistration.objects.filter(user=reg.user, test=test, test_date=test_date)
        .exclude(id=reg.id)
        .exists()
    ):
        messages.error(
            request,
            f"{reg.user.username} is already registered for {test.title} on this date.",
        )
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date.id
        )

    reg.test = test
    reg.save(update_fields=["test"])
    messages.success(
        request, f"Moved {reg.user.username}'s registration to {test.title}."
    )
    return redirect("courses:record_test_results", slug=slug, test_date_id=test_date.id)


@login_required
@with_course_context(require_instructor=True)
def record_test_results(
    request: HttpRequest,
    slug: str,
    test_date_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponse | HttpResponseRedirect:
    """
    Record or edit test results for all registrations on a test date.

    GET: Shows form pre-filled with existing results, plus controls to add a
    walk-in registration or change an existing registration's test.
    POST: Creates or updates TestResult for each registration, or handles an
    add-participant / change-test action.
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
        if request.POST.get("action") == "add_participant":
            return _add_walkin_registration(request, slug, course, test_date)

        do_action = request.POST.get("do_action", "save_results")
        if do_action.startswith("change_test_"):
            registration_id = do_action[len("change_test_") :]
            return _change_registration_test(
                request, slug, course, test_date, registration_id
            )

        errors: list[str] = []
        for reg in registrations:
            prefix = f"reg_{reg.id}"
            attended = request.POST.get(f"{prefix}_attended") == "on"
            score_str = request.POST.get(f"{prefix}_score", "").strip()
            passed_str = request.POST.get(f"{prefix}_passed", "")
            notes = request.POST.get(f"{prefix}_notes", "").strip()

            student_name = reg.user.get_full_name() or reg.user.username

            score: float | None = None
            if score_str:
                try:
                    score = float(score_str)
                except ValueError:
                    errors.append(
                        f"{student_name}: score must be a number. Not saved."
                    )
                    continue
                if not (0 <= score <= 100):
                    errors.append(
                        f"{student_name}: score must be between 0 and 100 "
                        f"(got {score_str}). Not saved."
                    )
                    continue

            passed: bool | None = None
            if passed_str == "true":
                passed = True
            elif passed_str == "false":
                passed = False

            TestResult.objects.update_or_create(
                test_registration=reg,
                defaults={
                    "attended": attended,
                    "score": score,
                    "passed": passed,
                    "notes": notes,
                    "recorded_by": request.user,
                },
            )

        for error in errors:
            messages.error(request, error)
        if not errors:
            messages.success(request, "Test results saved successfully.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    course_tests = list(Test.objects.filter(course=course).order_by("running_number"))
    participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .select_related("user")
        .order_by("user__username")
    )

    users_by_id = {cu.user_id: cu.user for cu in participants}
    users_by_id.update({reg.user_id: reg.user for reg in registrations})
    next_test_map = get_next_not_yet_passed_tests(course, list(users_by_id.values()))
    next_test_id_by_user = {
        user_id: (test.id if test else None) for user_id, test in next_test_map.items()
    }
    participant_next_test_json = {
        str(cu.user_id): next_test_id_by_user.get(cu.user_id) for cu in participants
    }

    return render(
        request,
        "courses/instructor/record_test_results.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "test_date": test_date,
            "registrations": registrations,
            "course_tests": course_tests,
            "participants": participants,
            "next_test_id_by_user": next_test_id_by_user,
            "participant_next_test_json": participant_next_test_json,
        },
    )
