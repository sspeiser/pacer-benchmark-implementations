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
from django.contrib.messages import ERROR, Message
from django.db.models import Count, Q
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
from .services import (
    ProgressCalculator,
    get_next_unpassed_test,
    get_next_unpassed_test_ids,
)

if TYPE_CHECKING:
    from .context import CourseContext


INSTRUCTOR_ONLY_MESSAGE = "Only instructors can change enrollments."


def _instructor_notice_queued(request: HttpRequest) -> bool:
    """Return True if the instructor-only notice is already queued for display."""
    storage = getattr(request, "_messages", None)
    if storage is None:
        return False
    return Message(ERROR, INSTRUCTOR_ONLY_MESSAGE) in storage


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
    List every run of the course in one sortable, filterable table.

    Defaults to showing every run — every status, every instructor. A status
    filter and a scope (my runs / all runs) narrow the table. Each row offers
    creating test dates for the run and editing it.
    """
    assert ctx is not None

    status_filter = request.GET.get("status", "all")
    scope = request.GET.get("scope", "all")

    course_runs = (
        CourseRun.objects.filter(course=ctx.course)
        .select_related("instructor")
        .annotate(
            num_test_dates=Count("test_dates", distinct=True),
            # The enrolled total counts only genuine participants: staff-role
            # users are excluded, and enrollments made in a Demo run never
            # contribute to any run's count.
            num_enrolled=Count(
                "enrollments",
                filter=Q(enrollments__user__is_staff=False)
                & ~Q(enrollments__course_run__status=CourseRun.Status.DEMO),
                distinct=True,
            ),
        )
    )

    if status_filter in ("active", "completed", "demo"):
        course_runs = course_runs.filter(status=status_filter)
    if scope == "my":
        course_runs = course_runs.filter(instructor=request.user)

    course_runs = course_runs.order_by("-semester", "study_program", "course_level")

    return render(
        request,
        "courses/manage_course_runs.html",
        {
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_courseruns",
            "course_runs": course_runs,
            "status_filter": status_filter,
            "scope": scope,
        },
    )


@login_required
@with_course_context()
def course_run_create(
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse | HttpResponseRedirect:
    """
    Create a new course run through an ordinary in-application form.

    The run's course is fixed by the page's course; the form collects the
    identity attributes, status and scheduling fields. Participants who are
    not instructors can view the page but not the form, and any attempt to
    create a run is refused.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method == "POST":
        if not ctx.is_instructor:
            messages.error(request, INSTRUCTOR_ONLY_MESSAGE)
            return redirect("courses:course_run_create", slug=slug)
        form = CourseRunForm(request.POST, course=course)
        if form.is_valid():
            course_run = form.save(commit=False)
            course_run.course = course
            course_run.save()
            messages.success(request, "Course run created.")
            return redirect("courses:manage_course_runs", slug=slug)
    else:
        form = CourseRunForm(course=course)

    if not ctx.is_instructor and not _instructor_notice_queued(request):
        messages.error(request, INSTRUCTOR_ONLY_MESSAGE)

    return render(
        request,
        "courses/course_run_form.html",
        {
            "form": form,
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_courseruns",
            "heading": "Create course run",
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
    """
    Edit an existing course run through the ordinary in-application form.

    Participants who are not instructors can view the page but not the form,
    and any attempt to edit a run is refused.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if request.method == "POST":
        if not ctx.is_instructor:
            messages.error(request, INSTRUCTOR_ONLY_MESSAGE)
            return redirect(
                "courses:course_run_edit", slug=slug, course_run_id=course_run.id
            )
        form = CourseRunForm(request.POST, instance=course_run, course=course)
        if form.is_valid():
            form.save()
            messages.success(request, "Course run updated.")
            return redirect("courses:manage_course_runs", slug=slug)
    else:
        form = CourseRunForm(
            instance=course_run,
            course=course,
            initial={
                "excluded_weeks": ", ".join(
                    str(week) for week in (course_run.excluded_weeks or [])
                )
            },
        )

    if not ctx.is_instructor and not _instructor_notice_queued(request):
        messages.error(request, INSTRUCTOR_ONLY_MESSAGE)

    return render(
        request,
        "courses/course_run_form.html",
        {
            "form": form,
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_courseruns",
            "heading": "Edit course run",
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
    The run's own test-dates page.

    Lists the run's test dates, offers recording results and exporting
    registrations per date, and embeds the test-date generation form.
    Submitting the form creates the dates and returns here, where the new
    dates then appear.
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
            messages.success(request, "Test dates created.")
            return redirect(
                "courses:course_run_test_dates",
                slug=slug,
                course_run_id=course_run.id,
            )
    else:
        form = CreateTestDatesForm()

    test_dates = (
        TestDate.objects.filter(course_run=course_run)
        .select_related("course_run")
        .prefetch_related("registrations")
        .order_by("scheduled_at")
    )

    return render(
        request,
        "courses/course_run_test_dates.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_courseruns",
            "course_run": course_run,
            "test_dates": test_dates,
            "form": form,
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
    Overview of one course run: the run's own roster with per-participant
    progress figures, plus links onward to the run's schedule, test dates
    and enrollments. Supports CSV export via ?format=csv.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    calc = ProgressCalculator(course)
    participants = calc.get_run_overview(course_run)

    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        filename = f"{course.slug}_run_{course_run.id}_overview.csv"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'

        writer = csv.writer(response)
        writer.writerow([
            "Name",
            "Username",
            "Email",
            "Pace",
            "Course Runs",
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
                p.course_runs,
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
) -> HttpResponse | HttpResponseRedirect:
    """
    Manage who is enrolled in a single course run.

    Enrolls course participants into the run, or removes them from it.
    Participants who are not instructors can view the roster but cannot
    change enrollments; they are told so on the page and any attempt to
    change an enrollment is refused.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if request.method == "POST":
        if not ctx.is_instructor:
            messages.error(request, INSTRUCTOR_ONLY_MESSAGE)
            return redirect(
                "courses:course_run_enrollments",
                slug=slug,
                course_run_id=course_run.id,
            )

        enrollment_id = request.POST.get("enrollment_id")
        target_run_id = request.POST.get("target_run_id")

        if enrollment_id and target_run_id:
            # Move a participant to another run. The move only changes which
            # run the enrollment belongs to; every recorded test result stays
            # attached to the test dates it was recorded on, so the
            # participant's aggregated progress is unchanged by the move.
            enrollment = get_object_or_404(
                CourseRunEnrollment, id=enrollment_id, course_run=course_run
            )
            target_run = get_object_or_404(CourseRun, id=target_run_id, course=course)
            if target_run.id == course_run.id:
                messages.error(request, "Cannot move a participant to the same run.")
            elif CourseRunEnrollment.objects.filter(
                user=enrollment.user, course_run=target_run
            ).exists():
                messages.warning(
                    request,
                    f"{enrollment.user.username} is already enrolled in {target_run.title}.",
                )
            else:
                username = enrollment.user.username
                target_title = target_run.title
                enrollment.delete()
                CourseRunEnrollment.objects.create(
                    user_id=enrollment.user_id, course_run=target_run
                )
                messages.success(request, f"Moved {username} to {target_title}.")
            return redirect(
                "courses:course_run_enrollments",
                slug=slug,
                course_run_id=course_run.id,
            )

        if enrollment_id:
            enrollment = get_object_or_404(
                CourseRunEnrollment, id=enrollment_id, course_run=course_run
            )
            username = enrollment.user.username
            enrollment.delete()
            messages.success(request, f"Removed {username} from {course_run.title}.")
            return redirect(
                "courses:course_run_enrollments",
                slug=slug,
                course_run_id=course_run.id,
            )

        course_user_id = request.POST.get("course_user_id")
        if course_user_id:
            course_user = get_object_or_404(
                CourseUser, id=course_user_id, course=course, is_participant=True
            )
            existing = CourseRunEnrollment.objects.filter(
                user=course_user.user, course_run=course_run
            ).exists()
            if existing:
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
                "courses:course_run_enrollments",
                slug=slug,
                course_run_id=course_run.id,
            )

    enrollments = list(
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .order_by("user__username")
    )
    enrolled_user_ids = [e.user_id for e in enrollments]
    available = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .exclude(user_id__in=enrolled_user_ids)
        .select_related("user")
        .order_by("user__username")
    )

    # Move candidates: every other run of the course the participant is not
    # already enrolled in. A participant who already holds every other run
    # gets no move control at all.
    other_runs = list(
        CourseRun.objects.filter(course=course)
        .exclude(id=course_run.id)
        .order_by("title")
    )
    other_enrollments = CourseRunEnrollment.objects.filter(
        course_run__course=course, user_id__in=enrolled_user_ids
    ).exclude(course_run=course_run)
    enrolled_run_ids_by_user: dict[int, set[int]] = {}
    for enrollment in other_enrollments:
        enrolled_run_ids_by_user.setdefault(enrollment.user_id, set()).add(
            enrollment.course_run_id
        )

    move_candidates: dict[int, list[CourseRun]] = {}
    for enrollment in enrollments:
        held = enrolled_run_ids_by_user.get(enrollment.user_id, set())
        candidates = [run for run in other_runs if run.id not in held]
        if candidates:
            move_candidates[enrollment.id] = candidates

    if not ctx.is_instructor and not _instructor_notice_queued(request):
        messages.error(request, INSTRUCTOR_ONLY_MESSAGE)

    return render(
        request,
        "courses/course_run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "course_run_enrollments",
            "course_run": course_run,
            "enrollments": enrollments,
            "available": available,
            "move_candidates": move_candidates,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def create_test_dates(
    request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None
) -> HttpResponseRedirect:
    """
    Redirect to the run's test-dates page, where the generation form lives.
    """
    assert ctx is not None
    return redirect(
        "courses:course_run_test_dates", slug=slug, course_run_id=course_run_id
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

    GET: Shows the grade grid for the date's registrations plus the
    instructor correction controls: adding a walk-in participant and
    changing which test a registration is for. Both corrections act on
    their own, immediately, and never create or change a score or a
    pass/fail value, and neither is blocked by a registration deadline or
    a past test date.

    POST: One of three actions, distinguished by submitted fields:
    - add_walkin / add_participant: register a walk-in participant
    - change_registration: re-point a registration to another test
    - otherwise: create or update TestResult for each registration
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
        if request.POST.get("add_walkin") is not None or request.POST.get(
            "add_participant"
        ):
            return _add_walk_in(
                request,
                course,
                test_date,
                request.POST.get("add_participant"),
                request.POST.get("add_test"),
            )

        change_registration_id = request.POST.get("change_registration")
        if change_registration_id:
            change_test_id = request.POST.get(
                f"change_test_{change_registration_id}"
            ) or request.POST.get("change_test")
            return _change_registration_test(
                request, course, test_date, change_registration_id, change_test_id
            )

        parsed_results: list[
            tuple[TestRegistration, bool, float | None, bool | None, str]
        ] = []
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
                        f"Score for {student_name} ('{score_str}') is not a valid number; "
                        f"results were not saved."
                    )
                    continue
                if not 0 <= score <= 100:
                    errors.append(
                        f"Score for {student_name} ({score}) must be between 0 and 100; "
                        f"results were not saved."
                    )
                    continue

            passed: bool | None = None
            if passed_str == "true":
                passed = True
            elif passed_str == "false":
                passed = False

            parsed_results.append((reg, attended, score, passed, notes))

        if errors:
            for error in errors:
                messages.error(request, error)
        else:
            for reg, attended, score, passed, notes in parsed_results:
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

            messages.success(request, "Test results saved successfully.")
            return redirect(
                "courses:record_test_results",
                slug=slug,
                test_date_id=test_date_id,
            )

    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .select_related("user")
        .order_by("user__username")
    )
    user_ids = [cu.user_id for cu in participants]
    user_ids.extend(reg.user_id for reg in registrations)
    next_test_by_user = get_next_unpassed_test_ids(course, user_ids)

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
            "participants": participants,
            "next_test_by_user": next_test_by_user,
        },
    )


def _resolve_test_for_user(
    request: HttpRequest,
    course: Course,
    user: User,
    test_id: str | None,
) -> Test | None:
    """
    Resolve the chosen test, falling back to the participant's next
    not-yet-passed test when none was chosen.

    Returns None (after messaging) when no test was chosen and the
    participant has no next not-yet-passed test.
    """
    if test_id:
        return get_object_or_404(Test, id=test_id, course=course)

    next_test = get_next_unpassed_test(course, user)
    if next_test is None:
        messages.error(
            request,
            f"{user.username} has already passed every test; choose a test explicitly.",
        )
        return None
    return next_test


def _add_walk_in(
    request: HttpRequest,
    course: Course,
    test_date: TestDate,
    participant_id: str | None,
    test_id: str | None,
) -> HttpResponseRedirect:
    """
    Register a walk-in participant for a test on this test date.

    A walk-in is registered for the given test of the course, or for the
    participant's next not-yet-passed test when none is chosen. The action
    is refused when the participant is already registered for that test on
    this date. No score or pass/fail value is created or changed.
    """
    if not participant_id:
        messages.error(request, "Choose a participant to add.")
        return redirect(
            "courses:record_test_results", slug=course.slug, test_date_id=test_date.id
        )

    user = get_object_or_404(
        User,
        id=participant_id,
        course_users__course=course,
        course_users__is_participant=True,
    )

    test = _resolve_test_for_user(request, course, user, test_id)
    if test is None:
        return redirect(
            "courses:record_test_results", slug=course.slug, test_date_id=test_date.id
        )

    if TestRegistration.objects.filter(
        user=user, test=test, test_date=test_date
    ).exists():
        messages.warning(
            request,
            f"{user.username} is already registered for {test.title} on this date.",
        )
    else:
        TestRegistration.objects.create(user=user, test=test, test_date=test_date)
        messages.success(request, f"Registered {user.username} for {test.title}.")

    return redirect(
        "courses:record_test_results", slug=course.slug, test_date_id=test_date.id
    )


def _change_registration_test(
    request: HttpRequest,
    course: Course,
    test_date: TestDate,
    registration_id: str,
    test_id: str | None,
) -> HttpResponseRedirect:
    """
    Re-point a registration on this date to another test of the course.

    The registration stays on the same test date; only its test changes.
    The change is refused when the participant is already registered for
    the target test on this date. Any already-recorded score, pass/fail,
    attendance and note on the registration stay intact.
    """
    registration = get_object_or_404(
        TestRegistration, id=registration_id, test_date=test_date
    )
    user = registration.user

    test = _resolve_test_for_user(request, course, user, test_id)
    if test is None:
        return redirect(
            "courses:record_test_results", slug=course.slug, test_date_id=test_date.id
        )

    if test.id == registration.test_id:
        messages.info(
            request,
            f"The registration for {user.username} is already for {test.title}.",
        )
        return redirect(
            "courses:record_test_results", slug=course.slug, test_date_id=test_date.id
        )

    if TestRegistration.objects.filter(
        user=user, test=test, test_date=test_date
    ).exclude(id=registration.id).exists():
        messages.warning(
            request,
            f"{user.username} is already registered for {test.title} on this date.",
        )
        return redirect(
            "courses:record_test_results", slug=course.slug, test_date_id=test_date.id
        )

    registration.test = test
    registration.save()
    messages.success(
        request, f"Moved registration for {user.username} to {test.title}."
    )
    return redirect(
        "courses:record_test_results", slug=course.slug, test_date_id=test_date.id
    )
