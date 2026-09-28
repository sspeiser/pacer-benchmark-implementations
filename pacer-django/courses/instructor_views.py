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
from datetime import date, datetime, timedelta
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


@dataclass
class NextTestSummaryRow:
    """A row in the next-test summary table."""
    test_number: int
    test_title: str
    up_next: int  # how many participants have this test as their next test
    second_or_later_try: int  # of those, how many have at least one failed sitting


@login_required
@with_course_context(require_instructor=True)
def course_run_overview(
    request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    Overview of exactly the participants enrolled in one course run.

    Shows per-participant figures scoped to this run's roster and a summary
    of each test's next-test distribution. Supports CSV export via ?format=csv.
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

    # Build next-test summary: for each test in the course, count how many of
    # this run's participants have it as their "next test" and how many of those
    # have at least one failed sitting of it.
    all_tests = list(Test.objects.filter(course=course).order_by("running_number"))

    summary_rows: list[NextTestSummaryRow] = []
    for test in all_tests:
        up_next_count = 0
        second_try_count = 0
        for p in participants:
            if p.next_test_number == test.running_number:
                up_next_count += 1
                # Check if this participant has any failed sitting of this test
                # (open_failures > 0 means they have at least one failed sitting)
                if p.open_failures is not None and p.open_failures > 0:
                    second_try_count += 1
        summary_rows.append(
            NextTestSummaryRow(
                test_number=test.running_number,
                test_title=test.title,
                up_next=up_next_count,
                second_or_later_try=second_try_count,
            )
        )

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
            "Test Failures",
            "Open Failures",
            "Days Since Last Attended",
            "Registered Ahead",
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
                p.total_test_failures,
                p.open_failures if p.open_failures is not None else "",
                p.days_since_last_attended if p.days_since_last_attended is not None else "",
                "Yes" if p.has_future_registration else "",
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
            "summary_rows": summary_rows,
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
    participants not already in this run. POST enrolls the chosen participant.

    Viewing is open to anyone with course access, but only instructors (and
    staff) may change enrollments; a non-instructor sees the roster without
    the controls and is told why.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if request.method == "POST":
        if not ctx.is_instructor:
            # Refuse the change and send them back to the enrollments page,
            # which tells them why (see the template's instructor guard).
            return redirect(
                "courses:course_run_enrollments",
                slug=slug,
                course_run_id=course_run_id,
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


def _get_next_not_yet_passed_test(
    user_id: int, course: "Course"
) -> "Test | None":
    """
    Find the lowest-numbered test in the course for which a participant
    has no recorded passing result.

    A passing result is one where the participant attended and was graded
    as having passed (passed=True). Tests that were failed, missed, or
    are merely registered-for or ungraded do not count as passed.

    Returns None if the participant has passed every test.
    """
    tests = Test.objects.filter(course=course).order_by("running_number")
    for t in tests:
        # Check if user has any registration for this test with a passing result
        regs = TestRegistration.objects.filter(user_id=user_id, test=t)
        passed_for_test = False
        for reg in regs:
            result = getattr(reg, "result", None)
            if result and result.attended and result.passed is True:
                passed_for_test = True
                break
        if not passed_for_test:
            return t
    return None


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

    Also supports adding walk-in participants and changing a registration's
    test without affecting any scores or pass/fail values.

    GET: Shows form pre-filled with existing results.
    POST action=save_results: Creates or updates TestResult for each registration.
    POST action=add_participant: Adds a walk-in registration.
    POST action=change_test: Changes which test a registration is for.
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

    all_course_tests = list(
        Test.objects.filter(course=course).order_by("running_number")
    )

    # Participants of the course (for walk-in selection)
    participants_qs = CourseUser.objects.filter(
        course=course, is_participant=True
    ).select_related("user").order_by("user__username")

    if request.method == "POST":
        action = request.POST.get("action", "")

        # ---- Handle adding a walk-in participant ----
        if action == "add_participant":
            user_id_str = request.POST.get("add_user_id", "")
            test_id_str = request.POST.get("add_test_id", "")

            if not user_id_str or not test_id_str:
                messages.error(request, "Please select both a participant and a test.")
                return redirect(
                    "courses:record_test_results",
                    slug=slug,
                    test_date_id=test_date_id,
                )

            try:
                from accounts.models import User
                new_user = User.objects.get(id=user_id_str)
            except (User.DoesNotExist, ValueError):
                messages.error(request, "Invalid participant selected.")
                return redirect(
                    "courses:record_test_results",
                    slug=slug,
                    test_date_id=test_date_id,
                )

            try:
                new_test = Test.objects.get(id=test_id_str, course=course)
            except (Test.DoesNotExist, ValueError):
                messages.error(request, "Invalid test selected.")
                return redirect(
                    "courses:record_test_results",
                    slug=slug,
                    test_date_id=test_date_id,
                )

            # Check for duplicate registration
            existing = TestRegistration.objects.filter(
                user=new_user, test=new_test, test_date=test_date
            ).first()
            if existing:
                messages.warning(
                    request,
                    f"{new_user.username} is already registered for "
                    f"{new_test.title} on this date.",
                )
                return redirect(
                    "courses:record_test_results",
                    slug=slug,
                    test_date_id=test_date_id,
                )

            # Create the registration (no result — score and pass/fail empty)
            TestRegistration.objects.create(
                user=new_user, test=new_test, test_date=test_date
            )

            messages.success(
                request,
                f"Registered {new_user.username} for {new_test.title}.",
            )
            return redirect(
                "courses:record_test_results",
                slug=slug,
                test_date_id=test_date_id,
            )

        # ---- Handle changing a registration's test ----
        if action == "change_test":
            reg_id_str = request.POST.get("reg_id", "")
            new_test_id_str = request.POST.get("new_test_id", "")

            if not reg_id_str or not new_test_id_str:
                messages.error(request, "Please select a registration and test.")
                return redirect(
                    "courses:record_test_results",
                    slug=slug,
                    test_date_id=test_date_id,
                )

            try:
                reg = TestRegistration.objects.get(id=reg_id_str, test_date=test_date)
            except (TestRegistration.DoesNotExist, ValueError):
                messages.error(request, "Invalid registration.")
                return redirect(
                    "courses:record_test_results",
                    slug=slug,
                    test_date_id=test_date_id,
                )

            try:
                new_test = Test.objects.get(id=new_test_id_str, course=course)
            except (Test.DoesNotExist, ValueError):
                messages.error(request, "Invalid test selected.")
                return redirect(
                    "courses:record_test_results",
                    slug=slug,
                    test_date_id=test_date_id,
                )

            # Check for duplicate registration on this date
            existing = TestRegistration.objects.filter(
                user=reg.user, test=new_test, test_date=test_date
            ).exclude(id=reg.id).first()
            if existing:
                messages.warning(
                    request,
                    f"{reg.user.username} is already registered for "
                    f"{new_test.title} on this date.",
                )
                return redirect(
                    "courses:record_test_results",
                    slug=slug,
                    test_date_id=test_date_id,
                )

            # Change the test (leave any existing result intact)
            reg.test = new_test
            reg.save(update_fields=["test"])

            messages.success(
                request,
                f"Moved {reg.user.username} to {new_test.title}.",
            )
            return redirect(
                "courses:record_test_results",
                slug=slug,
                test_date_id=test_date_id,
            )

        # ---- Handle saving results (existing behaviour) ----
        if action == "save_results" or action == "":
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
                has_percentage_input = False
                if percentage_str:
                    has_percentage_input = True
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
                has_passed_input = False
                if passed_str == "true":
                    passed = True
                    has_passed_input = True
                elif passed_str == "false":
                    passed = False
                    has_passed_input = True

                # Build defaults dict — only include fields that were actually
                # provided so existing values are not overwritten with None.
                # recorded_by is required for creating new TestResult objects.
                defaults: dict[str, Any] = {
                    "attended": attended,
                    "notes": notes,
                    "recorded_by": request.user,
                }
                if has_percentage_input:
                    defaults["percentage"] = percentage
                if has_passed_input:
                    defaults["passed"] = passed

                parsed.append(
                    (
                        reg,
                        defaults,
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

    # Build next-not-yet-passed test map for each participant (for defaults)
    next_test_map: dict[int, int | None] = {}
    for cu in participants_qs:
        nxt = _get_next_not_yet_passed_test(cu.user_id, course)
        next_test_map[cu.user_id] = nxt.id if nxt else None

    # Build next-not-yet-passed test map for each registered participant
    reg_next_test_map: dict[int, int | None] = {}
    for reg in registrations:
        nxt = _get_next_not_yet_passed_test(reg.user_id, course)
        reg_next_test_map[reg.id] = nxt.id if nxt else None

    return render(
        request,
        "courses/instructor/record_test_results.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "test_date": test_date,
            "registrations": registrations,
            "all_course_tests": all_course_tests,
            "participants_qs": participants_qs,
            "next_test_map": next_test_map,
            "reg_next_test_map": reg_next_test_map,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def student_detail(
    request: HttpRequest, slug: str, user_id: int, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    Read-only detail page for a single student.

    Shows the student's whole history in the course:
    - Headline statistics (matching run overview figures)
    - Course runs they are enrolled in
    - Unit progress (finished and in-progress units)
    - Complete test history with results
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    from accounts.models import User as AccountUser

    # Get the student being viewed
    target_user = get_object_or_404(AccountUser, id=user_id)

    # Verify they are actually a participant of this course
    course_user = CourseUser.objects.filter(
        user=target_user, course=course, is_participant=True
    ).first()
    if course_user is None:
        from django.http import Http404

        raise Http404(f"User {target_user.username} is not a participant of this course.")

    # Get statistics for this participant using ProgressCalculator
    calc = ProgressCalculator(course)
    all_participants = calc.get_instructor_overview()
    participant_stats = None
    for p in all_participants:
        if p.user_id == target_user.id:
            participant_stats = p
            break

    if participant_stats is None:
        from django.http import Http404

        raise Http404(f"No data found for user {target_user.username}.")

    # Get course runs the student is enrolled in (excluding Demo runs)
    class StudentRunInfo:
        """Information about a course run for display."""

        def __init__(
            self,
            title: str,
            start_date: date,
            end_date: date,
            status: str,
            sequence: int,
        ):
            self.title = title
            self.start_date = start_date
            self.end_date = end_date
            self.status = status
            self.sequence = sequence

    enrollments = (
        CourseRunEnrollment.objects.filter(
            user=target_user, course_run__course=course
        )
        .exclude(course_run__status=CourseRun.Status.DEMO)
        .select_related("course_run")
        .order_by("sequence")
    )

    course_runs = [
        StudentRunInfo(
            title=e.course_run.title,
            start_date=e.course_run.start_date,
            end_date=e.course_run.end_date,
            status=e.course_run.status,
            sequence=e.sequence,
        )
        for e in enrollments
    ]

    # Get unit progress - finished and in-progress units
    from courses.models import Unit as CourseUnit

    class UnitInfo:
        """Information about a unit's progress."""

        def __init__(
            self,
            unit_number: int,
            title: str,
            finished_at: datetime | None = None,
        ):
            self.unit_number = unit_number
            self.title = title
            self.finished_at = finished_at  # None means in-progress

    units = CourseUnit.objects.filter(course=course).order_by("running_number")

    all_unit_progress = UnitProgress.objects.filter(
        user=target_user, unit__course=course
    ).select_related("unit")
    progress_lookup: dict[int, UnitProgress] = {
        up.unit_id: up for up in all_unit_progress
    }

    finished_units: list[UnitInfo] = []
    in_progress_units: list[UnitInfo] = []

    for unit in units:
        progress = progress_lookup.get(unit.id)
        if progress is None:
            # No progress record at all - skip (not started)
            continue
        if progress.finished_at is not None:
            finished_units.append(
                UnitInfo(
                    unit_number=unit.running_number,
                    title=unit.title,
                    finished_at=progress.finished_at,
                )
            )
        elif progress.started_at is not None:
            # Started but not finished
            in_progress_units.append(
                UnitInfo(
                    unit_number=unit.running_number,
                    title=unit.title,
                    finished_at=None,
                )
            )
        # else: not started, skip

    # Get test history - all registrations with results
    class TestSitting:
        """One test sitting (registration) for display."""

        def __init__(
            self,
            test_number: int,
            test_title: str,
            test_date: datetime,
            attended: bool | None = None,  # None means no result yet
            percentage: float | None = None,
            passed: bool | None = None,  # None means no result or not graded
            note: str = "",
        ):
            self.test_number = test_number
            self.test_title = test_title
            self.test_date = test_date
            self.attended = attended
            self.percentage = percentage
            self.passed = passed
            self.note = note

    # Get all registrations for this user (excluding Demo runs)
    all_regs = (
        TestRegistration.objects.filter(
            user=target_user, test__course=course
        )
        .exclude(test_date__course_run__status=CourseRun.Status.DEMO)
        .select_related("test", "test_date", "result")
        .order_by("-registered_at")
    )

    test_sittings: list[TestSitting] = []
    for reg in all_regs:
        result = getattr(reg, "result", None)
        if result is None:
            # No result recorded yet
            test_sittings.append(
                TestSitting(
                    test_number=reg.test.running_number,
                    test_title=reg.test.title,
                    test_date=reg.test_date.scheduled_at,
                    attended=None,
                    percentage=None,
                    passed=None,
                    note="",
                )
            )
        else:
            test_sittings.append(
                TestSitting(
                    test_number=reg.test.running_number,
                    test_title=reg.test.title,
                    test_date=reg.test_date.scheduled_at,
                    attended=result.attended,
                    percentage=result.percentage,
                    passed=result.passed,
                    note=result.notes,
                )
            )

    return render(
        request,
        "courses/student_detail.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "participant_overview",
            "target_user": target_user,
            "participant_stats": participant_stats,
            "course_runs": course_runs,
            "finished_units": finished_units,
            "in_progress_units": in_progress_units,
            "test_sittings": test_sittings,
        },
    )
