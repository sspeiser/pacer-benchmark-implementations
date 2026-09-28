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

import contextlib
import csv
import json
import math
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Prefetch, Q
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
from .services import ProgressCalculator

if TYPE_CHECKING:
    from accounts.models import User
    from .context import CourseContext


def _next_not_yet_passed_test(course: Course, user: "User") -> Test | None:
    """
    Find the next not-yet-passed test for a user in a course.

    The lowest-numbered test for which the user has no recorded passing result.
    A passing result requires attendance AND being graded as having passed.

    Returns:
        The Test object if found, None if all tests are passed or no tests exist.
    """
    tests = list(Test.objects.filter(course=course).order_by("running_number"))

    for test in tests:
        # Check if user has a passing result for this test
        registrations = TestRegistration.objects.filter(
            test=test, user=user
        ).select_related("result")

        is_passed = False
        for reg in registrations:
            if hasattr(reg, "result") and reg.result:
                # A test is passed only if attended AND graded as passed
                if reg.result.attended and reg.result.passed is True:
                    is_passed = True
                    break

        if not is_passed:
            return test

    return None


@login_required
@with_course_context(require_instructor=True)
def instructor_dashboard(
    request: HttpRequest, slug: str, ctx: CourseContext | None = None, **kwargs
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
            **{k: v for k, v in kwargs.items() if k != 'ctx'},
        },
    )


@login_required
@with_course_context(require_instructor=True)
def manage_access_requests(request: HttpRequest, slug: str, ctx: CourseContext | None = None, **kwargs) -> HttpResponse:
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
            "instructor_active_runs": kwargs.get("instructor_active_runs", []),
        },
    )


@login_required
@with_course_context(require_instructor=True)
def approve_access_request(
    request: HttpRequest, slug: str, request_id: int, ctx: CourseContext | None = None, **kwargs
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
    request: HttpRequest, slug: str, request_id: int, ctx: CourseContext | None = None, **kwargs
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
def manage_participants(request: HttpRequest, slug: str, ctx: CourseContext | None = None, **kwargs) -> HttpResponse:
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
            "instructor_active_runs": kwargs.get("instructor_active_runs", []),
        },
    )


@login_required
@with_course_context(require_instructor=True)
def remove_participant(
    request: HttpRequest, slug: str, course_user_id: int, ctx: CourseContext | None = None, **kwargs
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
    request: HttpRequest, slug: str, course_user_id: int, ctx: CourseContext | None = None, **kwargs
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
def manage_course_runs(request: HttpRequest, slug: str, ctx: CourseContext | None = None, **kwargs) -> HttpResponse:
    """
    View and manage course runs.

    Lists all course runs in a sortable, filterable table. Supports:
    - Status filter (Active, Completed, Demo, All)
    - Scope filter (My runs, All runs)
    - Sorting by semester desc, study program asc, course level asc
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    # Base queryset: all runs for this course
    # Excludes staff users from enrollment count (Requirement 6)
    course_runs = (
        CourseRun.objects.filter(course=course)
        .annotate(num_test_dates=Count("test_dates"))
        .annotate(num_enrollments=Count(
            "enrollments",
            filter=~Q(enrollments__user__is_staff=True)
        ))
        .select_related("instructor")
    )

    # Apply status filter if provided
    status_filter = request.GET.get("status", "all")
    if status_filter and status_filter != "all":
        course_runs = course_runs.filter(status=status_filter)

    # Apply scope filter: "my" shows only runs assigned to current user
    scope = request.GET.get("scope", "all")
    if scope == "my":
        course_runs = course_runs.filter(instructor=request.user)

    # Sort by semester descending (nulls last), study program ascending, course level ascending
    from django.db.models import Case, When, Value, CharField

    course_runs = course_runs.annotate(
        sort_semester=Case(
            When(semester__isnull=True, then=Value("9999")),
            default="semester",
            output_field=CharField(max_length=10),
        )
    ).order_by("-sort_semester", "study_program", "course_level")

    context = {
        "course": course,
        "ctx": ctx,
        "active_tab": "manage_course_runs",
        "course_runs": course_runs,
        "status_filter": status_filter,
        "scope": scope,
        "status_choices": [
            ("all", "All"),
            ("active", "Active"),
            ("completed", "Completed"),
            ("demo", "Demo"),
        ],
        "instructor_active_runs": kwargs.get("instructor_active_runs", []),
    }

    return render(
        request,
        "courses/manage_course_runs.html",
        context,
    )


@login_required
@with_course_context(require_instructor=True)
def create_course_run(request: HttpRequest, slug: str, ctx: CourseContext | None = None, **kwargs) -> HttpResponse | HttpResponseRedirect:
    """
    Create a new course run.

    GET: Show empty form.
    POST: Validate and create the run.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method == "POST":
        form = CourseRunForm(request.POST, course=course)
        if form.is_valid():
            run = form.save()
            messages.success(request, "Course run created.")
            return redirect("courses:manage_course_runs", slug=slug)
    else:
        form = CourseRunForm(course=course)

    return render(
        request,
        "courses/create_course_run.html",
        {
            "form": form,
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "instructor_active_runs": kwargs.get("instructor_active_runs", []),
        },
    )


@login_required
@with_course_context(require_instructor=True)
def edit_course_run(request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None, **kwargs) -> HttpResponse | HttpResponseRedirect:
    """
    Edit an existing course run.

    GET: Show form pre-filled with current data.
    POST: Validate and update the run.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if request.method == "POST":
        form = CourseRunForm(request.POST, instance=run, course=course)
        if form.is_valid():
            form.save()
            messages.success(request, "Course run updated.")
            return redirect("courses:manage_course_runs", slug=slug)
    else:
        form = CourseRunForm(instance=run, course=course)

    return render(
        request,
        "courses/edit_course_run.html",
        {
            "form": form,
            "course_run": run,
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "instructor_active_runs": kwargs.get("instructor_active_runs", []),
        },
    )


@login_required
@with_course_context(require_instructor=True)
def create_test_dates(request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None, **kwargs) -> HttpResponse | HttpResponseRedirect:
    """
    Generate test dates for a course run.

    Handles form submission to bulk-create test dates with regular intervals.
    """
    assert ctx is not None
    course_run = get_object_or_404(CourseRun, id=course_run_id, course=ctx.course)

    if request.method == "POST":
        form = CreateTestDatesForm(request.POST)
        if form.is_valid():
            course_run.generate_test_dates(
                first_date=form.cleaned_data["first_date"],
                first_time=form.cleaned_data["first_time"],
                interval_weeks=form.cleaned_data["interval"],
                number_of_tests=form.cleaned_data["number_of_tests"],
            )
            return redirect("courses:course_run_test_dates", slug=slug, course_run_id=course_run_id)
    else:
        form = CreateTestDatesForm()

    return render(
        request,
        "courses/create_test_dates.html",
        {
            "form": form,
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_run": course_run,
            "instructor_active_runs": kwargs.get("instructor_active_runs", []),
        },
    )


@login_required
@with_course_context(require_instructor=True)
def course_run_test_dates(request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None, **kwargs) -> HttpResponse:
    """
    View test dates for a specific course run.

    Shows all test dates for the run with their registrations and actions
    (record results, export CSV). This is the per-run test-dates page that
    replaces the old course-wide approach.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)
    test_dates = (
        TestDate.objects.filter(course_run=course_run)
        .prefetch_related(
            Prefetch(
                "registrations",
                queryset=TestRegistration.objects.select_related("user", "test", "result"),
            )
        )
        .order_by("scheduled_at")
    )

    return render(
        request,
        "courses/course_run_test_dates.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_run": course_run,
            "test_dates": test_dates,
            "instructor_active_runs": kwargs.get("instructor_active_runs", []),
        },
    )


@login_required
@with_course_context(require_instructor=True)
def export_test_date_registrations(
    request: HttpRequest, slug: str, test_date_id: int, ctx: CourseContext | None = None, **kwargs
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
def participant_overview(request: HttpRequest, slug: str, ctx: CourseContext | None = None, **kwargs) -> HttpResponse:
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
            "instructor_active_runs": kwargs.get("instructor_active_runs", []),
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
def course_run_schedule(request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None, **kwargs) -> HttpResponse:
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
            "instructor_active_runs": kwargs.get("instructor_active_runs", []),
        },
    )


@login_required
@with_course_context(require_instructor=True)
def record_test_results(
    request: HttpRequest,
    slug: str,
    test_date_id: int,
    ctx: CourseContext | None = None,
    **kwargs,
) -> HttpResponse | HttpResponseRedirect:
    """
    Record or edit test results for all registrations on a test date.

    GET: Shows form pre-filled with existing results.
    POST: Creates or updates TestResult for each registration.
    Score is entered as percentage (0-100, may be fractional).
    Also supports adding walk-in participants and changing test assignments.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run__course=course
    )

    # Get all registrations for this test date
    def _get_registrations():
        return (
            TestRegistration.objects.filter(test_date=test_date)
            .select_related("user", "test", "result")
            .order_by("user__last_name", "user__first_name", "user__username")
        )

    registrations = _get_registrations()

    # Get all course tests for dropdowns
    course_tests = list(Test.objects.filter(course=course).order_by("running_number"))

    # Get all course participants who are not yet registered for this test date
    def _get_available_participants():
        registered_user_ids = set(r.user_id for r in registrations)
        return (
            CourseUser.objects.filter(course=course, is_participant=True)
            .exclude(user_id__in=registered_user_ids)
            .select_related("user")
            .order_by("user__last_name", "user__first_name", "user__username")
        )

    available_participants = _get_available_participants()

    # Build next-not-yet-passed lookup for all participants
    def _build_next_test_lookup(user_ids):
        lookup = {}
        from accounts.models import User as UserModel
        for uid in user_ids:
            try:
                user = UserModel.objects.get(id=uid)
                lookup[uid] = _next_not_yet_passed_test(course, user)
            except UserModel.DoesNotExist:
                lookup[uid] = None
        return lookup

    all_participant_ids = list(
        CourseUser.objects.filter(course=course, is_participant=True)
        .values_list("user_id", flat=True)
    )
    next_test_lookup = _build_next_test_lookup(all_participant_ids)

    if request.method == "POST":
        # Handle walk-in addition (from separate form)
        add_username = request.POST.get("add_participant_username", "")
        add_test_id = request.POST.get("add_participant_test_id", "")

        if add_username and "add_participant" in request.POST:
            from accounts.models import User as UserModel
            try:
                new_user = UserModel.objects.get(username=add_username)
            except UserModel.DoesNotExist:
                messages.error(request, f"{add_username} not found.")
                registrations = _get_registrations()
                available_participants = _get_available_participants()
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
                        "available_participants": available_participants,
                        "next_test_lookup": next_test_lookup,
                        "instructor_active_runs": kwargs.get(
                            "instructor_active_runs", []
                        ),
                    },
                )

            # Determine which test to register for
            chosen_test: Test | None = None
            if add_test_id:
                try:
                    chosen_test = get_object_or_404(
                        Test, id=int(add_test_id), course=course
                    )
                except (ValueError, TypeError):
                    pass

            if chosen_test is None:
                # Default to next not-yet-passed test
                chosen_test = next_test_lookup.get(new_user.id)
                if chosen_test is None:
                    messages.error(
                        request,
                        f"{new_user.username} has passed all tests. Please choose a test explicitly.",
                    )
                    registrations = _get_registrations()
                    available_participants = _get_available_participants()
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
                            "available_participants": available_participants,
                            "next_test_lookup": next_test_lookup,
                            "instructor_active_runs": kwargs.get(
                                "instructor_active_runs", []
                            ),
                        },
                    )

            # Check for duplicate registration (same user + test + date)
            if TestRegistration.objects.filter(
                user=new_user, test=chosen_test, test_date=test_date
            ).exists():
                messages.error(
                    request,
                    f"{new_user.username} is already registered for {chosen_test.title} on this date.",
                )
            else:
                TestRegistration.objects.create(
                    user=new_user, test=chosen_test, test_date=test_date
                )
                messages.success(
                    request,
                    f"{new_user.username} registered for {chosen_test.title}.",
                )

            # Re-fetch after potential changes
            registrations = _get_registrations()
            available_participants = _get_available_participants()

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
                    "available_participants": available_participants,
                    "next_test_lookup": next_test_lookup,
                    "instructor_active_runs": kwargs.get(
                        "instructor_active_runs", []
                    ),
                },
            )

        # Handle change test for existing registrations
        any_changes = False
        for reg in registrations:
            if f"change_test{reg.id}" in request.POST:
                new_test_id = request.POST.get(f"reg_{reg.id}_change_test", "")
                if new_test_id:
                    try:
                        new_test = Test.objects.get(id=int(new_test_id), course=course)
                    except (Test.DoesNotExist, ValueError):
                        messages.error(
                            request,
                            f"Invalid test selected for {reg.user.username}.",
                        )
                        continue

                    # Check for duplicate registration (same user + new test + date)
                    if TestRegistration.objects.filter(
                        user=reg.user, test=new_test, test_date=test_date
                    ).exclude(id=reg.id).exists():
                        messages.error(
                            request,
                            f"{reg.user.username} is already registered for {new_test.title} on this date.",
                        )
                    else:
                        reg.test = new_test
                        reg.save()
                        messages.success(
                            request,
                            f"{reg.user.username}'s registration moved to {new_test.title}.",
                        )
                        any_changes = True

        # Handle grade saving (only when Save button is clicked)
        if "save_results" in request.POST:
            errors: list[str] = []

            for reg in registrations:
                prefix = f"reg_{reg.id}"
                attended = request.POST.get(f"{prefix}_attended") == "on"
                percentage_str = request.POST.get(
                    f"{prefix}_percentage", ""
                ).strip()
                passed_str = request.POST.get(f"{prefix}_passed", "")
                notes = request.POST.get(f"{prefix}_notes", "").strip()

                percentage: Decimal | None = None
                if percentage_str:
                    try:
                        percentage = Decimal(percentage_str)
                    except InvalidOperation:
                        errors.append(
                            f"Invalid percentage for {reg.user.get_full_name() or reg.user.username}: '{percentage_str}'"
                        )
                        continue

                    # Validate range 0-100
                    if percentage < 0 or percentage > 100:
                        errors.append(
                            f"Percentage must be between 0 and 100 for "
                            f"{reg.user.get_full_name() or reg.user.username} (got {percentage})."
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
                        "percentage": percentage,
                        "passed": passed,
                        "notes": notes,
                        "recorded_by": request.user,
                    },
                )

            if errors:
                for error in errors:
                    messages.error(request, error)
                registrations = _get_registrations()
                available_participants = _get_available_participants()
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
                        "available_participants": available_participants,
                        "next_test_lookup": next_test_lookup,
                        "instructor_active_runs": kwargs.get(
                            "instructor_active_runs", []
                        ),
                    },
                )

            messages.success(request, "Test results saved successfully.")
            return redirect(
                "courses:record_test_results",
                slug=slug,
                test_date_id=test_date_id,
            )

        # Re-render after add participant or change test
        registrations = _get_registrations()
        available_participants = _get_available_participants()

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
            "available_participants": available_participants,
            "next_test_lookup": next_test_lookup,
            "instructor_active_runs": kwargs.get("instructor_active_runs", []),
        },
    )


@login_required
@with_course_context(require_instructor=True)
def course_run_overview(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
    **kwargs,
) -> HttpResponse:
    """
    Overview of a specific course run.

    Shows exactly the participants enrolled in that run — not all participants
    of the underlying course. Each participant is shown with their
    unit-completion and test-completion figures, failed tests count, next unit,
    next test, and overall Status badge.

    Supports CSV export via ?format=csv query parameter.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    from .services import ProgressCalculator, ParticipantOverviewRow, ParticipantStatus

    # Get participants enrolled in this specific run, EXCLUDING staff (Requirement 6)
    enrollments = CourseRunEnrollment.objects.filter(
        course_run=course_run
    ).exclude(user__is_staff=True).select_related("user")

    # Build participant overview data scoped to this run
    calc = ProgressCalculator(course)

    # We need to compute per-participant stats for users enrolled in THIS run only
    participants = _get_run_participants_overview(calc, enrollments, course)

    # Handle CSV export
    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        filename = f"{course.slug}_run_{course_run_id}_overview.csv"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'

        writer = csv.writer(response)
        writer.writerow([
            "Name",
            "Email",
            "Units Completed",
            "Units Due",
            "Units %",
            "Tests Completed",
            "Tests Due",
            "Tests %",
            "Failed",
            "Next Unit",
            "Next Test",
            "Status",
        ])

        for p in participants:
            writer.writerow([
                p.display_name,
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
            "instructor_active_runs": kwargs.get("instructor_active_runs", []),
        },
    )


def _get_run_participants_overview(
    calc: ProgressCalculator,
    enrollments,
    course,
) -> list[ParticipantOverviewRow]:
    """
    Get overview data for participants enrolled in a specific run.

    This scopes the participant data to only users enrolled in this run,
    but still computes progress across their full enrollment(s).
    """
    from django.utils import timezone

    user_ids = [e.user_id for e in enrollments]
    if not user_ids:
        return []

    # Get all units and tests
    units = list(Unit.objects.filter(course=course).order_by("running_number"))
    tests = list(Test.objects.filter(course=course).order_by("running_number"))

    # Get pace levels for users
    course_users = CourseUser.objects.filter(
        course=course, user_id__in=user_ids, is_participant=True
    )
    pace_by_user = {cu.user_id: cu.pace for cu in course_users}

    # Build schedules using all enrollments (same logic as get_instructor_overview)
    from courses.models import CourseRunEnrollment as CRE

    all_enrollments = CRE.objects.filter(
        course_run__course=course, user_id__in=user_ids
    ).select_related("course_run").order_by("user_id", "sequence")

    # Group runs by user
    user_runs_map: dict[int, list] = {}
    for enrollment in all_enrollments:
        if enrollment.user_id not in user_runs_map:
            user_runs_map[enrollment.user_id] = []
        user_runs_map[enrollment.user_id].append(enrollment.course_run)

    # Batch load progress and registration data (reuse existing method)
    full_overview = calc.get_instructor_overview()

    # Filter to only users in this run
    run_user_ids = set(user_ids)
    result = [p for p in full_overview if p.user_id in run_user_ids]

    return result


@login_required
@with_course_context(require_access=True)
def course_run_enrollments(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
    **kwargs,
) -> HttpResponse:
    """
    Manage enrollments for a specific course run.

    Lists participants enrolled in this run with their email, allows adding
    new participants and removing enrolled ones. Also supports moving
    a participant to another run (Requirement 4).

    Only instructors can perform enrollment changes. Non-instructors can
    view the page but cannot modify enrollments.

    Excludes staff users from the enrollment list (Requirement 6).
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    # Get enrolled participants for this run, EXCLUDING staff users (Requirement 6)
    enrollments = CourseRunEnrollment.objects.filter(
        course_run=course_run
    ).exclude(user__is_staff=True).select_related("user").order_by("user__username")

    enrolled_user_ids = [e.user_id for e in enrollments]

    # Get all course participants not enrolled in this run, EXCLUDING staff users (Requirement 6)
    all_participants = CourseUser.objects.filter(
        course=course, is_participant=True
    ).exclude(user__is_staff=True).exclude(user_id__in=enrolled_user_ids).select_related(
        "user"
    ).order_by("user__username")

    # Get alternative runs for each enrollment (runs the participant is NOT enrolled in)
    all_course_runs = CourseRun.objects.filter(course=course)
    # Build a map of user_id -> set of run_ids they are enrolled in
    user_enrolled_run_ids: dict[int, set[int]] = {}
    for enrollment in enrollments:
        uid = enrollment.user_id
        if uid not in user_enrolled_run_ids:
            # Get all runs this user is enrolled in across the course
            run_ids = set(
                CourseRunEnrollment.objects.filter(user_id=uid, course_run__course=course)
                .values_list("course_run_id", flat=True)
            )
            user_enrolled_run_ids[uid] = run_ids
        # Also add this specific run
        user_enrolled_run_ids[uid].add(course_run.id)

    # Build context for move options: runs each participant can be moved to
    # (excluding the current run and runs they're already enrolled in)
    alternative_runs_by_user: dict[int, list[CourseRun]] = {}
    for enrollment in enrollments:
        uid = enrollment.user_id
        excluded_run_ids = user_enrolled_run_ids.get(uid, set())
        target_runs = all_course_runs.exclude(id__in=excluded_run_ids).order_by("start_date")
        alternative_runs_by_user[uid] = list(target_runs)

    if request.method == "POST":
        # Only instructors can make enrollment changes
        if not ctx.is_instructor:
            messages.error(request, "Only instructors can change enrollments.")
            return redirect(
                "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
            )

        # Move a participant to another run (Requirement 4)
        move_user_id = request.POST.get("move_user_id")
        target_run_id = request.POST.get("target_run_id")
        if move_user_id and target_run_id:
            enrollment = CourseRunEnrollment.objects.filter(
                user_id=move_user_id, course_run=course_run
            ).first()
            if enrollment:
                username = enrollment.user.username  # Save before delete
                target_run = get_object_or_404(CourseRun, id=int(target_run_id), course=course)
                # Verify the participant is not already enrolled in target run
                already_enrolled = CourseRunEnrollment.objects.filter(
                    user_id=move_user_id, course_run=target_run
                ).exists()
                if not already_enrolled:
                    # Remove from current run and enroll in target run
                    enrollment.delete()
                    # Determine sequence number for new enrollment
                    seq = CourseRunEnrollment.objects.filter(
                        user_id=move_user_id, course_run__course=course
                    ).count()
                    CourseRunEnrollment.objects.create(
                        user_id=move_user_id, course_run=target_run, sequence=seq + 1
                    )
                    messages.success(
                        request, f"Moved {username} to {target_run.title}."
                    )
                else:
                    messages.error(
                        request, f"Participant is already enrolled in {target_run.title}."
                    )
            redirect_name = "courses:course_run_enrollments"
            return redirect(redirect_name, slug=slug, course_run_id=course_run_id)

        # Enroll a participant
        course_user_id = request.POST.get("course_user_id")
        if course_user_id:
            cu = get_object_or_404(
                CourseUser, id=course_user_id, course=course, is_participant=True
            )
            # Exclude staff users from enrollment (Requirement 6)
            if cu.user.is_staff:
                messages.error(request, "Cannot enroll staff users in course runs.")
            else:
                existing = CourseRunEnrollment.objects.filter(
                    user=cu.user, course_run=course_run
                ).exists()

                if not existing:
                    # Determine sequence number
                    seq = CourseRunEnrollment.objects.filter(
                        user=cu.user, course_run__course=course
                    ).count()
                    CourseRunEnrollment.objects.create(
                        user=cu.user, course_run=course_run, sequence=seq + 1
                    )
                    messages.success(
                        request, f"Enrolled {cu.user.username} in {course_run.title}."
                    )

        # Remove a participant (check for 'remove_user_id' POST)
        remove_user_id = request.POST.get("remove_user_id")
        if remove_user_id:
            enrollment = CourseRunEnrollment.objects.filter(
                user_id=remove_user_id, course_run=course_run
            ).first()
            if enrollment:
                username = enrollment.user.username
                enrollment.delete()
                messages.success(
                    request, f"Removed {username} from {course_run.title}."
                )

        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    return render(
        request,
        "courses/course_run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_run": course_run,
            "enrollments": enrollments,
            "available_participants": all_participants,
            "alternative_runs_by_user": alternative_runs_by_user,
            "instructor_active_runs": kwargs.get("instructor_active_runs", []),
        },
    )
