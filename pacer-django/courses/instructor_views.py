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
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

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
    UnitProgress,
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
                filter=Q(enrollments__user__is_staff=False)
                & ~Q(enrollments__course_run__status=CourseRun.Status.DEMO),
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
@with_course_context(require_instructor=True)
def create_course_run(
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse | HttpResponseRedirect:
    """Create a new course run through an in-application form."""
    assert ctx is not None
    course = ctx.course
    assert course is not None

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
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "form": form,
            "heading": "Create course run",
        },
    )


@login_required
@with_course_context(require_instructor=True)
def edit_course_run(
    request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None
) -> HttpResponse | HttpResponseRedirect:
    """Edit an existing course run through an in-application form."""
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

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
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "form": form,
            "heading": "Edit course run",
            "course_run": course_run,
        },
    )


@dataclass
class CourseRunParticipantMetrics:
    """Additional course-wide test figures shown on a run overview."""

    test_failures: int
    open_failures: int | None
    days_since_last_attended: int | None
    registered_ahead: bool


@dataclass
class NextTestSummaryRow:
    """The next-test distribution for one test in a course run."""

    test: Test
    up_next: int
    second_or_later_try: int


@login_required
@with_course_context(require_instructor=True)
def course_run_overview(
    request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None
) -> HttpResponse:
    """Show progress figures for the participants enrolled in one course run."""
    assert ctx is not None
    course = ctx.course
    assert course is not None
    course_run = get_object_or_404(
        CourseRun.objects.select_related("instructor"), id=course_run_id, course=course
    )
    enrolled_user_ids = list(
        CourseRunEnrollment.objects.filter(
            course_run=course_run,
            user__is_staff=False,
            course_run__status__in=[CourseRun.Status.ACTIVE, CourseRun.Status.COMPLETED],
        ).values_list("user_id", flat=True)
    )
    participants = [
        participant
        for participant in ProgressCalculator(course).get_instructor_overview()
        if participant.user_id in enrolled_user_ids
    ]
    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    today = timezone.localdate()

    registrations = TestRegistration.objects.filter(
        user_id__in=enrolled_user_ids, test__course=course
    ).select_related("test", "test_date", "result")
    passed_tests_by_user: dict[int, set[int]] = {}
    failed_by_user_and_test: dict[tuple[int, int], int] = {}
    failures_by_user: dict[int, int] = {}
    last_attended_by_user: dict[int, date] = {}
    registered_ahead_by_user: set[int] = set()

    for registration in registrations:
        result = getattr(registration, "result", None)
        if result and result.attended:
            attended_date = registration.test_date.scheduled_at.date()
            previous = last_attended_by_user.get(registration.user_id)
            if previous is None or attended_date > previous:
                last_attended_by_user[registration.user_id] = attended_date
            if result.passed is True:
                passed_tests_by_user.setdefault(registration.user_id, set()).add(
                    registration.test_id
                )
            elif result.passed is False:
                key = (registration.user_id, registration.test_id)
                failed_by_user_and_test[key] = failed_by_user_and_test.get(key, 0) + 1
                failures_by_user[registration.user_id] = (
                    failures_by_user.get(registration.user_id, 0) + 1
                )
        if registration.test_date.scheduled_at.date() > today:
            registered_ahead_by_user.add(registration.user_id)

    metrics_by_user: dict[int, CourseRunParticipantMetrics] = {}
    next_test_by_user: dict[int, Test | None] = {}
    for participant in participants:
        user_id = participant.user_id
        next_test = next(
            (test for test in tests if test.id not in passed_tests_by_user.get(user_id, set())),
            None,
        )
        next_test_by_user[user_id] = next_test
        last_attended = last_attended_by_user.get(user_id)
        metrics_by_user[user_id] = CourseRunParticipantMetrics(
            test_failures=failures_by_user.get(user_id, 0),
            open_failures=(failed_by_user_and_test.get((user_id, next_test.id), 0) if next_test else None),
            days_since_last_attended=(today - last_attended).days if last_attended else None,
            registered_ahead=user_id in registered_ahead_by_user,
        )

    next_test_summary = [
        NextTestSummaryRow(
            test=test,
            up_next=sum(next_test_by_user[p.user_id] == test for p in participants),
            second_or_later_try=sum(
                next_test_by_user[p.user_id] == test
                and failed_by_user_and_test.get((p.user_id, test.id), 0) > 0
                for p in participants
            ),
        )
        for test in tests
    ]

    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = (
            f'attachment; filename="{course.slug}_{course_run.id}_participant_overview.csv"'
        )
        writer = csv.writer(response)
        writer.writerow([
            "Name", "Username", "Email", "Units Completed", "Units Due", "Tests Completed",
            "Tests Due", "Test Failures", "Open Failures", "Days Since Last Attended",
            "Registered Ahead", "Status",
        ])
        for participant in participants:
            metrics = metrics_by_user[participant.user_id]
            writer.writerow([
                participant.display_name, participant.username, participant.email,
                participant.units_completed, participant.units_due, participant.tests_completed,
                participant.tests_due, metrics.test_failures, metrics.open_failures or "",
                metrics.days_since_last_attended if metrics.days_since_last_attended is not None else "",
                "✓" if metrics.registered_ahead else "", participant.status.label,
            ])
        return response

    return render(
        request,
        "courses/course_run_overview.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "active_course_run_id": course_run.id,
            "course_run": course_run,
            "participants": participants,
            "metrics_by_user": metrics_by_user,
            "next_test_summary": next_test_summary,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def participant_detail(
    request: HttpRequest, slug: str, user_id: int, ctx: CourseContext | None = None
) -> HttpResponse:
    """Show an instructor the complete, read-only course history of a student."""
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_user = get_object_or_404(
        CourseUser.objects.select_related("user"),
        course=course,
        user_id=user_id,
        is_participant=True,
    )
    user = course_user.user
    participant = next(
        (
            row
            for row in ProgressCalculator(course).get_instructor_overview()
            if row.user_id == user.id
        ),
        None,
    )
    if participant is None:
        # A participant without an active or completed run has no overview row.
        # They can still have a read-only history page.
        participant = None

    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    registrations = list(
        TestRegistration.objects.filter(user=user, test__course=course)
        .select_related("test", "test_date", "result")
        .order_by("test_date__scheduled_at", "test__running_number")
    )
    passed_test_ids: set[int] = set()
    failures_by_test: dict[int, int] = {}
    test_failures = 0
    last_attended: date | None = None
    registered_ahead = False
    today = timezone.localdate()
    for registration in registrations:
        result = getattr(registration, "result", None)
        if result and result.attended:
            attended_on = registration.test_date.scheduled_at.date()
            if last_attended is None or attended_on > last_attended:
                last_attended = attended_on
            if result.passed is True:
                passed_test_ids.add(registration.test_id)
            elif result.passed is False:
                failures_by_test[registration.test_id] = (
                    failures_by_test.get(registration.test_id, 0) + 1
                )
                test_failures += 1
        if registration.test_date.scheduled_at.date() > today:
            registered_ahead = True

    next_test = next((test for test in tests if test.id not in passed_test_ids), None)
    enrollments = list(
        CourseRunEnrollment.objects.filter(user=user, course_run__course=course)
        .select_related("course_run")
        .order_by("sequence", "course_run__start_date")
    )
    unit_progress = (
        UnitProgress.objects.filter(
            user=user, unit__course=course, started_at__isnull=False
        )
        .select_related("unit")
        .order_by("unit__running_number")
    )

    return render(
        request,
        "courses/participant_detail.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "student": user,
            "course_user": course_user,
            "participant": participant,
            "enrollments": enrollments,
            "unit_progress": unit_progress,
            "registrations": registrations,
            "next_test": next_test,
            "test_failures": test_failures,
            "open_failures": (
                failures_by_test.get(next_test.id, 0) if next_test is not None else None
            ),
            "days_since_last_attended": (
                (today - last_attended).days if last_attended is not None else None
            ),
            "registered_ahead": registered_ahead,
        },
    )


@login_required
@with_course_context()
def course_run_enrollments(
    request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None
) -> HttpResponse:
    """Manage the roster of a course run."""
    assert ctx is not None
    course = ctx.course
    assert course is not None
    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)
    enrollments = CourseRunEnrollment.objects.filter(course_run=course_run).select_related("user").order_by("user__username")
    enrolled_user_ids = enrollments.values_list("user_id", flat=True)
    move_targets_by_enrollment = {
        enrollment.id: list(
            CourseRun.objects.filter(course=course)
            .exclude(enrollments__user_id=enrollment.user_id)
            .order_by("start_date", "title")
        )
        for enrollment in enrollments
    }
    available_participants = CourseUser.objects.filter(
        course=course, is_participant=True
    ).exclude(user_id__in=enrolled_user_ids).select_related("user").order_by("user__username")
    return render(
        request,
        "courses/course_run_enrollments.html",
        {
            "course": course, "ctx": ctx, "active_tab": "manage_course_runs",
            "active_course_run_id": course_run.id, "course_run": course_run,
            "enrollments": enrollments, "available_participants": available_participants,
            "move_targets_by_enrollment": move_targets_by_enrollment,
        },
    )


@login_required
@with_course_context()
def enroll_participant_in_course_run(
    request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None
) -> HttpResponseRedirect:
    """Add a course participant to this run."""
    assert ctx is not None
    course = ctx.course
    assert course is not None
    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)
    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run.id
        )
    if request.method == "POST":
        course_user = get_object_or_404(
            CourseUser, id=request.POST.get("course_user_id"), course=course, is_participant=True
        )
        CourseRunEnrollment.objects.get_or_create(user=course_user.user, course_run=course_run)
        messages.success(request, f"Enrolled {course_user.user.username} in {course_run.title}.")
    return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run.id)


@login_required
@with_course_context()
def move_participant_to_course_run(
    request: HttpRequest, slug: str, course_run_id: int, enrollment_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """Move an enrollment to another run without touching test records."""
    assert ctx is not None
    course = ctx.course
    assert course is not None
    enrollment = get_object_or_404(
        CourseRunEnrollment.objects.select_related("user", "course_run"),
        id=enrollment_id, course_run_id=course_run_id, course_run__course=course,
    )
    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )
    if request.method == "POST":
        target_run = get_object_or_404(
            CourseRun, id=request.POST.get("target_run_id"), course=course
        )
        if target_run.id != enrollment.course_run_id and not CourseRunEnrollment.objects.filter(
            user=enrollment.user, course_run=target_run
        ).exists():
            username = enrollment.user.username
            with transaction.atomic():
                CourseRunEnrollment.objects.create(user=enrollment.user, course_run=target_run)
                enrollment.delete()
            messages.success(request, f"Moved {username} to {target_run.title}.")
    return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)


@login_required
@with_course_context()
def remove_participant_from_course_run(
    request: HttpRequest, slug: str, course_run_id: int, enrollment_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """Remove one participant from this run."""
    assert ctx is not None
    course = ctx.course
    assert course is not None
    enrollment = get_object_or_404(
        CourseRunEnrollment.objects.select_related("user", "course_run"),
        id=enrollment_id, course_run_id=course_run_id, course_run__course=course,
    )
    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )
    if request.method == "POST":
        username = enrollment.user.username
        title = enrollment.course_run.title
        enrollment.delete()
        messages.success(request, f"Removed {username} from {title}.")
    return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)


@login_required
@with_course_context(require_instructor=True)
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
@with_course_context(require_instructor=True)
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


def _next_not_yet_passed_test(
    user_id: int, tests: list[Test]
) -> Test | None:
    """Return the first course test without an attended passing result."""
    passed_test_ids = set(
        TestResult.objects.filter(
            test_registration__user_id=user_id,
            test_registration__test__in=tests,
            attended=True,
            passed=True,
        ).values_list("test_registration__test_id", flat=True)
    )
    return next((test for test in tests if test.id not in passed_test_ids), None)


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

    GET: Shows form pre-filled with existing results.
    POST: Creates or updates TestResult for each registration.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run__course=course
    )

    tests = list(Test.objects.filter(course=course).order_by("running_number"))

    if request.method == "POST" and request.POST.get("action") == "add_participant":
        course_user = get_object_or_404(
            CourseUser.objects.select_related("user"),
            id=request.POST.get("participant_id"),
            course=course,
            is_participant=True,
        )
        selected_test_id = request.POST.get("test_id")
        test = (
            get_object_or_404(Test, id=selected_test_id, course=course)
            if selected_test_id
            else _next_not_yet_passed_test(course_user.user_id, tests)
        )
        if test is None:
            messages.error(request, f"Choose a test for {course_user.user.username}.")
        elif TestRegistration.objects.filter(
            user=course_user.user, test=test, test_date=test_date
        ).exists():
            messages.error(
                request,
                f"{course_user.user.username} is already registered for {test.title} on this date.",
            )
        else:
            TestRegistration.objects.create(
                user=course_user.user, test=test, test_date=test_date
            )
            messages.success(
                request, f"Registered {course_user.user.username} for {test.title}."
            )
        return redirect("courses:record_test_results", slug=slug, test_date_id=test_date_id)

    if request.method == "POST" and request.POST.get("action") == "change_test":
        registration = get_object_or_404(
            TestRegistration.objects.select_related("user"),
            id=request.POST.get("registration_id"),
            test_date=test_date,
        )
        selected_test_id = request.POST.get("test_id")
        test = (
            get_object_or_404(Test, id=selected_test_id, course=course)
            if selected_test_id
            else _next_not_yet_passed_test(registration.user_id, tests)
        )
        if test is None:
            messages.error(request, f"Choose a test for {registration.user.username}.")
        elif test.id != registration.test_id and TestRegistration.objects.filter(
            user=registration.user, test=test, test_date=test_date
        ).exists():
            messages.error(
                request,
                f"{registration.user.username} is already registered for {test.title} on this date.",
            )
        else:
            registration.test = test
            registration.save(update_fields=["test"])
            messages.success(
                request, f"Moved {registration.user.username}'s registration to {test.title}."
            )
        return redirect("courses:record_test_results", slug=slug, test_date_id=test_date_id)

    registrations = (
        TestRegistration.objects.filter(test_date=test_date)
        .select_related("user", "test", "result")
        .order_by("user__last_name", "user__first_name", "user__username")
    )

    if request.method == "POST":
        parsed: list[tuple[TestRegistration, dict[str, Any]]] = []
        errors: list[str] = []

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

        if errors:
            for error in errors:
                messages.error(request, error)
            return redirect(
                "courses:record_test_results",
                slug=slug,
                test_date_id=test_date_id,
            )

        for reg, defaults in parsed:
            # Do not turn an untouched, newly-added registration into a result.
            # Attendance or notes alone are nevertheless a result record.
            if (
                not hasattr(reg, "result")
                and not defaults["attended"]
                and defaults["percentage"] is None
                and defaults["passed"] is None
                and not defaults["notes"]
            ):
                continue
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

    participants = list(
        CourseUser.objects.filter(course=course, is_participant=True)
        .select_related("user")
        .order_by("user__username")
    )
    for registration in registrations:
        registration.next_test = _next_not_yet_passed_test(  # type: ignore[attr-defined]
            registration.user_id, tests
        )

    next_tests_by_participant: dict[int, int | None] = {}
    for participant in participants:
        next_test = _next_not_yet_passed_test(participant.user_id, tests)
        next_tests_by_participant[participant.id] = next_test.id if next_test else None

    return render(
        request,
        "courses/instructor/record_test_results.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "test_date": test_date,
            "registrations": registrations,
            "participants": participants,
            "tests": tests,
            "next_tests_by_participant": next_tests_by_participant,
        },
    )
