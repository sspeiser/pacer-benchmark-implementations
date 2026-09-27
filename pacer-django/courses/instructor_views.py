"""
Instructor-specific views for course management.

Views that mutate runs or enrollments require the instructor role,
enforced by @with_course_context(require_instructor=True) or by an
explicit ctx.is_instructor check. The read-only run pages (overview,
schedule, test dates, enrollments) are open to anyone with course
access, with the mutating controls hidden for non-instructors.

The ctx object provides:
- ctx.course: The course being managed
- ctx.is_instructor: Whether the user may act on this course
- ctx.is_staff, ctx.is_superuser: Global permissions
"""

from __future__ import annotations

import csv
import json
import math
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import TYPE_CHECKING

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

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
from .services import ProgressCalculator, next_not_passed_test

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
    Course-run list.

    Shows every run of the course in one table. The status filter and the
    scope (my runs / all runs) narrow it; by default everything is shown.
    Sorted by semester (newest first), then study program, then course level.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    status_filter = request.GET.get("status", "all")
    scope = request.GET.get("scope", "all")

    # Enrolled counts exclude staff-role users and enrollments made in a
    # Demo run, so neither contributes to the run's progression figures.
    course_runs = (
        CourseRun.objects.filter(course=course)
        .select_related("instructor")
        .annotate(
            num_test_dates=Count("test_dates", distinct=True),
            num_enrolled=Count(
                "enrollments",
                distinct=True,
                filter=Q(
                    enrollments__user__is_staff=False,
                    enrollments__user__is_superuser=False,
                    enrollments__course_run__status__in=[
                        CourseRun.Status.ACTIVE,
                        CourseRun.Status.COMPLETED,
                    ],
                ),
            ),
        )
    )

    valid_statuses = dict(CourseRun.Status.choices)
    if status_filter in valid_statuses:
        course_runs = course_runs.filter(status=status_filter)

    if scope == "my":
        course_runs = course_runs.filter(instructor=request.user)

    course_runs = course_runs.order_by(
        "-semester", "study_program", "course_level", "id"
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
        },
    )


@login_required
@with_course_context()
def create_course_run(
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse | HttpResponseRedirect:
    """
    Create a new course run for the course.

    Only instructors (or staff) may create a run; anyone else sees the
    page without the form and is told why.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method == "POST" and not ctx.is_instructor:
        return redirect("courses:create_course_run", slug=slug)

    form = CourseRunForm(request.POST or None, course=course)
    if request.method == "POST" and form.is_valid():
        course_run = form.save(commit=False)
        course_run.course = course
        course_run.save()
        messages.success(request, "Course run created.")
        return redirect("courses:manage_course_runs", slug=slug)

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
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponse | HttpResponseRedirect:
    """
    Edit the identity and scheduling of an existing course run.

    Only instructors (or staff) may edit a run; anyone else sees the
    page without the form and is told why.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if request.method == "POST" and not ctx.is_instructor:
        return redirect("courses:edit_course_run", slug=slug, course_run_id=course_run_id)

    form = CourseRunForm(request.POST or None, instance=course_run, course=course)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Course run updated.")
        return redirect("courses:manage_course_runs", slug=slug)

    return render(
        request,
        "courses/course_run_form.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "form": form,
            "course_run": course_run,
            "heading": "Edit course run",
        },
    )


@login_required
@with_course_context()
def course_run_test_dates(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponse:
    """
    A run's test dates: their list, per-date actions (record results,
    export registrations) and the action to generate new test dates.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)
    test_dates = (
        TestDate.objects.filter(course_run=course_run)
        .annotate(num_registrations=Count("registrations"))
        .order_by("scheduled_at")
    )

    return render(
        request,
        "courses/course_run_test_dates.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "active_run_id": course_run.id,
            "course_run": course_run,
            "test_dates": test_dates,
        },
    )


@login_required
@with_course_context()
def course_run_overview(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponse:
    """
    A run's participant overview.

    Lists exactly the participants enrolled in this run — not all
    participants of the course — with the same per-participant figures
    the course-wide overview showed, computed against this run.

    Supports CSV export via ?format=csv query parameter.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    calc = ProgressCalculator(course)
    participants = calc.get_instructor_overview(course_run=course_run)

    # Next-test summary: for each test of the course, how many of this
    # run's participants have it up next and, of those, how many are on
    # a second-or-later try (at least one failed sitting of it). Every
    # test is listed, including ones nobody has next.
    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    next_test_summary: list[dict[str, object]] = []
    for test in tests:
        up_next = [p for p in participants if p.next_test_id == test.id]
        next_test_summary.append(
            {
                "test": test,
                "up_next": len(up_next),
                "second_or_later": sum(1 for p in up_next if p.open_failures),
            }
        )

    # Handle CSV export
    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        filename = f"{course.slug}_courserun_{course_run.id}_participants.csv"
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
            "Test failures",
            "Open failures",
            "Days since last attended",
            "Registered ahead",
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
                p.total_failed_sittings,
                "" if p.open_failures is None else p.open_failures,
                (
                    ""
                    if p.days_since_last_attended is None
                    else p.days_since_last_attended
                ),
                "yes" if p.registered_ahead else "",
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
            "active_tab": "manage_course_runs",
            "active_run_id": course_run.id,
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
@with_course_context()
def course_run_enrollments(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponse:
    """
    A run's enrollments: the participants enrolled in this run, plus the
    controls to enroll a course participant not yet in this run and to
    remove one who is.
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
    enrolled_user_ids = [e.user_id for e in enrollments]

    available_participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .exclude(user_id__in=enrolled_user_ids)
        .select_related("user")
        .order_by("user__username")
    )

    # Move-to-another-run candidates per enrollment: the course's runs the
    # participant is not already enrolled in (never the run they hold).
    all_runs = list(
        CourseRun.objects.filter(course=course).order_by("start_date", "id")
    )
    user_enrolled_run_ids: dict[int, set[int]] = {}
    for e in CourseRunEnrollment.objects.filter(user_id__in=enrolled_user_ids):
        user_enrolled_run_ids.setdefault(e.user_id, set()).add(e.course_run_id)
    move_options: dict[int, list[CourseRun]] = {}
    for e in enrollments:
        enrolled = user_enrolled_run_ids.get(e.user_id, set())
        move_options[e.id] = [r for r in all_runs if r.id not in enrolled]

    return render(
        request,
        "courses/course_run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "active_run_id": course_run.id,
            "course_run": course_run,
            "enrollments": enrollments,
            "available_participants": available_participants,
            "move_options": move_options,
        },
    )


@login_required
@with_course_context()
def enroll_in_run(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """
    Enroll a course participant into a run (if not already enrolled).

    Only instructors (or staff) may change enrollments; anyone else is
    refused and sent back to the enrollments page, which explains why.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if not ctx.is_instructor:
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    if request.method != "POST":
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    course_user = get_object_or_404(
        CourseUser,
        id=request.POST.get("course_user_id"),
        course=course,
        is_participant=True,
    )

    username = course_user.user.username
    _enrollment, created = CourseRunEnrollment.objects.get_or_create(
        user=course_user.user, course_run=course_run
    )
    if created:
        messages.success(request, f"Enrolled {username} in {course_run.title}.")
    else:
        messages.info(request, f"{username} is already enrolled in {course_run.title}.")

    return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)


@login_required
@with_course_context()
def remove_from_run(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    enrollment_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """
    Remove a participant from a run.

    Only instructors (or staff) may change enrollments; anyone else is
    refused and sent back to the enrollments page, which explains why.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if not ctx.is_instructor:
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    if request.method != "POST":
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)
    enrollment = get_object_or_404(
        CourseRunEnrollment, id=enrollment_id, course_run=course_run
    )

    username = enrollment.user.username
    enrollment.delete()
    messages.success(request, f"Removed {username} from {course_run.title}.")

    return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)


@login_required
@with_course_context()
def move_to_run(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    enrollment_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """
    Move a participant from this run to another run of the same course.

    Leaves every previously recorded test result intact — results belong
    to the user and the course, not to the run — so the participant's
    progress reads the same after the move.

    Only instructors (or staff) may change enrollments; anyone else is
    refused and sent back to the enrollments page, which explains why.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if not ctx.is_instructor:
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    if request.method != "POST":
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)
    enrollment = get_object_or_404(
        CourseRunEnrollment, id=enrollment_id, course_run=course_run
    )

    target_run = get_object_or_404(
        CourseRun, id=request.POST.get("target_run_id"), course=course
    )

    username = enrollment.user.username

    # Never move into a run the participant already holds, nor back to the
    # same run — a participant is never enrolled in the same run twice.
    already_enrolled = CourseRunEnrollment.objects.filter(
        user=enrollment.user, course_run=target_run
    ).exists()
    if target_run.id == course_run.id or already_enrolled:
        messages.error(request, f"{username} is already enrolled in {target_run.title}.")
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    enrollment.delete()
    CourseRunEnrollment.objects.create(
        user=enrollment.user, course_run=target_run, sequence=1
    )
    messages.success(request, f"Moved {username} to {target_run.title}.")

    return redirect(
        "courses:course_run_enrollments", slug=slug, course_run_id=target_run.id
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

    if request.method == "POST":
        form = CreateTestDatesForm(request.POST)
        if form.is_valid():
            course_run = get_object_or_404(
                CourseRun, id=course_run_id, course=ctx.course
            )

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
                "courses:course_run_test_dates", slug=slug, course_run_id=course_run_id
            )
    else:
        form = CreateTestDatesForm()

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=ctx.course)

    return render(
        request,
        "courses/create_test_dates.html",
        {
            "form": form,
            "course": ctx.course,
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
                history_entry["percentage"] = (
                    float(past_reg.result.percentage)
                    if past_reg.result.percentage is not None
                    else None
                )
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


@login_required
@with_course_context(require_instructor=True)
def participant_detail(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    username: str,
    ctx: CourseContext | None = None,
) -> HttpResponse:
    """
    Read-only detail page for one participant.

    Shows the same headline figures as the run overview the page was
    linked from (computed against that run), plus the participant's
    whole history in the course: the runs they are enrolled in, their
    finished and in-progress units, and every test registration with
    its recorded result. It presents information only — it offers no
    control that changes the participant's data.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)
    user = get_object_or_404(get_user_model(), username=username)

    # The same row the run overview this page was linked from shows.
    calc = ProgressCalculator(course)
    stats = next(
        (
            p
            for p in calc.get_instructor_overview(course_run=course_run)
            if p.username == username
        ),
        None,
    )
    if stats is None:
        raise Http404

    enrollments = (
        CourseRunEnrollment.objects.filter(user=user, course_run__course=course)
        .select_related("course_run")
        .order_by("sequence", "course_run__start_date")
    )

    unit_progress = (
        UnitProgress.objects.filter(user=user, unit__course=course)
        .select_related("unit")
        .order_by("unit__running_number")
    )
    finished_units = [p for p in unit_progress if p.finished_at is not None]
    in_progress_units = [
        p for p in unit_progress if p.finished_at is None and p.started_at is not None
    ]

    sittings = (
        TestRegistration.objects.filter(user=user, test__course=course)
        .select_related("test", "test_date", "result")
        .order_by("test__running_number", "test_date__scheduled_at")
    )

    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    next_test = next((t for t in tests if t.id == stats.next_test_id), None)

    pace_display = dict(CourseUser.PaceLevel.choices).get(stats.pace, stats.pace)

    return render(
        request,
        "courses/participant_detail.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "active_run_id": course_run.id,
            "course_run": course_run,
            "participant": user,
            "stats": stats,
            "pace_display": pace_display,
            "enrollments": enrollments,
            "finished_units": finished_units,
            "in_progress_units": in_progress_units,
            "sittings": sittings,
            "next_test": next_test,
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
            "active_run_id": course_run.id,
            "weeks": weeks,
            "columns": columns,
            "course_run": course_run,
        },
    )


@login_required
@require_POST
@with_course_context(require_instructor=True)
def add_walkin(
    request: HttpRequest,
    slug: str,
    test_date_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """
    Register a walk-in on a test date.

    Registers a course participant who showed up on this test date but
    was not registered for the chosen test there. The new registration
    has no result yet — no score, no pass/fail, attendance unrecorded.

    Available regardless of the registration deadline or the date having
    passed. Refuses to create a second registration for the same test on
    the same date.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run__course=course
    )
    back = redirect(
        "courses:record_test_results", slug=slug, test_date_id=test_date.id
    )

    course_user = get_object_or_404(
        CourseUser,
        id=request.POST.get("participant_id"),
        course=course,
        is_participant=True,
    )
    user = course_user.user

    test_id = (request.POST.get("test_id") or "").strip()
    test: Test | None
    if test_id:
        test = get_object_or_404(Test, id=test_id, course=course)
    else:
        test = next_not_passed_test(course, user)

    if test is None:
        messages.error(
            request,
            f"{user.username} has no not-yet-passed test; choose a test "
            "to register them for.",
        )
        return back

    if TestRegistration.objects.filter(
        user=user, test=test, test_date=test_date
    ).exists():
        messages.error(
            request,
            f"{user.username} is already registered for {test.title} "
            "on this date.",
        )
        return back

    TestRegistration.objects.create(user=user, test=test, test_date=test_date)
    messages.success(request, f"Registered {user.username} for {test.title}.")
    return back


def _apply_test_change(
    request: HttpRequest,
    *,
    slug: str,
    course: Course,
    test_date: TestDate,
    registration_id: int,
) -> HttpResponseRedirect:
    """
    Move a registration on a test date to another test of the course.

    The registration stays on the same test date; only the test it is
    for changes. Any already-recorded result (attendance, score,
    pass/fail, note) stays intact with the registration — nothing here
    creates or changes a score or pass/fail.

    Refuses to move the registration into one the participant already
    holds on this date.
    """
    registration = get_object_or_404(
        TestRegistration, id=registration_id, test_date=test_date
    )
    username = registration.user.username
    back = redirect(
        "courses:record_test_results", slug=slug, test_date_id=test_date.id
    )

    target_id = (
        request.POST.get(f"reg_{registration.id}_change_test") or ""
    ).strip()
    target: Test | None
    if target_id:
        target = get_object_or_404(Test, id=target_id, course=course)
    else:
        target = next_not_passed_test(course, registration.user)

    if target is None:
        messages.error(
            request,
            f"{username} has no not-yet-passed test; choose a test to "
            "move the registration to.",
        )
        return back

    duplicate = (
        TestRegistration.objects.filter(
            user=registration.user, test=target, test_date=test_date
        )
        .exclude(id=registration.id)
        .exists()
    )
    if duplicate:
        messages.error(
            request,
            f"{username} is already registered for {target.title} "
            "on this date.",
        )
        return back

    registration.test = target
    registration.save(update_fields=["test"])
    messages.success(request, f"Moved {username}'s registration to {target.title}.")
    return back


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

    GET: Shows form pre-filled with existing results, the control to
        register a walk-in, and a change-test control per registration.
    POST with action=change_test_<id>: Moves that registration to another
        test of the course (defaulting to the participant's next
        not-yet-passed test) without saving any grades.
    POST otherwise: Creates or updates TestResult for each registration.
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

    # Attendance is authoritative, so a record marked not attended is
    # reported as "not taken" whatever pass/fail value it carries.
    # Surface those rows for review - a result recorded without attendance
    # is a data-quality signal, not something to repair silently.
    results_needing_review = [
        reg
        for reg in registrations
        if hasattr(reg, "result")
        and reg.result is not None
        and not reg.result.attended
        and reg.result.passed is not None
    ]

    if request.method == "POST":
        action = request.POST.get("action") or ""
        if action.startswith("change_test_"):
            return _apply_test_change(
                request,
                slug=slug,
                course=course,
                test_date=test_date,
                registration_id=int(action.rsplit("_", 1)[1]),
            )

        rejected: list[str] = []
        for reg in registrations:
            prefix = f"reg_{reg.id}"
            attended = request.POST.get(f"{prefix}_attended") == "on"
            score_str = request.POST.get(f"{prefix}_percentage", "").strip()
            passed_str = request.POST.get(f"{prefix}_passed", "")
            notes = request.POST.get(f"{prefix}_notes", "").strip()

            display_name = reg.user.get_full_name() or reg.user.username
            percentage: Decimal | None
            if score_str:
                try:
                    value: Decimal | None = Decimal(score_str)
                except (InvalidOperation, ValueError):
                    value = None
                if value is None:
                    rejected.append(
                        f"Score for {display_name}: '{score_str}' is not a valid "
                        "number and was not saved."
                    )
                    continue
                if not (Decimal(0) <= value <= Decimal(100)):
                    rejected.append(
                        f"Score for {display_name}: {value} is outside the "
                        "allowed 0-100 range and was not saved."
                    )
                    continue
                percentage = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            else:
                percentage = None

            passed: bool | None = None
            if passed_str == "true":
                passed = True
            elif passed_str == "false":
                passed = False

            TestResult.objects.update_or_create(
                test_registration=reg,
                defaults={
                    "attended": attended,
                    "percentage": percentage,
                    "passed": passed,
                    "notes": notes,
                    "recorded_by": request.user,
                },
            )

        for message in rejected:
            messages.error(request, message)
        if not rejected:
            messages.success(request, "Test results saved successfully.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    # Corrections available on the page: the course's participants and
    # tests, with each participant's next not-yet-passed test as the
    # default test for adding and for changing a registration.
    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .select_related("user")
        .order_by("user__username")
    )
    default_tests = [
        next_not_passed_test(course, reg.user) for reg in registrations
    ]
    # Keyed by the add form's participant option values (CourseUser ids).
    add_participant_defaults: dict[int, int] = {}
    for course_user in participants:
        nxt = next_not_passed_test(course, course_user.user)
        if nxt is not None:
            add_participant_defaults[course_user.id] = nxt.id

    return render(
        request,
        "courses/instructor/record_test_results.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "test_date": test_date,
            "registrations": registrations,
            "results_needing_review": results_needing_review,
            "tests": tests,
            "participants": participants,
            "rows": list(zip(registrations, default_tests, strict=True)),
            "add_participant_defaults": add_participant_defaults,
        },
    )
