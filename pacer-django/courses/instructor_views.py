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
from django.utils import timezone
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
from .services.progress import ParticipantStatus, UnitStatus

if TYPE_CHECKING:
    from accounts.models import User
    from .context import CourseContext




def _get_next_not_yet_passed_test(user: "User", course: Course) -> Test | None:
    """Find the lowest-numbered test with no passing result for a user.

    A passing result requires attended=True and passed=True on any
    registration across all course runs (excluding demo runs).
    """
    tests = list(Test.objects.filter(course=course).order_by("running_number"))

    if not tests:
        return None

    # Batch-load registrations with results for this user
    regs = TestRegistration.objects.filter(
        user=user, test__in=tests
    ).select_related("result").exclude(
        test_date__course_run__status=CourseRun.Status.DEMO
    )

    # Build set of passed test ids
    passed_test_ids: set[int] = set()
    for reg in regs:
        if hasattr(reg, "result") and reg.result:
            if reg.result.attended and reg.result.passed:
                passed_test_ids.add(reg.test_id)

    for test in tests:
        if test.id not in passed_test_ids:
            return test

    return None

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


@login_required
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
    POST: Creates or updates TestResult for each registration, or handles
          add-walk-in and change-test corrections.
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

    # Annotate each registration with its user's next-not-yet-passed test id
    for reg in registrations:
        nxt = _get_next_not_yet_passed_test(reg.user, course)
        reg.next_not_yet_passed_test_id = nxt.id if nxt else None

    # All course participants (for add walk-in select) - show ALL so duplicate
    # detection works when a participant is already registered on this date
    all_participants = CourseUser.objects.filter(
        course=course, is_participant=True
    ).select_related("user")

    # All course tests (for test selects)
    course_tests = list(Test.objects.filter(course=course).order_by("running_number"))

    if request.method == "POST":
        # Handle add walk-in
        if request.POST.get("add_walk_in"):
            participant_id_str = request.POST.get("participant_id")
            chosen_test_id_str = request.POST.get("test_id", "").strip()

            if not participant_id_str:
                messages.error(request, "Please select a participant.")
                return redirect(
                    "courses:record_test_results",
                    slug=slug,
                    test_date_id=test_date_id,
                )

            course_user = get_object_or_404(
                CourseUser, user_id=participant_id_str, course=course, is_participant=True
            )
            participant_user = course_user.user

            # Determine target test
            if chosen_test_id_str:
                target_test = get_object_or_404(
                    Test, id=chosen_test_id_str, course=course
                )
            else:
                _nxt = _get_next_not_yet_passed_test(participant_user, course)
                if _nxt is None:
                    messages.error(
                        request,
                        f"{participant_user.username} has passed all tests. "
                        "Please choose a specific test.",
                    )
                    return redirect(
                        "courses:record_test_results",
                        slug=slug,
                        test_date_id=test_date_id,
                    )
                target_test = _nxt

            # Check duplicate
            if TestRegistration.objects.filter(
                user=participant_user, test=target_test, test_date=test_date
            ).exists():
                messages.warning(
                    request,
                    f"{participant_user.username} is already registered for "
                    f"{target_test.title} on this date.",
                )
                return redirect(
                    "courses:record_test_results",
                    slug=slug,
                    test_date_id=test_date_id,
                )

            TestRegistration.objects.create(
                user=participant_user, test=target_test, test_date=test_date
            )
            messages.success(
                request,
                f"Registered {participant_user.username} for {target_test.title}.",
            )
            return redirect(
                "courses:record_test_results",
                slug=slug,
                test_date_id=test_date_id,
            )

        # Handle change test
        if request.POST.get("change_test"):
            registration_id_str = request.POST.get("registration_id")
            chosen_test_id_str = request.POST.get("new_test_id", "").strip()

            if not registration_id_str:
                messages.error(request, "No registration specified.")
                return redirect(
                    "courses:record_test_results",
                    slug=slug,
                    test_date_id=test_date_id,
                )

            reg = get_object_or_404(
                TestRegistration, id=registration_id_str, test_date=test_date
            )

            # Determine target test
            if chosen_test_id_str:
                target_test = get_object_or_404(
                    Test, id=chosen_test_id_str, course=course
                )
            else:
                _nxt = _get_next_not_yet_passed_test(reg.user, course)
                if _nxt is None:
                    messages.error(
                        request,
                        f"{reg.user.username} has passed all tests. "
                        "Please choose a specific test.",
                    )
                    return redirect(
                        "courses:record_test_results",
                        slug=slug,
                        test_date_id=test_date_id,
                    )
                target_test = _nxt

            # Already on this test — nothing to do
            if reg.test_id == target_test.id:
                messages.info(
                    request,
                    f"{reg.user.username} is already registered for "
                    f"{target_test.title}.",
                )
                return redirect(
                    "courses:record_test_results",
                    slug=slug,
                    test_date_id=test_date_id,
                )

            # Check duplicate (another registration on same date+test)
            if TestRegistration.objects.filter(
                user=reg.user, test=target_test, test_date=test_date
            ).exists():
                messages.warning(
                    request,
                    f"{reg.user.username} is already registered for "
                    f"{target_test.title} on this date.",
                )
                return redirect(
                    "courses:record_test_results",
                    slug=slug,
                    test_date_id=test_date_id,
                )

            old_test_title = reg.test.title
            reg.test = target_test
            reg.save()
            messages.success(
                request,
                f"Moved {reg.user.username} from {old_test_title} to "
                f"{target_test.title}.",
            )
            return redirect(
                "courses:record_test_results",
                slug=slug,
                test_date_id=test_date_id,
            )

        # Grade-saving logic (only when neither action is present)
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

            defaults: dict[str, Any] = {
                "attended": attended,
                "percentage": percentage,
                "passed": passed,
                "notes": notes,
                "recorded_by": request.user,
            }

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

    return render(
        request,
        "courses/instructor/record_test_results.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "test_date": test_date,
            "registrations": registrations,
            "available_participants": all_participants,
            "course_tests": course_tests,
        },
    )



@login_required
@with_course_context(require_instructor=True)
def course_run_overview(
    request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    Show a run's overview with its enrolled participants.

    Lists exactly the participants enrolled in this run — not all
    participants of the underlying course — with per-participant progress
    figures and an overall status badge. Supports CSV export via ?format=csv.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    calc = ProgressCalculator(course)
    participants, summary_rows = calc.get_course_run_overview(course_run)

    # Handle CSV export
    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        filename = f"{course_run.title}_overview.csv"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'

        writer = csv.writer(response)
        writer.writerow([
            "Name",
            "Email",
            "Pace",
            "Units Completed",
            "Units Due",
            "Units %",
            "Tests Completed",
            "Tests Due",
            "Tests %",
            "Test failures",
            "Overdue Units",
            "Overdue Tests",
            "Status",
        ])

        for p in participants:
            writer.writerow([
                p.display_name,
                p.email,
                p.pace,
                p.units_completed,
                p.units_due,
                f"{p.units_percentage}%",
                p.tests_completed,
                p.tests_due,
                f"{p.tests_percentage}%",
                p.total_test_failures,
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
) -> HttpResponse | HttpResponseRedirect:
    """
    Manage enrollments for a specific course run.

    Lists enrolled participants and allows enrolling/removing them.
    Only instructors (or staff) may change enrollments.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    # Non-instructors cannot change enrollments
    if request.method == "POST" and not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    # Handle enroll action
    if request.method == "POST" and "course_user_id" in request.POST:
        course_user_id = request.POST.get("course_user_id")
        if course_user_id:
            course_user = get_object_or_404(
                CourseUser,
                id=course_user_id,
                course=course,
                is_participant=True,
            )
            # Check if already enrolled in this run
            existing = CourseRunEnrollment.objects.filter(
                user=course_user.user, course_run=course_run
            ).exists()

            if not existing:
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

    # Handle remove action
    if request.method == "POST" and "remove_enrollment_id" in request.POST:
        enrollment_id = request.POST.get("remove_enrollment_id")
        if enrollment_id:
            enrollment = get_object_or_404(
                CourseRunEnrollment,
                id=enrollment_id,
                course_run=course_run,
            )
            username = enrollment.user.username
            enrollment.delete()
            messages.success(
                request,
                f"Removed {username} from {course_run.title}.",
            )

        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    # Handle move action
    if request.method == "POST" and "move_enrollment_id" in request.POST:
        enrollment_id = request.POST.get("move_enrollment_id")
        target_run_id = request.POST.get("target_run_id")
        if enrollment_id and target_run_id:
            enrollment = get_object_or_404(
                CourseRunEnrollment,
                id=enrollment_id,
                course_run=course_run,
            )
            user_obj = enrollment.user
            target_run = get_object_or_404(
                CourseRun, id=target_run_id, course=course
            )
            # Remove from current run, add to target run
            enrollment.delete()
            CourseRunEnrollment.objects.create(
                user=user_obj,
                course_run=target_run,
            )
            messages.success(
                request,
                f"Moved {user_obj.username} to {target_run.title}.",
            )

        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    # Get enrolled participants for this run
    enrolled = CourseRunEnrollment.objects.filter(
        course_run=course_run
    ).select_related("user").order_by("user__username")

    # Build a map of user_id -> set of run_ids they're enrolled in
    all_enrollments_for_course = CourseRunEnrollment.objects.filter(
        course_run__course=course
    )
    user_enrolled_run_ids: dict[int, set[int]] = {}
    for e_all in all_enrollments_for_course:
        if e_all.user_id not in user_enrolled_run_ids:
            user_enrolled_run_ids[e_all.user_id] = set()
        user_enrolled_run_ids[e_all.user_id].add(e_all.course_run_id)

    # Get all course runs for this course (for move targets)
    all_course_runs_for_move = list(CourseRun.objects.filter(course=course))

    # Build candidate run options per enrollment id
    move_candidates: dict[int, list[CourseRun]] = {}
    for e in enrolled:
        user_run_ids = user_enrolled_run_ids.get(e.user_id, set())
        candidates = [
            r for r in all_course_runs_for_move if r.id not in user_run_ids
        ]
        if candidates:
            move_candidates[e.id] = candidates

    # Get participants NOT enrolled in this run (for the enroll select)
    all_course_users = CourseUser.objects.filter(
        course=course, is_participant=True
    ).select_related("user")

    enrolled_user_ids = {e.user_id for e in enrolled}
    available = [
        cu for cu in all_course_users if cu.user_id not in enrolled_user_ids
    ]

    return render(
        request,
        "courses/course_run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_run": course_run,
            "enrolled": enrolled,
            "available": available,
            "move_candidates": move_candidates,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def student_detail(
    request: HttpRequest, slug: str, user_id: int, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    Read-only detail page for a single student.

    Shows the student's headline statistics, course runs, unit progress,
    and test history — aggregated across their entire history in the course.
    """
    from django.contrib.auth import get_user_model

    assert ctx is not None
    course = ctx.course
    assert course is not None

    user_model = get_user_model()
    student = get_object_or_404(
        user_model,
        id=user_id,
        course_users__course=course,
        course_users__is_participant=True,
    )

    # --- Statistics (reuse ProgressCalculator data) ---
    calc = ProgressCalculator(course)

    # Get unit statuses for this student
    unit_statuses = calc.get_statuses_for_user(student)
    units_finished = [
        u for u in unit_statuses
        if u.status in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE)
    ]
    units_in_progress = [
        u for u in unit_statuses
        if u.status in (UnitStatus.IN_PROGRESS, UnitStatus.BEHIND)
    ]

    # Count course runs the student is enrolled in (non-demo)
    course_runs_enrollments = CourseRunEnrollment.objects.filter(
        user=student,
        course_run__course=course,
    ).exclude(
        course_run__status=CourseRun.Status.DEMO
    ).select_related("course_run").order_by("sequence")

    # Get pace from CourseUser
    course_user = CourseUser.objects.filter(
        user=student, course=course, is_participant=True
    ).first()
    pace = course_user.pace if course_user else "normal"

    # Next test (lowest-numbered not-yet-passed test)
    next_test = _get_next_not_yet_passed_test(student, course)

    # Compute overall status: look up from instructor overview or calculate
    # Re-use the same logic as get_course_run_overview for this student
    all_enrollments_for_student = CourseRunEnrollment.objects.filter(
        user=student, course_run__course=course
    ).select_related("course_run").order_by("sequence")
    student_runs = [e.course_run for e in all_enrollments_for_student]

    # Calculate overdue counts using the schedule from this student's runs
    now_dt = timezone.now()
    if student_runs:
        unit_schedule = calc._build_schedule(pace, runs=student_runs)
        test_schedule = calc._build_test_schedule(pace, runs=student_runs)
    else:
        unit_schedule = {}
        test_schedule = {}

    units_qs = list(Unit.objects.filter(course=course).order_by("running_number"))
    tests_qs = list(Test.objects.filter(course=course).order_by("running_number"))

    # Progress lookup for this student
    student_progress = UnitProgress.objects.filter(
        user=student, unit__course=course
    )
    progress_map: dict[int, UnitProgress] = {p.unit_id: p for p in student_progress}

    overdue_units = 0
    for unit in units_qs:
        due_date = unit_schedule.get(unit.id)
        progress = progress_map.get(unit.id)
        is_finished = progress and progress.finished_at is not None
        if due_date and due_date <= now_dt:
            if not is_finished:
                overdue_units += 1

    # Test registration lookup for this student (all runs, non-demo)
    all_regs = TestRegistration.objects.filter(
        user=student, test__course=course
    ).exclude(
        test_date__course_run__status=CourseRun.Status.DEMO
    ).select_related("result", "test", "test_date")

    # Best-per-test lookup (prefer pass)
    best_reg: dict[int, TestRegistration] = {}
    for reg in all_regs:
        existing = best_reg.get(reg.test_id)
        if existing is None:
            best_reg[reg.test_id] = reg
        else:
            existing_passed = (
                hasattr(existing, "result")
                and existing.result is not None
                and existing.result.passed
            )
            reg_passed = (
                hasattr(reg, "result")
                and reg.result is not None
                and reg.result.passed
            )
            if reg_passed and not existing_passed:
                best_reg[reg.test_id] = reg

    overdue_tests = 0
    for test in tests_qs:
        due_date = test_schedule.get(test.id)
        test_reg = best_reg.get(test.id)
        is_passed = (
            test_reg
            and hasattr(test_reg, "result")
            and test_reg.result
            and test_reg.result.attended
            and test_reg.result.passed
        )
        if due_date and due_date <= now_dt:
            if not is_passed:
                if not test_reg:
                    overdue_tests += 1
                elif hasattr(test_reg, "result") and test_reg.result and not test_reg.result.attended:
                    overdue_tests += 1

    # Overall status
    if overdue_units >= 4 or overdue_tests >= 2:
        overall_status = ParticipantStatus.RED
    elif overdue_units >= 2 or overdue_tests >= 1:
        overall_status = ParticipantStatus.YELLOW
    else:
        overall_status = ParticipantStatus.GREEN

    # Total test failures (count every failed sitting)
    total_test_failures = 0
    for reg in all_regs:
        if hasattr(reg, "result") and reg.result and reg.result.attended and reg.result.passed is False:
            total_test_failures += 1

    # Open failures (failed sittings of next test only)
    open_failures: int | None = None
    if next_test is not None:
        next_test_regs = [r for r in all_regs if r.test_id == next_test.id]
        open_failures = sum(
            1 for r in next_test_regs
            if hasattr(r, "result") and r.result
            and r.result.attended is True and r.result.passed is False
        )

    # Days since last attended test
    days_since_last_attended: int | None = None
    last_attended_dt: datetime | None = None
    for reg in all_regs:
        if hasattr(reg, "result") and reg.result and reg.result.attended:
            dt = reg.test_date.scheduled_at
            if last_attended_dt is None or dt > last_attended_dt:
                last_attended_dt = dt
    if last_attended_dt is not None:
        delta = now_dt - last_attended_dt
        days_since_last_attended = delta.days

    # Has future registration
    has_future_registration = False
    for reg in all_regs:
        if reg.test_date.scheduled_at > now_dt:
            has_future_registration = True
            break

    # Stats matching the run overview columns
    units_completed = sum(
        1 for u in unit_statuses
        if u.status in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE)
    )
    # Units due = units with due date passed
    units_due = 0
    for unit in units_qs:
        due_date = unit_schedule.get(unit.id)
        progress = progress_map.get(unit.id)
        is_finished = progress and progress.finished_at is not None
        if due_date and due_date <= now_dt:
            units_due += 1

    tests_completed = 0
    tests_due = 0
    for test in tests_qs:
        due_date = test_schedule.get(test.id)
        test_reg = best_reg.get(test.id)
        is_passed = (
            test_reg
            and hasattr(test_reg, "result")
            and test_reg.result
            and test_reg.result.attended
            and test_reg.result.passed
        )
        if due_date and due_date <= now_dt:
            tests_due += 1
            if is_passed:
                tests_completed += 1

    units_percentage = round(units_completed / units_due * 100) if units_due else 0
    tests_percentage = round(tests_completed / tests_due * 100) if tests_due else 0

    # --- Course runs the student is enrolled in ---
    all_course_run_enrollments = CourseRunEnrollment.objects.filter(
        user=student, course_run__course=course
    ).select_related("course_run").order_by("sequence")

    # --- Test history (all registrations with results) ---
    test_history_regs = TestRegistration.objects.filter(
        user=student, test__course=course
    ).exclude(
        test_date__course_run__status=CourseRun.Status.DEMO
    ).select_related("test", "test_date", "result").order_by(
        "-test_date__scheduled_at"
    )

    return render(
        request,
        "courses/student_detail.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "participant_overview",
            "student": student,
            "pace": pace,
            "overall_status": overall_status,
            "next_test": next_test,
            # Statistics
            "course_runs_count": course_runs_enrollments.count(),
            "units_completed": units_completed,
            "units_due": units_due,
            "units_percentage": units_percentage,
            "tests_completed": tests_completed,
            "tests_due": tests_due,
            "tests_percentage": tests_percentage,
            "total_test_failures": total_test_failures,
            "open_failures": open_failures,
            "days_since_last_attended": days_since_last_attended,
            "has_future_registration": has_future_registration,
            # Course runs
            "course_run_enrollments": all_course_run_enrollments,
            # Unit progress
            "units_finished": units_finished,
            "units_in_progress": units_in_progress,
            # Test history
            "test_history": test_history_regs,
        },
    )

