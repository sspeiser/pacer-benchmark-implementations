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
                distinct=True,
                filter=~Q(enrollments__course_run__status="demo"),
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
    user_id: int, course: Course
) -> Test | None:
    """
    Get the participant's next not-yet-passed test.

    This is the lowest-numbered test in the course for which the user has
    no recorded passing result (attended=True and passed=True).

    Args:
        user_id: The user's ID
        course: The course

    Returns:
        Test object or None if all tests are passed
    """
    from .models import TestRegistration, TestResult

    # Get all course tests ordered by running_number
    tests = list(
        Test.objects.filter(course=course).order_by("running_number")
    )

    for test in tests:
        # Check if user has a passing result for this test
        # A passing result requires attendance and passed=True
        reg = TestRegistration.objects.filter(
            user_id=user_id, test=test
        ).select_related("result").first()

        is_passed = False
        if reg and hasattr(reg, "result") and reg.result:
            if reg.result.attended and reg.result.passed == True:
                is_passed = True

        if not is_passed:
            return test

    # All tests passed - no next not-yet-passed test
    return None


def _get_course_participants_not_registered(
    course: Course, test_date: TestDate
) -> list[Any]:
    """
    Get participants who are NOT registered for this test date.

    Args:
        course: The course
        test_date: The test date

    Returns:
        List of CourseUser objects (participant role, non-staff)
    """
    from .models import CourseUser, TestRegistration

    # Get user IDs already registered for this test date
    registered_user_ids = set(
        TestRegistration.objects.filter(test_date=test_date).values_list(
            "user_id", flat=True
        )
    )

    # Get all course participants (non-staff)
    participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .exclude(user__is_staff=True)
        .select_related("user")
        .order_by("user__username")
    )

    return [p for p in participants if p.user_id not in registered_user_ids]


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
          Also handles adding walk-in participants and changing registration tests.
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

    # Get all tests for the course (for test selection dropdowns)
    course_tests = list(
        Test.objects.filter(course=course).order_by("running_number")
    )

    if request.method == "POST":
        # Handle adding a walk-in participant
        action = request.POST.get("action")

        if action == "add_participant":
            user_id_str = request.POST.get("add_user_id", "")
            test_id_str = request.POST.get("add_test_id", "")

            if user_id_str:
                from accounts.models import User as AccountUser
                from .models import CourseUser, TestRegistration

                try:
                    new_user = AccountUser.objects.get(id=user_id_str)
                except AccountUser.DoesNotExist:
                    messages.error(request, "Selected participant not found.")
                    return redirect(
                        "courses:record_test_results",
                        slug=slug,
                        test_date_id=test_date_id,
                    )

                # Determine which test to register for
                selected_test: Test | None = None
                if test_id_str:
                    try:
                        selected_test = Test.objects.get(id=test_id_str, course=course)
                    except Test.DoesNotExist:
                        messages.error(request, "Selected test not found.")
                        return redirect(
                            "courses:record_test_results",
                            slug=slug,
                            test_date_id=test_date_id,
                        )
                else:
                    # Default to next not-yet-passed test
                    selected_test = _get_next_not_yet_passed_test(new_user.id, course)

                if selected_test is None:
                    messages.error(
                        request,
                        f"{new_user.username} has passed all tests. "
                        "Please select a specific test to register them for.",
                    )
                    return redirect(
                        "courses:record_test_results",
                        slug=slug,
                        test_date_id=test_date_id,
                    )

                # Check for duplicate registration
                existing = TestRegistration.objects.filter(
                    user=new_user, test=selected_test, test_date=test_date
                ).first()

                if existing:
                    messages.warning(
                        request,
                        f"{new_user.username} is already registered for {selected_test.title} on this date.",
                    )
                    return redirect(
                        "courses:record_test_results",
                        slug=slug,
                        test_date_id=test_date_id,
                    )

                # Create the registration
                TestRegistration.objects.create(
                    user=new_user, test=selected_test, test_date=test_date
                )

                messages.success(
                    request,
                    f"{new_user.username} has been registered for {selected_test.title}.",
                )
                return redirect(
                    "courses:record_test_results",
                    slug=slug,
                    test_date_id=test_date_id,
                )

        elif action == "change_test":
            reg_id_str = request.POST.get("reg_id", "")
            new_test_id_str = request.POST.get("new_test_id", "")

            if reg_id_str and new_test_id_str:
                try:
                    reg = TestRegistration.objects.get(
                        id=reg_id_str, test_date=test_date
                    )
                    new_test = Test.objects.get(id=new_test_id_str, course=course)
                except (TestRegistration.DoesNotExist, Test.DoesNotExist):
                    messages.error(request, "Invalid registration or test.")
                    return redirect(
                        "courses:record_test_results",
                        slug=slug,
                        test_date_id=test_date_id,
                    )

                # Check for duplicate registration
                existing = TestRegistration.objects.filter(
                    user=reg.user, test=new_test, test_date=test_date
                ).exclude(id=reg.id).first()

                if existing:
                    messages.warning(
                        request,
                        f"{reg.user.username} is already registered for {new_test.title} on this date.",
                    )
                    return redirect(
                        "courses:record_test_results",
                        slug=slug,
                        test_date_id=test_date_id,
                    )

                # If changing to the same test, just inform and return
                if reg.test == new_test:
                    messages.info(
                        request,
                        f"{reg.user.username} is already registered for {reg.test.title}.",
                    )
                    return redirect(
                        "courses:record_test_results",
                        slug=slug,
                        test_date_id=test_date_id,
                    )

                # Change the test (keeps all other data intact)
                old_test_title = reg.test.title
                reg.test = new_test
                reg.save()

                messages.success(
                    request,
                    f"{reg.user.username}'s registration has been changed from {old_test_title} to {new_test.title}.",
                )
                return redirect(
                    "courses:record_test_results",
                    slug=slug,
                    test_date_id=test_date_id,
                )

        # Handle saving results (existing behavior)
        if action == "save_results":
            parsed: list[tuple[TestRegistration, dict[str, Any]]] = []
            errors: list[str] = []

            for reg in registrations:
                prefix = f"reg_{reg.id}"
                
                name = reg.user.get_full_name() or reg.user.username

                # Build defaults only from fields that are explicitly provided
                defaults: dict[str, Any] = {}

                # Attended: checkbox (only included if submitted at all)
                attended_raw = request.POST.get(f"{prefix}_attended")
                if attended_raw is not None:
                    defaults["attended"] = True  # Checkbox only sends value when checked

                # Percentage
                percentage_str = request.POST.get(f"{prefix}_percentage", "").strip()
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
                    defaults["percentage"] = percentage

                # Passed
                passed_str = request.POST.get(f"{prefix}_passed", "")
                if passed_str == "true":
                    defaults["passed"] = True
                elif passed_str == "false":
                    defaults["passed"] = False

                # Notes (always included, empty clears notes)
                defaults["notes"] = request.POST.get(f"{prefix}_notes", "").strip()

                # Recorded_by is always updated on save
                defaults["recorded_by"] = request.user

                parsed.append((reg, defaults))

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

    # Pre-compute next-not-yet-passed tests for add form and change-test selects
    from .models import CourseUser

    all_participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .exclude(user__is_staff=True)
        .select_related("user")
        .order_by("user__username")
    )

    # Build lookup: user_id -> next-not-yet-passed test
    next_test_cache: dict[int, Test | None] = {}
    for cu in all_participants:
        if cu.user_id not in next_test_cache:
            next_test_cache[cu.user_id] = _get_next_not_yet_passed_test(
                cu.user_id, course
            )

    # Also compute for registration users
    from .models import TestRegistration as TR

    reg_user_ids = set(r.user_id for r in registrations)
    for uid in reg_user_ids:
        if uid not in next_test_cache:
            next_test_cache[uid] = _get_next_not_yet_passed_test(uid, course)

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
            "all_participants": all_participants,
            "next_test_cache": next_test_cache,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def course_run_overview(
    request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    Overview of a specific course run.

    Shows participants enrolled in this run with their unit/test completion,
    failed tests count, next unit/test, and overall status.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    calc = ProgressCalculator(course)
    participants = calc.get_run_participant_overview(course_run_id)

    # Handle CSV export
    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        filename = f"{course.slug}_courserun_{course_run_id}_overview.csv"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'

        writer = csv.writer(response)
        writer.writerow([
            "Name",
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
        "courses/course_run_overview.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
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
@with_course_context(require_access=True)
def course_run_enrollments(
    request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None
) -> HttpResponse | HttpResponseRedirect:
    """
    Manage enrollments for a specific course run.

    Shows participants enrolled in this run with options to remove them,
    and a form to enroll new participants from the course roster.

    Only instructors (or staff) can modify enrollments; non-instructors
    see the page but cannot use the controls.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if request.method == "POST":
        # Only instructors (or staff) can modify enrollments
        if not ctx.is_instructor:
            messages.error(request, "Only instructors can change enrollments.")
            return redirect(
                "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
            )

        action = request.POST.get("action")

        if action == "enroll":
            # Enroll a participant in this run
            course_user_id = request.POST.get("course_user_id")
            if course_user_id:
                course_user = get_object_or_404(
                    CourseUser, id=course_user_id, course=course, is_participant=True
                )
                # Check if already enrolled in this run
                existing = CourseRunEnrollment.objects.filter(
                    user=course_user.user, course_run=course_run
                ).first()
                if not existing:
                    # Find the next sequence number for this user
                    max_seq = (
                        CourseRunEnrollment.objects.filter(user=course_user.user)
                        .values_list("sequence", flat=True)
                        .order_by("-sequence")
                        .first()
                    )
                    new_seq = (max_seq + 1) if max_seq is not None else 1

                    CourseRunEnrollment.objects.create(
                        user=course_user.user,
                        course_run=course_run,
                        sequence=new_seq,
                    )
                    messages.success(
                        request,
                        f"Enrolled {course_user.user.username} in {course_run.title}.",
                    )
                else:
                    messages.info(
                        request,
                        f"{course_user.user.username} is already enrolled in {course_run.title}.",
                    )

        elif action == "remove":
            # Remove a participant from this run
            enrollment_id = request.POST.get("enrollment_id")
            if enrollment_id:
                enrollment = get_object_or_404(
                    CourseRunEnrollment, id=enrollment_id, course_run=course_run
                )
                username = enrollment.user.username
                enrollment.delete()
                messages.success(
                    request,
                    f"Removed {username} from {course_run.title}.",
                )

        elif action == "move":
            # Move a participant to another run
            enrollment_id = request.POST.get("enrollment_id")
            target_run_id = request.POST.get("target_run_id")
            if enrollment_id and target_run_id:
                enrollment = get_object_or_404(
                    CourseRunEnrollment, id=enrollment_id, course_run=course_run
                )
                target_run = get_object_or_404(
                    CourseRun, id=target_run_id, course=course
                )
                # Check if already enrolled in target run
                existing = CourseRunEnrollment.objects.filter(
                    user=enrollment.user, course_run=target_run
                ).first()
                if not existing:
                    username = enrollment.user.username
                    enrollment.delete()
                    new_seq = (
                        CourseRunEnrollment.objects.filter(user=enrollment.user)
                        .values_list("sequence", flat=True)
                        .order_by("-sequence")
                        .first()
                    )
                    seq = (new_seq + 1) if new_seq is not None else 1
                    CourseRunEnrollment.objects.create(
                        user=enrollment.user,
                        course_run=target_run,
                        sequence=seq,
                    )
                    messages.success(
                        request,
                        f"Moved {username} to {target_run.title}.",
                    )
                else:
                    messages.info(
                        request,
                        f"{enrollment.user.username} is already enrolled in {target_run.title}.",
                    )

        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    # GET request - show current enrollments (exclude staff)
    enrolled_users_qs = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .exclude(user__is_staff=True)
        .select_related("user")
        .order_by("user__username")
    )

    # Get all course participants not already enrolled in this run
    enrolled_user_ids = set(e.user_id for e in enrolled_users_qs)
    available_participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .exclude(user_id__in=enrolled_user_ids)
        .select_related("user")
        .order_by("user__username")
    )

    # Get all other runs for move targets (exclude demo runs, and current run)
    other_runs = list(
        CourseRun.objects.filter(course=course)
        .exclude(id=course_run_id)
        .exclude(status="demo")
        .order_by("-semester", "study_program", "course_level")
    )

    # Build combined enrollment rows with move targets for each participant
    from collections import namedtuple

    EnrollmentRow = namedtuple(
        "EnrollmentRow", ["enrollment", "move_targets"]
    )
    enrollment_rows = []
    for enrollment in enrolled_users_qs:
        user_run_ids = set(
            CourseRunEnrollment.objects.filter(user=enrollment.user)
            .values_list("course_run_id", flat=True)
        )
        available = [r for r in other_runs if r.id not in user_run_ids]
        enrollment_rows.append(EnrollmentRow(enrollment, available))

    return render(
        request,
        "courses/course_run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_run": course_run,
            "enrollment_rows": enrollment_rows,
            "available_participants": available_participants,
        },
    )
