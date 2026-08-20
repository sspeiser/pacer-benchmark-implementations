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
from django.db.models import Count, Q, QuerySet
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render

from accounts.models import User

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
from .services import ProgressCalculator

if TYPE_CHECKING:
    from .context import CourseContext

ENROLLMENT_CHANGE_MESSAGE = "Only instructors can change enrollments."


def _refuse_enrollment_change(request: HttpRequest) -> None:
    """Add the refusal message before redirecting away from a mutating action."""
    messages.error(request, ENROLLMENT_CHANGE_MESSAGE)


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
    Course-run list for the course.

    One sortable, filterable table with every run of the course by default
    (all statuses, all instructors). A status filter and a scope (My runs /
    All runs) narrow the table. Rows show the run's identity attributes,
    title, status badge, test date count and enrollment count.
    """
    assert ctx is not None

    course_runs = (
        CourseRun.objects.filter(course=ctx.course)
        .select_related("instructor")
        .annotate(
            num_test_dates=Count("test_dates__id", distinct=True),
            num_enrolled=Count(
                "enrollments__id",
                distinct=True,
                filter=~Q(enrollments__user__is_staff=True),
            ),
        )
        .order_by("-semester", "study_program", "course_level")
    )

    status = request.GET.get("status", "all")
    if status in CourseRun.Status.values:
        course_runs = course_runs.filter(status=status)
    scope = request.GET.get("scope", "all")
    if scope == "my_runs":
        course_runs = course_runs.filter(instructor=ctx.user_id)

    return render(
        request,
        "courses/manage_course_runs.html",
        {
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_runs": course_runs,
            "active_status": status if status in CourseRun.Status.values else "all",
            "active_scope": scope if scope == "my_runs" else "all",
        },
    )


@login_required
@with_course_context()
def course_run_create(
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse | HttpResponseRedirect:
    """Create a new course run for the course."""
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if not ctx.is_instructor:
        messages.error(request, ENROLLMENT_CHANGE_MESSAGE)
        form = None
    elif request.method == "POST":
        form = CourseRunForm(request.POST, course=course)
        if form.is_valid():
            run = form.save(commit=False)
            run.course = course
            run.save()
            form.save_m2m()
            messages.success(request, "Course run created.")
            return redirect("courses:manage_course_runs", slug=slug)
    elif request.method != "POST":
        form = CourseRunForm(course=course)

    return render(
        request,
        "courses/course_run_form.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "heading": "Create course run",
            "form": form,
            "course_run": None,
        },
    )


@login_required
@with_course_context()
def course_run_edit(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponse | HttpResponseRedirect:
    """Edit an existing course run of the course."""
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if not ctx.is_instructor:
        messages.error(request, ENROLLMENT_CHANGE_MESSAGE)
        form = None
    elif request.method == "POST":
        form = CourseRunForm(
            request.POST, course=course, instance=course_run
        )
        if form.is_valid():
            form.save()
            messages.success(request, "Course run updated.")
            return redirect("courses:manage_course_runs", slug=slug)
    else:
        form = CourseRunForm(course=course, instance=course_run)

    return render(
        request,
        "courses/course_run_form.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "heading": "Edit course run",
            "form": form,
            "course_run": course_run,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def course_run_test_dates(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponse | HttpResponseRedirect:
    """
    The run's own test dates page.

    Lists the run's test dates and offers recording results, exporting
    registrations and generating new test dates (first date and time,
    interval, count).
    """
    assert ctx is not None

    course_run = get_object_or_404(
        CourseRun, id=course_run_id, course=ctx.course
    )

    test_dates = (
        TestDate.objects.filter(course_run=course_run)
        .prefetch_related("registrations__user", "registrations__test")
        .order_by("scheduled_at")
    )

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
            messages.success(request, "Test dates created.")
            return redirect("courses:manage_course_runs", slug=slug)
    else:
        form = CreateTestDatesForm()

    return render(
        request,
        "courses/course_run_test_dates.html",
        {
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_run": course_run,
            "test_dates": test_dates,
            "test_dates_form": form,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def course_run_overview(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponse:
    """
    A run's own overview: the participants enrolled in this run, with the
    same per-participant figures as the course-wide overview, scoped to
    this run's roster. Supports CSV export via ?format=csv.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    calc = ProgressCalculator(course)
    participants = calc.get_run_overview(course_run)

    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        filename = f"{course.slug}_run_{course_run.id}_participants.csv"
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

    return render(
        request,
        "courses/course_run_overview.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "course_run_overview",
            "course_run": course_run,
            "participants": participants,
        },
    )


@login_required
@with_course_context()
def course_run_enrollments(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponse:
    """
    The run's own enrollments page.

    Lists the participants enrolled in this run and offers enrolling a
    course participant who is not already in this run, removing one, or
    moving one to another run the participant is not already enrolled in.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    enrollments = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .order_by("user__username")
    )

    all_runs = list(
        CourseRun.objects.filter(course=course).order_by("start_date")
    )
    held_run_ids: dict[int, set[int]] = {}
    for user_id, run_id in (
        CourseRunEnrollment.objects.filter(
            user_id__in=[e.user_id for e in enrollments],
            course_run__course=course,
        ).values_list("user_id", "course_run_id")
    ):
        held_run_ids.setdefault(user_id, set()).add(run_id)
    for enrollment in enrollments:
        held = held_run_ids.get(enrollment.user_id, set())
        enrollment.move_targets = [
            run
            for run in all_runs
            if run.id != course_run.id and run.id not in held
        ]

    all_participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .select_related("user")
        .order_by("user__username")
    )
    enrolled_user_ids = {e.user_id for e in enrollments}
    selectable_participants = [
        cu for cu in all_participants if cu.user_id not in enrolled_user_ids
    ]

    if not ctx.is_instructor:
        messages.error(request, ENROLLMENT_CHANGE_MESSAGE)

    return render(
        request,
        "courses/course_run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "course_run_enrollments",
            "course_run": course_run,
            "enrollments": enrollments,
            "selectable_participants": selectable_participants,
        },
    )


@login_required
@with_course_context()
def course_run_enroll(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """Enroll a course participant in this run (if not already enrolled)."""
    assert ctx is not None

    if not ctx.is_instructor:
        _refuse_enrollment_change(request)
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    if request.method != "POST":
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    course_run = get_object_or_404(
        CourseRun, id=course_run_id, course=ctx.course
    )

    course_user = get_object_or_404(
        CourseUser,
        id=request.POST.get("course_user_id"),
        course=ctx.course,
        is_participant=True,
    )
    username = course_user.user.username

    existing = CourseRunEnrollment.objects.filter(
        user=course_user.user, course_run=course_run
    ).exists()

    if existing:
        messages.warning(
            request, f"{username} is already enrolled in {course_run.title}."
        )
    else:
        CourseRunEnrollment.objects.create(
            user=course_user.user, course_run=course_run
        )
        messages.success(request, f"Enrolled {username} in {course_run.title}.")

    return redirect(
        "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
    )


@login_required
@with_course_context()
def course_run_remove_enrollment(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    enrollment_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """Remove a participant from this run."""
    assert ctx is not None

    if not ctx.is_instructor:
        _refuse_enrollment_change(request)
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    if request.method != "POST":
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    course_run = get_object_or_404(
        CourseRun, id=course_run_id, course=ctx.course
    )

    enrollment = get_object_or_404(
        CourseRunEnrollment, id=enrollment_id, course_run=course_run
    )
    username = enrollment.user.username
    enrollment.delete()

    messages.success(request, f"Removed {username} from {course_run.title}.")

    return redirect(
        "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
    )


@login_required
@with_course_context()
def course_run_move_enrollment(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    enrollment_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """Move a participant from this run to another run of the course."""
    assert ctx is not None

    if not ctx.is_instructor:
        _refuse_enrollment_change(request)
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    if request.method != "POST":
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    course_run = get_object_or_404(
        CourseRun, id=course_run_id, course=ctx.course
    )

    enrollment = get_object_or_404(
        CourseRunEnrollment, id=enrollment_id, course_run=course_run
    )
    username = enrollment.user.username

    target_run = get_object_or_404(
        CourseRun, id=request.POST.get("target_run_id"), course=ctx.course
    )

    if target_run.id == course_run.id:
        messages.warning(request, f"{username} is already in {course_run.title}.")
    elif CourseRunEnrollment.objects.filter(
        user=enrollment.user, course_run=target_run
    ).exists():
        messages.warning(
            request, f"{username} is already enrolled in {target_run.title}."
        )
    else:
        CourseRunEnrollment.objects.create(user=enrollment.user, course_run=target_run)
        enrollment.delete()
        messages.success(request, f"Moved {username} to {target_run.title}.")

    return redirect(
        "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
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
                history_entry["percentage"] = past_reg.result.percentage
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
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse:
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

    from .services import ProgressCalculator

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

    GET: Shows the results grid and the correction controls pre-filled.
    POST: dispatches by the clicked control:
      - "add_participant" button: registers a participant (walk-in) for a
        test on this date, without recording any result.
      - "change_test" button: changes which test a registration is for, on
        the same date, leaving any recorded result untouched.
      - otherwise: creates or updates TestResult for each registration.

    Corrections work regardless of the registration deadline or the test
    date having passed, and never create or alter a score or pass/fail.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run__course=course
    )

    tests = list(Test.objects.filter(course=course).order_by("running_number"))

    def _get_registrations() -> QuerySet[TestRegistration]:
        return (
            TestRegistration.objects.filter(test_date=test_date)
            .select_related("user", "test", "result")
            .order_by("user__last_name", "user__first_name", "user__username")
        )

    # Per user: the ids of tests they have a recorded passing result for
    # (attended and graded as having passed).
    passed_set = {
        (entry[0], entry[1])
        for entry in TestResult.objects.filter(
            passed=True,
            attended=True,
            test_registration__test__course=course,
        ).values_list(
            "test_registration__user_id", "test_registration__test_id"
        )
    }

    def next_unpassed(user_id: int) -> Test | None:
        """The participant's lowest-numbered test with no recorded passing result."""
        for test in tests:
            if (user_id, test.id) not in passed_set:
                return test
        return None

    participant_users = list(
        User.objects.filter(
            course_users__course=course, course_users__is_participant=True
        ).order_by("username")
    )

    def _render() -> HttpResponse:
        registrations = _get_registrations()
        for reg in registrations:
            reg.default_test = next_unpassed(reg.user_id)
        return render(
            request,
            "courses/instructor/record_test_results.html",
            {
                "course": course,
                "ctx": ctx,
                "active_tab": "manage_course_runs",
                "test_date": test_date,
                "registrations": registrations,
                "tests": tests,
                "participant_users": participant_users,
            },
        )

    def _pick_test(select_value: str, user_id: int, name: str) -> Test | None:
        """Resolve the chosen test, defaulting to the participant's next unpassed."""
        if select_value:
            target = Test.objects.filter(pk=select_value, course=course).first()
            if target is None:
                messages.error(request, "Choose a test.")
                return None
            return target
        target = next_unpassed(user_id)
        if target is None:
            messages.error(
                request,
                f"{name} has no test without a recorded passing result; "
                "choose a test explicitly.",
            )
        return target

    if request.method == "POST":
        change_reg_id = request.POST.get("change_test")
        if change_reg_id:
            registration = (
                TestRegistration.objects.filter(
                    id=change_reg_id, test_date=test_date
                )
                .select_related("user", "test")
                .first()
            )
            if registration is None:
                messages.error(
                    request, "That registration is not on this test date."
                )
                return _render()

            name = registration.user.get_full_name() or registration.user.username
            target = _pick_test(
                request.POST.get(f"new_test_{change_reg_id}", ""),
                registration.user_id,
                name,
            )
            if target is None:
                return _render()

            if (
                target.pk != registration.test_id
                and TestRegistration.objects.filter(
                    user=registration.user,
                    test=target,
                    test_date=test_date,
                ).exists()
            ):
                messages.error(
                    request,
                    f"{name} is already registered for {target.title} on this "
                    "test date.",
                )
                return _render()

            registration.test = target
            registration.save(update_fields=["test"])
            messages.success(
                request, f"Registration for {name} moved to {target.title}."
            )
            return _render()

        if "add_participant" in request.POST:
            participant = (
                User.objects.filter(pk=request.POST.get("add_user"))
                .filter(
                    course_users__course=course,
                    course_users__is_participant=True,
                )
                .order_by("pk")
                .first()
            )
            if participant is None:
                messages.error(request, "Choose a participant to add.")
                return _render()

            name = participant.get_full_name() or participant.username
            target = _pick_test(request.POST.get("add_test", ""), participant.pk, name)
            if target is None:
                return _render()

            if TestRegistration.objects.filter(
                user=participant, test=target, test_date=test_date
            ).exists():
                messages.error(
                    request,
                    f"{name} is already registered for {target.title} on this "
                    "test date.",
                )
                return _render()

            TestRegistration.objects.create(
                user=participant, test=target, test_date=test_date
            )
            messages.success(
                request, f"{name} registered for {target.title} on this test date."
            )
            return _render()

        registrations = _get_registrations()
        percentages: dict[int, float | None] = {}
        errors: list[str] = []
        invalid: set[int] = set()

        for reg in registrations:
            name = reg.user.get_full_name() or reg.user.username
            score_str = request.POST.get(f"reg_{reg.id}_points", "").strip()
            if not score_str:
                percentages[reg.id] = None
                continue

            try:
                value = float(score_str)
            except ValueError:
                errors.append(
                    f"Score for {name} was skipped: enter a percentage "
                    "between 0 and 100 (e.g. 87.5)."
                )
                invalid.add(reg.id)
                continue

            if not 0 <= value <= 100:
                errors.append(
                    f"Score for {name} was skipped: enter a percentage "
                    f"between 0 and 100, got {score_str}."
                )
                invalid.add(reg.id)
                continue

            percentages[reg.id] = value

        saved = 0
        for reg in registrations:
            if reg.id in invalid:
                continue
            prefix = f"reg_{reg.id}"
            attended = request.POST.get(f"{prefix}_attended") == "on"
            passed_str = request.POST.get(f"{prefix}_passed", "")
            notes = request.POST.get(f"{prefix}_notes", "").strip()

            passed: bool | None = None
            if passed_str == "true":
                passed = True
            elif passed_str == "false":
                passed = False

            TestResult.objects.update_or_create(
                test_registration=reg,
                defaults={
                    "attended": attended,
                    "percentage": percentages[reg.id],
                    "passed": passed,
                    "notes": notes,
                    "recorded_by": request.user,
                },
            )
            saved += 1

        if errors:
            for error in errors:
                messages.error(request, error)
            if saved:
                messages.success(
                    request, "Test results saved for the remaining registrations."
                )
            return _render()

        messages.success(request, "Test results saved successfully.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    return _render()
