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
from django.db.models import Count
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
            num_enrolled=Count("enrollments", distinct=True),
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
    course: Course, user_obj: Any  # User
) -> Test | None:
    """Find the lowest-numbered test with no recorded passing result for a user.

    A passing result requires attended=True AND passed=True on some TestResult
    linked to any registration (across all test dates).
    """
    from courses.models import TestResult

    tests = list(
        Test.objects.filter(course=course).order_by("running_number")
    )
    for test in tests:
        # Check if the user has ANY passing result for this test (across dates)
        has_passed = TestResult.objects.filter(
            test_registration__test=test,
            test_registration__user=user_obj,
            attended=True,
            passed=True,
        ).exists()
        if not has_passed:
            return test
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

    Also supports adding walk-in participants and changing a registration's test.

    GET: Shows form pre-filled with existing results.
    POST: Creates or updates TestResult for each registration.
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

    # Gather context for walk-in / change-test controls
    all_tests = list(Test.objects.filter(course=course).order_by("running_number"))
    participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .select_related("user")
        .order_by("user__username")
    )

    # Which users already have a registration on this date?
    registered_user_ids = {reg.user_id for reg in registrations}

    # Attach next-not-yet-passed test to each registration for template access
    reg_list: list[TestRegistration] = []
    for reg in registrations:
        reg.next_unpassed_test = _get_next_not_yet_passed_test(course, reg.user)
        reg_list.append(reg)

    return render(
        request,
        "courses/instructor/record_test_results.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "test_date": test_date,
            "registrations": reg_list,
            "all_tests": all_tests,
            "participants": participants,
            "registered_user_ids": registered_user_ids,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def add_walk_in(
    request: HttpRequest,
    slug: str,
    test_date_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """Register a walk-in participant for the chosen test on this date."""
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method != "POST":
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run__course=course
    )

    user_id = request.POST.get("walk_in_user_id")
    test_id = request.POST.get("walk_in_test_id")

    if not user_id:
        messages.error(request, "No participant selected.")
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    # Resolve the target test
    from accounts.models import User

    target_user = get_object_or_404(User, id=user_id)
    # Verify participant status
    course_user = CourseUser.objects.filter(
        course=course, user=target_user, is_participant=True
    ).first()
    if not course_user:
        messages.error(
            request,
            f"{target_user.username} is not a participant of this course.",
        )
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    if test_id:
        target_test = get_object_or_404(Test, id=test_id, course=course)
    else:
        # Default to next not-yet-passed test
        default_test = _get_next_not_yet_passed_test(course, target_user)
        if default_test is None:
            messages.error(
                request,
                f"{target_user.username} has passed all tests. "
                "Please select a test explicitly.",
            )
            return redirect(
                "courses:record_test_results", slug=slug, test_date_id=test_date_id
            )
        target_test = default_test

    # Check for duplicate
    existing = TestRegistration.objects.filter(
        user=target_user, test=target_test, test_date=test_date
    ).exists()
    if existing:
        messages.error(
            request,
            f"{target_user.username} is already registered "
            f"for {target_test.title} on this date.",
        )
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    TestRegistration.objects.create(
        user=target_user, test=target_test, test_date=test_date
    )
    messages.success(
        request,
        f"Registered {target_user.username} for {target_test.title} on this date.",
    )
    return redirect(
        "courses:record_test_results", slug=slug, test_date_id=test_date_id
    )


@login_required
@with_course_context(require_instructor=True)
def change_registration_test(
    request: HttpRequest,
    slug: str,
    test_date_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """Change which test a registration is for (same date, different test)."""
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method != "POST":
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run__course=course
    )

    reg_id = request.POST.get("registration_id")
    new_test_id = request.POST.get("new_test_id")

    if not reg_id or not new_test_id:
        messages.error(request, "Missing registration or test.")
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    reg = get_object_or_404(
        TestRegistration, id=reg_id, test_date=test_date, test__course=course
    )
    new_test = get_object_or_404(Test, id=new_test_id, course=course)

    # Don't allow changing to the same test
    if reg.test_id == new_test.id:
        messages.info(request, f"Registration is already for {new_test.title}.")
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    # Check for duplicate (same user + new test + same date)
    existing = TestRegistration.objects.filter(
        user=reg.user, test=new_test, test_date=test_date
    ).exclude(id=reg.id).exists()
    if existing:
        messages.error(
            request,
            f"{reg.user.username} is already registered "
            f"for {new_test.title} on this date.",
        )
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    old_title = reg.test.title
    reg.test = new_test
    reg.save(update_fields=["test"])

    messages.success(
        request,
        f"Moved {reg.user.username}'s registration "
        f"from {old_title} to {new_test.title}.",
    )
    return redirect(
        "courses:record_test_results", slug=slug, test_date_id=test_date_id
    )


@login_required
@with_course_context()
def course_run_overview(
    request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    Instructor overview of participants enrolled in a specific course run.

    Shows the run's title as heading, with instructor and status badge beneath.
    Participant table lists only this run's enrolled participants with their
    unit/test completion figures, test failures, open failures, days since
    last attended, registered ahead mark, and status. Includes a next-test
    summary table below. Supports CSV export via ?format=csv.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    calc = ProgressCalculator(course)
    participants, summary_rows = calc.get_run_overview(course_run)

    # Handle CSV export
    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        filename = f"{course_run.title}_overview.csv"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'

        writer = csv.writer(response)
        writer.writerow([
            "Name",
            "Email",
            "Course runs",
            "Pace",
            "Units Completed",
            "Units Due",
            "Tests Completed",
            "Tests Due",
            "Test failures",
            "Open failures",
            "Days since last attended",
            "Registered ahead",
            "Status",
        ])

        for p in participants:
            writer.writerow([
                p.display_name,
                p.email,
                p.course_run_count,
                p.pace,
                p.units_completed,
                p.units_due,
                p.tests_completed,
                p.tests_due,
                p.total_test_failures,
                p.open_failures if p.open_failures is not None else "N/A",
                p.days_since_last_attended if p.days_since_last_attended is not None else "N/A",
                "Yes" if p.registered_ahead else "No",
                p.status.label,
            ])

        return response

    # Get summary stats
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
            "active_tab": f"run_{course_run_id}_overview",
            "course_run": course_run,
            "participants": participants,
            "summary_rows": summary_rows,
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
    request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    Manage enrollments for a specific course run.

    Shows participants enrolled in this run, with option to enroll new
    participants from the course's participant roster and remove existing ones.
    Also offers move-to-another-run controls.
    Non-instructor participants see the roster but not the controls.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    # Get enrolled participants in this run
    enrollments = CourseRunEnrollment.objects.filter(
        course_run=course_run
    ).select_related("user").order_by("user__username")
    enrolled_user_ids = {e.user_id for e in enrollments}

    # Get course participants NOT yet enrolled in this run
    available_participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .exclude(user_id__in=enrolled_user_ids)
        .select_related("user")
        .order_by("user__username")
    )

    # Build move candidates: for each enrollment, which runs are available?
    all_course_runs = list(
        CourseRun.objects.filter(course=course).exclude(id=course_run_id).order_by("start_date")
    )

    # Pre-compute per-user enrolled run IDs (for filtering move targets)
    user_enrolled_run_ids: dict[int, set[int]] = {}
    for enrollment in enrollments:
        uid = enrollment.user_id
        if uid not in user_enrolled_run_ids:
            # Get ALL runs this user is enrolled in (across the course)
            user_enrolled_run_ids[uid] = set(
                CourseRunEnrollment.objects.filter(
                    user_id=uid, course_run__course=course
                ).values_list("course_run_id", flat=True)
            )

    # Attach move candidates to each enrollment for template access
    enrollment_list: list[CourseRunEnrollment] = []
    for enrollment in enrollments:
        uid = enrollment.user_id
        owned_runs = user_enrolled_run_ids.get(uid, set())
        candidates = [r for r in all_course_runs if r.id not in owned_runs]
        enrollment.move_candidates_attr = candidates
        enrollment_list.append(enrollment)

    return render(
        request,
        "courses/course_run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": f"run_{course_run_id}_enrollments",
            "course_run": course_run,
            "enrollments": enrollment_list,
            "available_participants": available_participants,
        },
    )


@login_required
@with_course_context()
def enroll_participant_in_run(
    request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None
) -> HttpResponseRedirect:
    """
    Enroll a course participant in a specific course run.

    The participant must already be a course participant (CourseUser.is_participant).
    They cannot already be enrolled in this run.
    Only instructors or staff may perform this action.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method != "POST":
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    course_user_id = request.POST.get("course_user_id")
    if not course_user_id:
        messages.error(request, "No participant selected.")
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    course_user = get_object_or_404(
        CourseUser, id=course_user_id, course=course, is_participant=True
    )

    # Check if already enrolled in this run
    existing = CourseRunEnrollment.objects.filter(
        user=course_user.user, course_run=course_run
    ).exists()

    if existing:
        messages.warning(
            request, f"{course_user.user.username} is already enrolled in {course_run.title}."
        )
    else:
        CourseRunEnrollment.objects.create(
            user=course_user.user, course_run=course_run
        )
        messages.success(
            request, f"Enrolled {course_user.user.username} in {course_run.title}."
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
    enrollment_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """
    Remove a participant from a specific course run.

    Only removes the enrollment — the user remains a course participant.
    Only instructors or staff may perform this action.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method != "POST":
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    enrollment = get_object_or_404(
        CourseRunEnrollment, id=enrollment_id, course_run__id=course_run_id, course_run__course=course
    )

    username = enrollment.user.username
    run_title = enrollment.course_run.title
    enrollment.delete()

    messages.success(request, f"Removed {username} from {run_title}.")

    return redirect(
        "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
    )


@login_required
@with_course_context()
def move_participant_to_run(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    enrollment_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """
    Move a participant from one run to another.

    Removes the enrollment from the source run and creates an enrollment
    in the target run. Test results are preserved because they are linked
    by test registration (test + test_date), not by enrollment.
    Only instructors or staff may perform this action.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method != "POST":
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    enrollment = get_object_or_404(
        CourseRunEnrollment,
        id=enrollment_id,
        course_run__id=course_run_id,
        course_run__course=course,
    )

    target_run_id = request.POST.get("target_run_id")
    if not target_run_id:
        messages.error(request, "No target run selected.")
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    target_run = get_object_or_404(CourseRun, id=target_run_id, course=course)

    # Safety check: shouldn't offer the same run, but guard anyway
    if target_run.id == course_run_id:
        messages.error(request, "Cannot move to the same run.")
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    # Check user isn't already enrolled in target run
    already = CourseRunEnrollment.objects.filter(
        user=enrollment.user, course_run=target_run
    ).exists()
    if already:
        messages.error(
            request,
            f"{enrollment.user.username} is already enrolled in {target_run.title}.",
        )
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    username = enrollment.user.username
    target_title = target_run.title

    # Delete old enrollment and create new one
    enrollment.delete()
    CourseRunEnrollment.objects.create(
        user=enrollment.user, course_run=target_run
    )

    messages.success(request, f"Moved {username} to {target_title}.")

    return redirect(
        "courses:course_run_enrollments", slug=slug, course_run_id=target_run_id
    )


@login_required
@with_course_context(require_instructor=True)
def student_detail(
    request: HttpRequest, slug: str, user_id: int, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    Read-only detail page for a single student.

    Shows the student's headline statistics, course run enrollments,
    unit progress, and test history — aggregated across their entire
    history in the course.
    """
    from accounts.models import User

    assert ctx is not None
    course = ctx.course
    assert course is not None

    # Get the student user
    student_user = get_object_or_404(User, id=user_id)

    # Verify they're a participant of this course
    course_user_obj = get_object_or_404(
        CourseUser, user=student_user, course=course, is_participant=True
    )
    pace = course_user_obj.pace or "normal"

    now = timezone.now()

    # ---- Gather all enrollments (non-Demo) for scheduling ----
    all_enrollments = list(
        CourseRunEnrollment.objects.filter(
            user=student_user, course_run__course=course
        )
        .select_related("course_run")
        .order_by("sequence")
    )
    non_demo_runs = [
        e.course_run for e in all_enrollments
        if e.course_run.status != CourseRun.Status.DEMO
    ]
    course_run_count = len(non_demo_runs)

    # ---- Build schedule using student's enrolled runs ----
    calc = ProgressCalculator(course)
    unit_schedule = calc._build_schedule(pace, runs=non_demo_runs)
    test_schedule = calc._build_test_schedule(pace, runs=non_demo_runs)

    # ---- Unit stats ----
    units = list(Unit.objects.filter(course=course).order_by("running_number"))

    student_progress_map: dict[int, UnitProgress] = {
        up.unit_id: up
        for up in UnitProgress.objects.filter(
            user=student_user, unit__course=course
        )
    }

    units_completed = 0
    units_due = 0
    overdue_units = 0

    for unit in units:
        due_date = unit_schedule.get(unit.id)
        progress = student_progress_map.get(unit.id)
        is_finished = progress is not None and progress.finished_at is not None

        if due_date and due_date <= now:
            units_due += 1
            if is_finished:
                units_completed += 1
            else:
                overdue_units += 1

    # ---- Test registrations (all non-Demo) ----
    all_registrations = list(
        TestRegistration.objects.filter(
            test__course=course, user=student_user
        )
        .select_related("result", "test", "test_date__course_run")
    )

    # Filter out Demo-run registrations for stat aggregation
    non_demo_regs = [
        reg for reg in all_registrations
        if reg.test_date is not None
        and getattr(reg.test_date, "course_run", None) is not None
        and reg.test_date.course_run.status != CourseRun.Status.DEMO
    ]

    # Build best result by test running_number
    user_test_map: dict[int, TestRegistration] = {}
    for reg in non_demo_regs:
        test_num = reg.test.running_number
        existing = user_test_map.get(test_num)
        if calc._reg_is_better(reg, existing):
            user_test_map[test_num] = reg

    # ---- Test stats ----
    tests = list(Test.objects.filter(course=course).order_by("running_number"))

    tests_completed = 0
    tests_due = 0
    overdue_tests = 0
    next_test_number: int | None = None
    next_test_title: str | None = None

    for test in tests:
        due_date = test_schedule.get(test.id)
        test_reg: TestRegistration | None = user_test_map.get(test.running_number)

        is_passed = (
            test_reg is not None
            and hasattr(test_reg, "result")
            and test_reg.result is not None
            and test_reg.result.passed is True
        )
        effective_no_outcome = (
            test_reg is None
            or (hasattr(test_reg, "result") and test_reg.result is not None
                and not test_reg.result.attended)
        )

        if due_date and due_date <= now:
            tests_due += 1
            if is_passed:
                tests_completed += 1
            elif effective_no_outcome:
                overdue_tests += 1

        if not is_passed and next_test_number is None:
            next_test_number = test.running_number
            next_test_title = test.title

    # ---- Aggregate metrics ----
    total_test_failures = sum(
        1 for r in non_demo_regs
        if getattr(r, "result", None) is not None
        and r.result.attended and r.result.passed is False
    )

    open_failures: int | None = None
    if next_test_number is not None:
        open_failures = sum(
            1 for r in non_demo_regs
            if r.test.running_number == next_test_number
            and getattr(r, "result", None) is not None
            and r.result.attended and r.result.passed is False
        )

    last_attended_dt = None
    for r in non_demo_regs:
        res = getattr(r, "result", None)
        if (res is not None and res.attended and res.recorded_at
                and (last_attended_dt is None or res.recorded_at > last_attended_dt)):
            last_attended_dt = res.recorded_at

    days_since_last_attended: int | None = None
    if last_attended_dt is not None:
        days_since_last_attended = (now.date() - last_attended_dt.date()).days

    registered_ahead = any(
        r.test_date is not None and r.test_date.scheduled_at > now
        for r in non_demo_regs
    )

    # ---- Overall status ----
    from .services.progress import ParticipantStatus

    if overdue_units >= 4 or overdue_tests >= 2:
        status = ParticipantStatus.RED
    elif overdue_units >= 2 or overdue_tests >= 1:
        status = ParticipantStatus.YELLOW
    else:
        status = ParticipantStatus.GREEN

    # ---- Template data: course runs enrolled in ----
    enrollment_list = all_enrollments  # already loaded above

    # ---- Template data: unit progress ----
    finished_units: list[dict[str, Any]] = []
    in_progress_units: list[dict[str, Any]] = []
    for unit in units:
        progress = student_progress_map.get(unit.id)
        if progress is not None and progress.finished_at is not None:
            finished_units.append({
                "unit": unit,
                "finished_at": progress.finished_at,
            })
        elif progress is not None and progress.started_at is not None:
            in_progress_units.append({
                "unit": unit,
                "started_at": progress.started_at,
            })

    # ---- Template data: test history (ALL registrations, including Demo) ----
    all_test_regs = list(
        TestRegistration.objects.filter(
            test__course=course, user=student_user
        )
        .select_related("result", "test", "test_date")
        .order_by("-test_date__scheduled_at")
    )

    # ---- Compute percentages ----
    units_percentage = (
        round(units_completed / units_due * 100) if units_due > 0 else 0
    )
    tests_percentage = (
        round(tests_completed / tests_due * 100) if tests_due > 0 else 0
    )

    return render(
        request,
        "courses/student_detail.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "student_detail",
            "student_user": student_user,
            "pace": pace,
            "pace_display": course_user_obj.get_pace_display(),
            "status": status,
            "course_run_count": course_run_count,
            "units_completed": units_completed,
            "units_due": units_due,
            "units_percentage": units_percentage,
            "tests_completed": tests_completed,
            "tests_due": tests_due,
            "tests_percentage": tests_percentage,
            "total_test_failures": total_test_failures,
            "open_failures": open_failures,
            "days_since_last_attended": days_since_last_attended,
            "registered_ahead": registered_ahead,
            "next_test_number": next_test_number,
            "next_test_title": next_test_title,
            "enrollment_list": enrollment_list,
            "finished_units": finished_units,
            "in_progress_units": in_progress_units,
            "all_test_regs": all_test_regs,
        },
    )
