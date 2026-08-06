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
from django.utils import timezone

from accounts.models import User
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
    request: HttpRequest,
    slug: str,
    course_user_id: int,
    ctx: CourseContext | None = None,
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
    request: HttpRequest,
    slug: str,
    course_user_id: int,
    ctx: CourseContext | None = None,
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
                "enrollments__user",
                distinct=True,
                filter=~Q(enrollments__user__is_staff=True),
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
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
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
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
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
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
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

    test_date = get_object_or_404(TestDate, id=test_date_id, course_run__course=course)

    # Get all registrations for this test date
    registrations = (
        TestRegistration.objects.filter(test_date=test_date)
        .select_related("user", "test", "test_date")
        .order_by("user__username")
    )

    # Get all user IDs to fetch their past registrations
    user_ids = [reg.user_id for reg in registrations]

    # Fetch all past registrations for all users in a single query to avoid N+1
    past_registrations_qs = (
        TestRegistration.objects.filter(
            user_id__in=user_ids,
            test__course=course,
            test_date__scheduled_at__lt=test_date.scheduled_at,
        )
        .select_related("test", "test_date", "result")
        .order_by("user_id", "test_date__scheduled_at")
    )

    # Group past registrations by user_id
    past_registrations_by_user: dict[int, list[TestRegistration]] = {}
    for past_reg in past_registrations_qs:
        if past_reg.user_id not in past_registrations_by_user:
            past_registrations_by_user[past_reg.user_id] = []
        past_registrations_by_user[past_reg.user_id].append(past_reg)

    # Create CSV response
    response = HttpResponse(content_type="text/csv")
    filename = (
        f"test_date_{test_date.scheduled_at.strftime('%Y%m%d_%H%M')}_registrations.csv"
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'

    writer = csv.writer(response)

    # Write header
    writer.writerow(
        [
            "User ID",
            "Username",
            "Email",
            "First Name",
            "Last Name",
            "Test Date",
            "Test Number",
            "Test Title",
            "History (JSON)",
        ]
    )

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

        writer.writerow(
            [
                user.id,
                user.username,
                user.email,
                user.first_name,
                user.last_name,
                test_date.scheduled_at.strftime("%Y-%m-%d %H:%M"),
                reg.test.running_number,
                reg.test.title,
                history_json,
            ]
        )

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
        writer.writerow(
            [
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
            ]
        )

        for p in participants:
            writer.writerow(
                [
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
                ]
            )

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
    non_excluded_weeks = [
        w for w in range(1, weeks_per_run + 1) if w not in excluded_weeks_set
    ]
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
                    logical_week = min(
                        math.ceil((i + 1) * weeks_per_unit), total_actual_weeks
                    )
                else:
                    # Sprint/Normal: use floor
                    logical_week = min(
                        math.floor(i * weeks_per_unit) + 1, total_actual_weeks
                    )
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

    columns = [
        "Sprint",
        "Normal 1",
        "Normal 2",
        "Marathon 1",
        "Marathon 2",
        "Marathon 3",
    ]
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


def _get_next_not_passed_test(course: Course, user_id: int) -> Test | None:
    """
    Find the next not-yet-passed test for a participant.

    A passing result is one where the participant attended and was graded
    as having passed (passed=True). Tests that were failed, missed,
    or are merely registered-for or ungraded do NOT count as passed.

    Args:
        course: The course to look in
        user_id: ID of the user to check

    Returns:
        The Test object for the next not-yet-passed test, or None if they
        have passed all tests.
    """
    # Get all tests ordered by running_number
    tests = list(Test.objects.filter(course=course).order_by("running_number"))

    for test in tests:
        # Check if this test has a passing result
        registrations = TestRegistration.objects.filter(
            user_id=user_id, test=test
        ).select_related("result")

        is_passed = False
        for reg in registrations:
            # A passing result requires attended=True and passed is truthy (True)
            if (
                hasattr(reg, "result")
                and reg.result
                and reg.result.attended
                and reg.result.passed
            ):
                is_passed = True
                break

        if not is_passed:
            return test

    return None


def _build_next_not_passed_test_map(
    course: Course,
    test_date: TestDate,
    participant_ids: list[int],
) -> dict[int, int | None]:
    """
    Build a mapping from user_id to their next not-yet-passed test id.

    Optimized to avoid N+1 queries by batch-loading registrations and results.

    Args:
        course: The course
        test_date: The current test date (for context, not used directly)
        participant_ids: List of participant user IDs

    Returns:
        Dict mapping user_id -> test_id or None
    """
    if not participant_ids:
        return {}

    # Get all tests
    tests = list(Test.objects.filter(course=course).order_by("running_number"))

    # Batch load all registrations and results for these participants
    all_registrations = TestRegistration.objects.filter(
        user_id__in=participant_ids,
        test__course=course,
    ).select_related("result", "test")

    # Build lookup: {user_id: {test_id: registration}}
    reg_lookup: dict[int, dict[int, TestRegistration]] = {}
    for reg in all_registrations:
        if reg.user_id not in reg_lookup:
            reg_lookup[reg.user_id] = {}
        # Keep the most recent registration per test
        existing = reg_lookup[reg.user_id].get(reg.test_id)
        if existing is None or (
            reg.test_date
            and existing.test_date
            and reg.test_date.scheduled_at > existing.test_date.scheduled_at
        ):
            reg_lookup[reg.user_id][reg.test_id] = reg

    # For each participant, find their first non-passed test
    result: dict[int, int | None] = {}

    for user_id in participant_ids:
        user_regs = reg_lookup.get(user_id, {})
        found_passed_all = True  # Assume passed all until proven otherwise

        for test in tests:
            # Check if this test has a passing result for this user
            test_reg: TestRegistration | None = user_regs.get(test.id)
            # A passing result requires attended=True and passed is truthy (True)
            is_passed = bool(
                test_reg
                and hasattr(test_reg, "result")
                and test_reg.result
                and test_reg.result.attended
                and test_reg.result.passed
            )

            if not is_passed:
                result[user_id] = test.id
                found_passed_all = False
                break

        if found_passed_all:
            result[user_id] = None

    return result


def _handle_add_walk_in(
    request: HttpRequest,
    course: Course,
    test_date: TestDate,
    registrations: Any,  # QuerySet of existing registrations
    course_tests: Any,  # QuerySet of course tests
) -> HttpResponseRedirect:
    """
    Handle adding a walk-in participant to a test date.

    Creates a new TestRegistration for the selected user and test.
    Does NOT alter any existing grades or results.

    Args:
        request: The HTTP request containing user_id and test_id
        course: The course being managed
        test_date: The test date to register for
        registrations: Existing registrations (for duplicate check)
        course_tests: All tests in the course

    Returns:
        Redirect back to the record results page
    """
    user_id = request.POST.get("walk_in_user_id")
    test_id = request.POST.get("walk_in_test_id")

    if not user_id or not test_id:
        messages.error(request, "Please select both a participant and a test.")
        return redirect(
            "courses:record_test_results",
            slug=course.slug,
            test_date_id=test_date.id,
        )

    try:
        user = get_object_or_404(User, id=user_id)
        test = get_object_or_404(Test, id=test_id, course=course)
    except User.DoesNotExist:
        messages.error(request, "Selected participant not found.")
        return redirect(
            "courses:record_test_results",
            slug=course.slug,
            test_date_id=test_date.id,
        )

    # Check if user is a course participant
    is_participant = CourseUser.objects.filter(
        user=user, course=course, is_participant=True
    ).exists()

    if not is_participant:
        messages.error(
            request,
            f"{user.username} is not enrolled as a participant in this course.",
        )
        return redirect(
            "courses:record_test_results",
            slug=course.slug,
            test_date_id=test_date.id,
        )

    # Check for duplicate registration
    already_registered = TestRegistration.objects.filter(
        user=user, test=test, test_date=test_date
    ).exists()

    if already_registered:
        messages.warning(
            request,
            f"{user.username} is already registered for {test.title} on this date.",
        )
        return redirect(
            "courses:record_test_results",
            slug=course.slug,
            test_date_id=test_date.id,
        )

    # Create the registration
    TestRegistration.objects.create(user=user, test=test, test_date=test_date)

    messages.success(
        request,
        f"{user.username} has been registered for {test.title}.",
    )

    return redirect(
        "courses:record_test_results",
        slug=course.slug,
        test_date_id=test_date.id,
    )


def _handle_change_test(
    request: HttpRequest,
    course: Course,
    test_date: TestDate,
    registrations: Any,  # QuerySet of existing registrations
    course_tests: Any,  # QuerySet of course tests
) -> HttpResponseRedirect:
    """
    Handle changing a registration's test.

    Updates the test for a specific registration while keeping all other
    data (result, attendance, notes) intact.

    Args:
        request: The HTTP request containing registration_id and new_test_id
        course: The course being managed
        test_date: The test date
        registrations: Existing registrations
        course_tests: All tests in the course

    Returns:
        Redirect back to the record results page
    """
    reg_id = request.POST.get("change_registration_id")
    new_test_id = request.POST.get("change_test_id")

    if not reg_id or not new_test_id:
        messages.error(request, "Please select a registration and a test.")
        return redirect(
            "courses:record_test_results",
            slug=course.slug,
            test_date_id=test_date.id,
        )

    try:
        registration = get_object_or_404(
            TestRegistration, id=reg_id, test_date=test_date
        )
        new_test = get_object_or_404(Test, id=new_test_id, course=course)
    except TestRegistration.DoesNotExist:
        messages.error(request, "Registration not found.")
        return redirect(
            "courses:record_test_results",
            slug=course.slug,
            test_date_id=test_date.id,
        )

    # Check for duplicate (same user on same date but different test)
    already_exists = (
        TestRegistration.objects.filter(
            user=registration.user, test=new_test, test_date=test_date
        )
        .exclude(id=registration.id)
        .exists()
    )

    if already_exists:
        messages.warning(
            request,
            f"{registration.user.username} is already registered for "
            f"{new_test.title} on this date.",
        )
        return redirect(
            "courses:record_test_results",
            slug=course.slug,
            test_date_id=test_date.id,
        )

    old_test_title = registration.test.title
    # Change the test - result and other data stay intact
    registration.test = new_test
    registration.save(update_fields=["test"])

    messages.success(
        request,
        f"{registration.user.username}'s registration has been changed from "
        f"{old_test_title} to {new_test.title}.",
    )

    return redirect(
        "courses:record_test_results",
        slug=course.slug,
        test_date_id=test_date.id,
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

    GET: Shows form pre-filled with existing results.
    POST: Creates or updates TestResult for each registration, adds walk-ins,
          or changes a registration's test.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    test_date = get_object_or_404(TestDate, id=test_date_id, course_run__course=course)

    registrations = (
        TestRegistration.objects.filter(test_date=test_date)
        .select_related("user", "test", "result")
        .order_by("user__last_name", "user__first_name", "user__username")
    )

    # All course participants (for walk-in select)
    course_participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .select_related("user")
        .order_by("user__last_name", "user__first_name", "user__username")
    )

    # All tests for this course (for test selects)
    course_tests = Test.objects.filter(course=course).order_by("running_number")

    if request.method == "POST":
        action = request.POST.get("action", "save")

        if action == "add":
            # Add a walk-in participant
            return _handle_add_walk_in(
                request, course, test_date, registrations, course_tests
            )

        elif action == "change_test":
            # Change a registration's test
            return _handle_change_test(
                request, course, test_date, registrations, course_tests
            )

        else:
            # Save results (default)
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

    # Build participant -> next not-yet-passed test mapping for the adds and changes
    participant_ids = [cu.user_id for cu in course_participants]
    next_test_map = _build_next_not_passed_test_map(course, test_date, participant_ids)

    return render(
        request,
        "courses/instructor/record_test_results.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "test_date": test_date,
            "registrations": registrations,
            "course_participants": course_participants,
            "course_tests": course_tests,
            "next_test_map": next_test_map,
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
    Overview page for a specific course run.

    Shows participants enrolled in this run with their progress data,
    unit/test completion figures (aggregated across ALL runs),
    next unit/test, failed count, and status.
    Excludes staff users. Test results aggregated across non-demo runs.
    Supports CSV export via ?format=csv.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    calc = ProgressCalculator(course)

    # Get participants enrolled in THIS run only — exclude staff users
    run_enrollments = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .exclude(user__is_staff=True)
        .order_by("user__last_name", "user__first_name", "user__username")
    )

    participant_ids = [e.user_id for e in run_enrollments]

    course_runs_count_map: dict[int, int] = {}

    if not participant_ids:
        results: list[Any] = []
    else:
        units_list = list(Unit.objects.filter(course=course).order_by("running_number"))
        tests_list = list(Test.objects.filter(course=course).order_by("running_number"))

        # Get pace levels for these participants
        course_users_list = CourseUser.objects.filter(
            course=course, user_id__in=participant_ids, is_participant=True
        )
        pace_by_user: dict[int, str] = {cu.user_id: cu.pace for cu in course_users_list}

        # Count total non-demo runs each participant is enrolled in
        non_demo_runs = CourseRun.objects.filter(course=course).exclude(
            status=CourseRun.Status.DEMO
        )
        non_demo_run_ids = set(non_demo_runs.values_list("id", flat=True))
        enrollment_counts_qs = (
            CourseRunEnrollment.objects.filter(
                user_id__in=participant_ids, course_run_id__in=non_demo_run_ids
            )
            .values("user_id")
            .annotate(cnt=Count("id"))
        )
        course_runs_count_map = {
            row["user_id"]: row["cnt"] for row in enrollment_counts_qs
        }

        # Batch load all unit progress
        all_progress = UnitProgress.objects.filter(
            unit__course=course, user_id__in=participant_ids
        )
        progress_lookup: dict[tuple[int, int], UnitProgress] = {
            (p.user_id, p.unit_id): p for p in all_progress
        }

        # Batch load all test registrations with results — across ALL runs
        # but only from non-demo course runs (exclude demo-run results)
        all_registrations = TestRegistration.objects.filter(
            test__course=course,
            user_id__in=participant_ids,
            test_date__course_run_id__in=non_demo_run_ids,
        ).select_related("result", "test", "test_date")

        # Build lookup: {user_id: {test_id: best registration}}
        registration_lookup: dict[int, dict[int, TestRegistration]] = {}
        for reg in all_registrations:
            if reg.user_id not in registration_lookup:
                registration_lookup[reg.user_id] = {}
            existing = registration_lookup[reg.user_id].get(reg.test_id)
            if existing is None or (
                reg.test_date
                and existing.test_date
                and reg.test_date.scheduled_at > existing.test_date.scheduled_at
            ):
                registration_lookup[reg.user_id][reg.test_id] = reg

        schedule_cache: dict[tuple[str, tuple[int, ...]], dict[int, datetime]] = {}
        test_schedule_cache: dict[tuple[str, tuple[int, ...]], dict[int, datetime]] = {}
        now = timezone.now()

        results = []

        for enrollment in run_enrollments:
            user = enrollment.user
            pace = pace_by_user.get(user.id, "normal")
            runs = [course_run]
            run_ids = tuple(r.id for r in runs)
            cache_key = (pace, run_ids)

            if cache_key not in schedule_cache:
                schedule_cache[cache_key] = calc._build_schedule(pace, runs=runs)
                test_schedule_cache[cache_key] = calc._build_test_schedule(
                    pace, runs=runs
                )

            unit_schedule = schedule_cache[cache_key]
            test_sched = test_schedule_cache[cache_key]

            # Calculate unit stats
            units_completed = 0
            units_due = 0
            overdue_units = 0
            next_unit_number: int | None = None
            next_unit_title: str | None = None

            for unit in units_list:
                due_date = unit_schedule.get(unit.id)
                progress = progress_lookup.get((user.id, unit.id))
                is_finished = progress and progress.finished_at

                if due_date and due_date <= now:
                    units_due += 1
                    if is_finished:
                        units_completed += 1
                    else:
                        overdue_units += 1

                if not is_finished and next_unit_number is None:
                    next_unit_number = unit.running_number
                    next_unit_title = unit.title

            # Calculate test stats — using cross-run aggregated registrations
            tests_completed = 0
            tests_due = 0
            tests_failed = 0
            overdue_tests = 0
            next_test_number: int | None = None
            next_test_title: str | None = None

            user_registrations = registration_lookup.get(user.id, {})

            for test_obj in tests_list:
                due_date = test_sched.get(test_obj.id)
                reg = user_registrations.get(test_obj.id)

                # Passed means attended AND graded as passed (explicit True, not None)
                is_passed = (
                    reg
                    and hasattr(reg, "result")
                    and reg.result
                    and reg.result.attended
                    and reg.result.passed == True
                )

                # Failed means attended AND graded as failed (explicit False).
                # Absence is NOT failure. Ungraded is NOT failure.
                is_failed = (
                    reg
                    and hasattr(reg, "result")
                    and reg.result
                    and reg.result.attended
                    and reg.result.passed == False
                )

                if is_failed:
                    tests_failed += 1

                if due_date and due_date <= now:
                    tests_due += 1
                    if is_passed:
                        tests_completed += 1
                    elif not reg:
                        overdue_tests += 1

                if not is_passed and next_test_number is None:
                    next_test_number = test_obj.running_number
                    next_test_title = test_obj.title

            from .services import ParticipantOverviewRow, ParticipantStatus

            if overdue_units >= 4 or overdue_tests >= 2:
                stat = ParticipantStatus.RED
            elif overdue_units >= 2 or overdue_tests >= 1:
                stat = ParticipantStatus.YELLOW
            else:
                stat = ParticipantStatus.GREEN

            results.append(
                ParticipantOverviewRow(
                    user_id=user.id,
                    username=user.username,
                    first_name=user.first_name,
                    last_name=user.last_name,
                    email=user.email,
                    pace=pace,
                    earliest_course_run=course_run.title,
                    units_completed=units_completed,
                    units_due=units_due,
                    tests_completed=tests_completed,
                    tests_due=tests_due,
                    tests_failed=tests_failed,
                    next_unit_number=next_unit_number,
                    next_unit_title=next_unit_title,
                    next_test_number=next_test_number,
                    next_test_title=next_test_title,
                    overdue_units=overdue_units,
                    overdue_tests=overdue_tests,
                    status=stat,
                )
            )

    # Handle CSV export
    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        filename = f"{course_run.title}_overview.csv"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'

        writer = csv.writer(response)
        writer.writerow(
            [
                "Name",
                "Course runs",
                "Username",
                "Email",
                "Pace",
                "Course Run",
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
            ]
        )

        for p in results:
            writer.writerow(
                [
                    p.display_name,
                    course_runs_count_map.get(p.user_id, 0),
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
                ]
            )

        return response

    total = len(results)
    green_count = sum(1 for p in results if p.status.name == "GREEN")
    yellow_count = sum(1 for p in results if p.status.name == "YELLOW")
    red_count = sum(1 for p in results if p.status.name == "RED")

    return render(
        request,
        "courses/course_run_overview.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_run": course_run,
            "participants": results,
            "stats": {
                "total": total,
                "green": green_count,
                "yellow": yellow_count,
                "red": red_count,
            },
            "course_runs_count_map": course_runs_count_map,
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
    Manage enrollments for a specific course run.

    Shows participants enrolled in this run. Allows enrolling new participants
    (who are course participants but not yet in this run), removing existing ones,
    and moving participants to another run.

    Non-instructor participants can see the roster but not the controls.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    can_modify_enrollments = ctx.is_instructor  # True for instructors and staff

    course_run = get_object_or_404(
        CourseRun.objects.prefetch_related("enrollments__user"),
        id=course_run_id,
        course=course,
    )

    # Handle POST: enroll, remove, or move — only allowed for instructors/staff
    if request.method == "POST":
        if not can_modify_enrollments:
            messages.error(request, "Only instructors can change enrollments.")
            return redirect(
                "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
            )

        # Remove participant from run
        remove_id = request.POST.get("remove_enrollment_id")
        if remove_id:
            enrollment = get_object_or_404(
                CourseRunEnrollment, id=remove_id, course_run=course_run
            )
            username = enrollment.user.username
            enrollment.delete()
            messages.success(request, f"Removed {username} from {course_run.title}.")
            return redirect(
                "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
            )

        # Move participant to another run
        target_run_id = request.POST.get("target_run_id")
        enrollment_id = request.POST.get("move_enrollment_id")
        if target_run_id and enrollment_id:
            enrollment = get_object_or_404(
                CourseRunEnrollment, id=enrollment_id, course_run=course_run
            )
            target_run = get_object_or_404(CourseRun, id=target_run_id, course=course)
            # Remove from current run and enroll in target run
            enrollment.delete()
            CourseRunEnrollment.objects.create(
                user=enrollment.user,
                course_run=target_run,
            )
            messages.success(
                request,
                f"Moved {enrollment.user.username} to {target_run.title}.",
            )
            return redirect(
                "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
            )

        # Enroll participant in run
        course_user_id = request.POST.get("course_user_id")
        if course_user_id:
            course_user = get_object_or_404(
                CourseUser,
                id=course_user_id,
                course=course,
                is_participant=True,
            )
            # Check not already enrolled in this run
            already_enrolled = CourseRunEnrollment.objects.filter(
                user=course_user.user, course_run=course_run
            ).exists()

            if not already_enrolled:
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

    # GET: show enrollments page
    enrolled_qs = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .order_by("user__last_name", "user__first_name", "user__username")
    )
    all_participants = CourseUser.objects.filter(
        course=course, is_participant=True
    ).exclude(user__in=enrolled_qs.values_list("user_id", flat=True))

    # Collect all other runs of this course
    other_runs = list(CourseRun.objects.filter(course=course).exclude(id=course_run.id))

    # Build move targets for each enrolled user: runs they are NOT already in (excluding current run)
    user_enrolled_run_ids: dict[int, set[int]] = {}
    for enrollment in enrolled_qs:
        uid = enrollment.user_id
        if uid not in user_enrolled_run_ids:
            # Gather all run ids this user is enrolled in across the course
            all_run_ids = set(
                CourseRunEnrollment.objects.filter(
                    user_id=uid, course_run__course=course
                ).values_list("course_run_id", flat=True)
            )
            user_enrolled_run_ids[uid] = all_run_ids

    # Map enrollment_id -> list of valid move target runs
    move_targets: dict[int, list[CourseRun]] = {}
    for enrollment in enrolled_qs:
        uid = enrollment.user_id
        enrolled_ids = user_enrolled_run_ids.get(uid, set())
        targets = [
            r for r in other_runs if r.id not in enrolled_ids and r.id != course_run.id
        ]
        move_targets[enrollment.id] = targets

    return render(
        request,
        "courses/course_run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_run": course_run,
            "enrolled": enrolled_qs,
            "available_participants": all_participants,
            "other_runs": other_runs,
            "move_targets": move_targets,
        },
    )
