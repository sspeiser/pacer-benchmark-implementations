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
from typing import TYPE_CHECKING, Any

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render

from accounts.utils import get_authenticated_user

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
@with_course_context()
def manage_participants(
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    View and manage course participants.

    Shows list of all enrolled participants with their pace levels.
    Allows removing participants or changing their pace (instructors only).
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
@with_course_context()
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

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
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
@with_course_context()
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

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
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
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    View and manage course runs.

    Lists every run of the course in one sortable, filterable table. Defaults
    to showing every run; a status filter and a scope narrow it.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None
    user = get_authenticated_user(request)

    status_filter = request.GET.get("status", "all")
    scope = request.GET.get("scope", "all")

    course_runs = CourseRun.objects.filter(course=course)

    valid_statuses = {choice[0] for choice in CourseRun.Status.choices}
    if status_filter in valid_statuses:
        course_runs = course_runs.filter(status=status_filter)

    if scope == "mine":
        course_runs = course_runs.filter(instructor=user)

    course_runs = (
        course_runs.select_related("instructor")
        .annotate(
            num_test_dates=Count("test_dates", distinct=True),
            num_enrolled=Count(
                "enrollments",
                filter=Q(enrollments__user__is_staff=False),
                distinct=True,
            ),
        )
        .order_by("-semester", "study_program", "course_level")
    )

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
    """Create a new course run through an in-application form."""
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method == "POST":
        if not ctx.is_instructor:
            messages.error(request, "Only instructors can change enrollments.")
            return redirect("courses:manage_course_runs", slug=slug)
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
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "form": form,
            "heading": "Create course run",
        },
    )


@login_required
@with_course_context()
def edit_course_run(
    request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None
) -> HttpResponse | HttpResponseRedirect:
    """Edit an existing course run through an in-application form."""
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if request.method == "POST":
        if not ctx.is_instructor:
            messages.error(request, "Only instructors can change enrollments.")
            return redirect("courses:manage_course_runs", slug=slug)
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
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "form": form,
            "heading": "Edit course run",
            "course_run": course_run,
        },
    )


@login_required
@with_course_context()
def course_run_test_dates(
    request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    Show a run's test dates, reached through the run's own address.

    Lists the run's test dates and offers recording results, exporting
    registrations, and generating new test dates (the generation form is
    rendered inline).
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(
        CourseRun.objects.prefetch_related("test_dates__registrations"),
        id=course_run_id,
        course=course,
    )

    return render(
        request,
        "courses/course_run_test_dates.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_run": course_run,
            "form": CreateTestDatesForm(),
        },
    )


@login_required
@with_course_context()
def create_test_dates(
    request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None
) -> HttpResponse | HttpResponseRedirect:
    """
    Generate test dates for a course run.

    Handles form submission to bulk-create test dates with regular intervals.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if request.method == "POST":
        if not ctx.is_instructor:
            messages.error(request, "Only instructors can change enrollments.")
            return redirect(
                "courses:course_run_test_dates", slug=slug, course_run_id=course_run_id
            )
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
            return redirect(
                "courses:course_run_test_dates", slug=slug, course_run_id=course_run_id
            )
    else:
        form = CreateTestDatesForm()

    return render(
        request,
        "courses/create_test_dates.html",
        {
            "form": form,
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_run": course_run,
        },
    )


@login_required
@with_course_context()
def export_test_date_registrations(
    request: HttpRequest, slug: str, test_date_id: int, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    Export CSV of participants registered for a test date.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect("courses:manage_course_runs", slug=slug)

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
@with_course_context()
def course_run_overview(
    request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    Overview of exactly the participants enrolled in one course run.

    Shows the same per-participant figures the course-wide overview shows,
    scoped to this run's roster, and links onward to the run's schedule, test
    dates and enrollments. Supports CSV export via ?format=csv.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(
        CourseRun.objects.select_related("instructor"),
        id=course_run_id,
        course=course,
    )

    calc = ProgressCalculator(course)
    participants = calc.get_instructor_overview(course_run=course_run)

    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        filename = f"{course.slug}_{course_run_id}_overview.csv"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'

        writer = csv.writer(response)
        writer.writerow([
            "Name",
            "Username",
            "Email",
            "Units Completed",
            "Units Due",
            "Units %",
            "Tests Completed",
            "Tests Due",
            "Tests %",
            "Tests Failed",
            "Next Unit",
            "Next Test",
            "Status",
        ])

        for p in participants:
            writer.writerow([
                p.display_name,
                p.username,
                p.email,
                p.units_completed,
                p.units_due,
                f"{p.units_percentage}%",
                p.tests_completed,
                p.tests_due,
                f"{p.tests_percentage}%",
                p.tests_failed,
                f"Unit {p.next_unit_number}" if p.next_unit_number else "",
                f"Test {p.next_test_number}" if p.next_test_number else "",
                p.status.label,
            ])

        return response

    return render(
        request,
        "courses/course_run_overview.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_run": course_run,
            "participants": participants,
        },
    )


@login_required
@with_course_context()
def course_run_enrollments(
    request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None
) -> HttpResponse | HttpResponseRedirect:
    """
    Manage the participants enrolled in one course run.

    GET lists the run's roster and offers a select of the course's
    participants not already in this run. POST enrolls the chosen participant
    (instructors only).
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if request.method == "POST":
        if not ctx.is_instructor:
            messages.error(request, "Only instructors can change enrollments.")
            return redirect(
                "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
            )
        course_user_id = request.POST.get("course_user_id")
        course_user = get_object_or_404(
            CourseUser, id=course_user_id, course=course, is_participant=True
        )
        _, created = CourseRunEnrollment.objects.get_or_create(
            user=course_user.user, course_run=course_run
        )
        if created:
            messages.success(
                request,
                f"Enrolled {course_user.user.username} in {course_run.title}.",
            )
        else:
            messages.warning(
                request,
                f"{course_user.user.username} is already enrolled in "
                f"{course_run.title}.",
            )
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    enrolled_user_ids = list(
        CourseRunEnrollment.objects.filter(course_run=course_run).values_list(
            "user_id", flat=True
        )
    )

    enrolled = (
        CourseUser.objects.filter(
            course=course, is_participant=True, user_id__in=enrolled_user_ids
        )
        .select_related("user")
        .order_by("user__username")
    )

    available = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .exclude(user_id__in=enrolled_user_ids)
        .select_related("user")
        .order_by("user__username")
    )

    # For the "Move to another run" control, each enrolled participant may only
    # be offered runs of this course they are not already enrolled in.
    all_course_runs = list(
        CourseRun.objects.filter(course=course).order_by("title")
    )
    enrolled_runs_by_user: dict[int, set[int]] = {}
    for user_id, run_id in CourseRunEnrollment.objects.filter(
        course_run__course=course
    ).values_list("user_id", "course_run_id"):
        enrolled_runs_by_user.setdefault(user_id, set()).add(run_id)

    enrolled_rows = []
    for course_user in enrolled:
        held = enrolled_runs_by_user.get(course_user.user_id, set())
        candidate_runs = [run for run in all_course_runs if run.id not in held]
        enrolled_rows.append(
            {"course_user": course_user, "candidate_runs": candidate_runs}
        )

    return render(
        request,
        "courses/course_run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_run": course_run,
            "enrolled_rows": enrolled_rows,
            "available": available,
        },
    )


@login_required
@with_course_context()
def move_to_run(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    course_user_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """Move a participant from one course run to another.

    Enrolls the participant in the chosen target run and removes their
    enrollment in the current run. Previously recorded test results are left
    untouched, so cross-run aggregated progress survives the move.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if request.method != "POST":
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    course_user = get_object_or_404(CourseUser, id=course_user_id, course=course)

    target_run = get_object_or_404(
        CourseRun, id=request.POST.get("target_run_id"), course=course
    )

    CourseRunEnrollment.objects.get_or_create(
        user=course_user.user, course_run=target_run
    )

    enrollment = CourseRunEnrollment.objects.filter(
        user=course_user.user, course_run=course_run
    ).first()
    if enrollment is not None:
        enrollment.delete()

    messages.success(
        request,
        f"Moved {course_user.user.username} to {target_run.title}.",
    )

    return redirect(
        "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
    )


@login_required
@with_course_context()
def remove_from_run(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    course_user_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """Remove a participant from a course run."""
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if request.method != "POST":
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    course_user = get_object_or_404(
        CourseUser, id=course_user_id, course=course
    )

    enrollment = CourseRunEnrollment.objects.filter(
        user=course_user.user, course_run=course_run
    ).first()
    if enrollment is not None:
        enrollment.delete()
        messages.success(
            request,
            f"Removed {course_user.user.username} from {course_run.title}.",
        )

    return redirect(
        "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
    )


@login_required
@with_course_context()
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
@with_course_context()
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


@functools.lru_cache(maxsize=None)
def _get_course_tests_cached(course_id: int) -> list[Test]:
    """Return all tests for a course, ordered by running number (cached)."""
    return list(Test.objects.filter(course_id=course_id).order_by("running_number"))


def _next_not_yet_passed_test(
    user: User,
    course: Course,
    exclude_test_date: TestDate | None = None,
    exclude_current: bool = False,
) -> Test | None:
    """
    Determine a participant's next test that has not yet been passed.

    Walks through the course's tests in running-number order and checks
    whether the user already has a passing result (attended=True, passed=True)
    against any registration for that test on *any* valid test date.

    Args:
        user: The participant to evaluate.
        course: Course whose test sequence we walk through.
        exclude_test_date: If provided, ignore results from this specific
            test date (useful when reassigning a test and we don't want the
            *current* registration's pending result to block us from seeing
            earlier failures).
        exclude_current: If True and the first not-yet-passed test is the one
            the user is *currently* registered for on this date, skip it and
            return the next candidate.  This prevents reassigning a failing
            participant to the exact same test they already failed.

    Returns:
        The ``Test`` object of the first not-yet-passed test, or ``None`` if
        every test has been passed (or the course has no tests).
    """
    tests = _get_course_tests_cached(course.id)

    # For each test, check if there exists ANY registration where the user
    # has attended AND passed.
    for test in tests:
        has_passed = TestResult.objects.filter(
            test_registration__user=user,
            test_registration__test=test,
            attended=True,
            passed=True,
        ).exists()

        if not has_passed:
            # This test hasn't been passed yet.
            # If exclude_current is True and this is the current assignment,
            # skip it so the instructor can move forward instead of looping.
            if (exclude_current
                and exclude_test_date is not None):
                currently_assigned = TestRegistration.objects.filter(
                    user=user,
                    test=test,
                    test_date=exclude_test_date,
                ).exists()
                if currently_assigned:
                    continue
            return test

    # All tests passed -- return None
    return None


@login_required
@with_course_context()
def record_test_results(
    request: HttpRequest,
    slug: str,
    test_date_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponse | HttpResponseRedirect:
    """
    Record or edit test results for all registrations on a test date.

    GET: Shows form pre-filled with existing results.
    POST: Creates/updates TestResult for each registration, handles walk-in
          additions and test reassignments (instructors only).

    Structural changes (walk-in additions, test reassignments) do NOT trigger
    auto-grading or modify existing TestResult records. All deadline/date
    validation is bypassed for this correction workflow.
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

    # Gather all tests for this course (for test reassignment dropdowns)
    all_tests = list(
        Test.objects.filter(course=course).order_by("running_number")
    )

    # Participants enrolled in the associated course run who are NOT yet
    # registered for THIS test date.  These are walk-in candidates.
    run_enrolled_ids: set[int] = set(
        CourseRunEnrollment.objects.filter(
            course_run=test_date.course_run
        ).values_list("user_id", flat=True)
    )
    already_registered_ids: set[int] = set(
        TestRegistration.objects.filter(
            test_date=test_date
        ).values_list("user_id", flat=True)
    )
    walk_in_candidates: list[dict[str, Any]] = []
    for cu in CourseUser.objects.filter(
        course=course,
        is_participant=True,
        user_id__in=run_enrolled_ids,
    ).select_related("user"):
        if cu.user_id not in already_registered_ids:
            walk_in_candidates.append({
                "id": cu.id,
                "username": cu.user.username,
                "display_name": (cu.user.get_full_name()
                                 or cu.user.username).lower(),
            })

    if request.method == "POST":
        if not ctx.is_instructor:
            messages.error(request, "Only instructors can edit test results.")
            return redirect(
                "courses:record_test_results",
                slug=slug,
                test_date_id=test_date_id,
            )

        errors: list[str] = []
        action_errors: list[str] = []

        # ---- Handle walk-in additions first ----
        walk_in_user_id = request.POST.get("walk_in_user_id")
        walk_in_test_id = request.POST.get("walk_in_test_id")
        if walk_in_user_id and int(walk_in_user_id) > 0:
            target_user = get_object_or_404(
                settings.AUTH_USER_MODEL, id=walk_in_user_id
            )
            # Determine which test to assign (default: next not-yet-passed)
            if walk_in_test_id and int(walk_in_test_id) > 0:
                chosen_test = get_object_or_404(
                    Test, id=walk_in_test_id, course=course
                )
            else:
                chosen_test = _next_not_yet_passed_test(
                    target_user, course, exclude_test_date=None
                ) or all_tests[0] if all_tests else None

            if not chosen_test:
                errors.append("Could not determine a test for walk-in registration.")
            else:
                # Duplicate check: ensure user is not already registered
                existing = TestRegistration.objects.filter(
                    user=target_user,
                    test_date=test_date,
                ).exists()
                if existing:
                    errors.append(
                        f"{target_user.username} is already registered for "
                        f"this test date."
                    )
                else:
                    TestRegistration.objects.create(
                        user=target_user,
                        test=chosen_test,
                        test_date=test_date,
                    )

        # ---- Handle structural actions (test reassignment) ----
        for reg in registrations:
            prefix = f"reg_{reg.id}"
            action = request.POST.get(f"{prefix}_action")
            if action == "change_test":
                # Determine new test
                new_test_id = request.POST.get(f"{prefix}_new_test_id")
                if not new_test_id or int(new_test_id) <= 0:
                    # No explicit choice -> default to next not-yet-passed
                    new_test = _next_not_yet_passed_test(
                        reg.user, course,
                        exclude_test_date=test_date,
                        exclude_current=True,
                    )
                else:
                    try:
                        new_test = Test.objects.get(id=int(new_test_id), course=course)
                    except (Test.DoesNotExist, ValueError):
                        action_errors.append(
                            f"Invalid test selected for "
                            f"{reg.user.username}."
                        )
                        continue
                    if not new_test:
                        action_errors.append(
                            f"No valid test found for "
                            f"{reg.user.username}."
                        )
                        continue

                if new_test is None:
                    new_test = all_tests[0]  # fallback to first test

                # Check duplicate: changing to the same test is harmless
                if reg.test_id != new_test.id:
                    # Ensure no other registration on this date already uses
                    # user+new_test combo (shouldn't happen, but guard)
                    conflict = TestRegistration.objects.filter(
                        user=reg.user,
                        test=new_test,
                        test_date=test_date,
                    ).exists()
                    if not conflict:
                        reg.test = new_test
                        reg.save(update_fields=["test"])

        # ---- Handle grading (attended, percentage, passed, notes) ----
        parsed: list[tuple[TestRegistration, dict[str, Any]]] = []

        for reg in registrations:
            prefix = f"reg_{reg.id}"
            attended = request.POST.get(f"{prefix}_attended") == "on"
            percentage_str = request.POST.get(f"{prefix}_percentage", "").strip()
            passed_str = request.POST.get(f"{prefix}_passed", "")
            notes = request.POST.get(f"{prefix}_notes", "").strip()

            name = reg.user.get_full_name() or reg.user.username

            percentage: float | None = None
            if percentage_str:
                try:
                    percentage = float(percentage_str.replace(",", "."))
                except ValueError:
                    errors.append(
                        f"{name}: '{percentage_str}' is not a valid percentage. "
                        "Enter a number between 0 and 100."
                    )
                    continue
                if percentage < 0 or percentage > 100:
                    errors.append(
                        f"{name}: {percentage_str} is outside the allowed range. "
                        "The score is a percentage between 0 and 100."
                    )
                    continue

            passed: bool | None = None
            if passed_str == "true":
                passed = True
            elif passed_str == "false":
                passed = False
            # If the user only marks attendance without selecting pass/fail, 
            # leave passed as is (don't overwrite existing value with None)

            parsed.append(
                (
                    reg,
                    {
                        "attended": attended,
                        "percentage": percentage,
                        "passed": passed,
                        "notes": notes,
                        "recorded_by": request.user,
                    },
                )
            )

        if errors or action_errors:
            for error in errors + action_errors:
                messages.error(request, error)
        else:
            for reg, defaults in parsed:
                # Preserve previous pass/fail when ungraded (passed=None)
                existing_result = getattr(reg, "result", None)
                if existing_result and defaults["passed"] is None:
                    defaults["passed"] = existing_result.passed
                TestResult.objects.update_or_create(
                    test_registration=reg,
                    defaults=defaults,
                )
            messages.success(request, "Test results saved successfully.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    # Pre-compute next-not-passed tests for each existing registration so the
    # template can use them as default selections in the reassignment dropdown.
    defaults_per_reg: dict[int, int | None] = {}
    for reg in registrations:
        nxt = _next_not_yet_passed_test(
            reg.user, course,
            exclude_test_date=test_date,
            exclude_current=True,
        )
        current_is_failed_or_missing = (
            (hasattr(reg, "result") 
             and reg.result
             and reg.result.attended
             and reg.result.passed is False)
            or not hasattr(reg, "result")
            or not getattr(getattr(reg, "result", None), "attended", False)
        )
        # Default to current test if it wasn't failed/absent; otherwise next one
        if nxt and (current_is_failed_or_missing):
            defaults_per_reg[reg.id] = nxt.id
        else:
            defaults_per_reg[reg.id] = reg.test_id

    return render(
        request,
        "courses/instructor/record_test_results.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "test_date": test_date,
            "registrations": registrations,
            "all_tests": all_tests,
            "walk_in_candidates": walk_in_candidates,
            "defaults_per_reg": defaults_per_reg,
        },
    )
