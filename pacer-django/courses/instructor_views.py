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
from typing import TYPE_CHECKING

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, F, Q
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
    UnitProgress,
)
from .services import ProgressCalculator

if TYPE_CHECKING:
    from accounts.models import User

    from .context import CourseContext


def _get_next_not_yet_passed_test(
    user: User, course: Course
) -> Test | None:
    """
    Find the lowest-numbered test in the course for which the user has no
    recorded passing result (attended=True AND passed=True).
    """
    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    if not tests:
        return None

    user_ids_with_pass: set[int] = set(
        TestRegistration.objects.filter(
            user=user,
            test__course=course,
            result__attended=True,
            result__passed=True,
        ).values_list("test_id", flat=True)
    )

    for test in tests:
        if test.id not in user_ids_with_pass:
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
            "active_tab": "manage_course_runs",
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


# ---------------------------------------------------------------------------
# Course Run management (identity-bearing)
# ---------------------------------------------------------------------------



@login_required
@with_course_context(require_instructor=True)
def course_run_list(
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    List all course runs for a course in a sortable, filterable table.

    Shows semester, study program, course level, title, instructor, status,
    test date count, enrollment count, and actions.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    # Base queryset: annotate with test dates count and enrollment count
    # Exclude staff users from enrollment count (Requirement 6)
    course_runs_qs = CourseRun.objects.filter(course=course).annotate(
        num_test_dates=Count("test_dates"),
        num_enrolled=Count(
            "enrollments__user",
            filter=~Q(enrollments__user__is_staff=True),
            distinct=True,
        ),
    ).prefetch_related("instructor")

    # Apply status filter
    status_filter = request.GET.get("status", "all")
    if status_filter and status_filter != "all":
        course_runs_qs = course_runs_qs.filter(status=status_filter)

    # Apply scope filter (my runs vs all runs)
    scope = request.GET.get("scope", "all")
    if scope == "mine":
        course_runs_qs = course_runs_qs.filter(instructor=request.user)

    # Sort: semester descending, then study program asc, then course level asc
    # Runs with empty semester sort last
    from django.db.models import Case, CharField, Value, When

    course_runs_qs = course_runs_qs.annotate(
        _sort_semester=Case(
            When(semester="", then=Value("\xff")),
            default=F("semester"),
            output_field=CharField(max_length=10),
        )
    ).order_by("-_sort_semester", "study_program", "course_level")

    return render(
        request,
        "courses/course_run_list.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_runs": course_runs_qs,
            "status_filter": status_filter,
            "scope": scope,
            "status_choices": CourseRun.Status.choices,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def course_run_create(
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse | HttpResponseRedirect:
    """Create a new course run."""
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method == "POST":
        form = CourseRunForm(request.POST, course=course)
        if form.is_valid():
            run = form.save(commit=False)
            run.course = course
            run.save()
            messages.success(request, "Course run created.")
            return redirect("courses:course_run_list", slug=slug)
    else:
        form = CourseRunForm(course=course)

    return render(
        request,
        "courses/course_run_form.html",
        {
            "form": form,
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "is_edit": False,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def course_run_edit(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponse | HttpResponseRedirect:
    """Edit an existing course run."""
    assert ctx is not None
    course = ctx.course
    assert course is not None

    run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if request.method == "POST":
        form = CourseRunForm(request.POST, instance=run, course=course)
        if form.is_valid():
            form.save()
            messages.success(request, "Course run updated.")
            return redirect("courses:course_run_list", slug=slug)
    else:
        form = CourseRunForm(instance=run, course=course)

    return render(
        request,
        "courses/course_run_form.html",
        {
            "form": form,
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "is_edit": True,
            "course_run": run,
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
    Show a run's test dates with actions (record results, export CSV, generate).

    This is the per-run page that replaced the old per-test-date pages
    being reachable only from the course-wide list.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)
    test_dates = (
        TestDate.objects.filter(course_run=course_run)
        .prefetch_related(
            "registrations__user", "registrations__test", "registrations__result"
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
                "courses:course_run_test_dates",
                slug=slug,
                course_run_id=course_run_id,
            )
    else:
        form = CreateTestDatesForm()

    test_dates = (
        TestDate.objects.filter(course_run=course_run)
        .prefetch_related(
            "registrations__user", "registrations__test", "registrations__result"
        )
        .order_by("scheduled_at")
    )

    return render(
        request,
        "courses/course_run_test_dates.html",
        {
            "form": form,
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_run": course_run,
            "test_dates": test_dates,
            "show_create_form": True,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def export_test_date_registrations(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    test_date_id: int,
    ctx: CourseContext | None = None,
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
        TestDate, id=test_date_id, course_run_id=course_run_id, course_run__course=course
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
    ).select_related("test", "test_date", "result").order_by(
        "user_id", "test_date__scheduled_at"
    )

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
                history_entry["score_percentage"] = past_reg.result.score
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
        for col_key, _pace_name, _run_offset in pace_configs:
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


@login_required
@with_course_context(require_instructor=True)
def record_test_results(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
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
        TestDate, id=test_date_id, course_run_id=course_run_id, course_run__course=course
    )

    registrations = (
        TestRegistration.objects.filter(test_date=test_date)
        .select_related("user", "test", "result")
        .order_by("user__last_name", "user__first_name", "user__username")
    )

    # Gather context for add-walk-in and change-test UI
    tests = list(Test.objects.filter(course=course).order_by("running_number"))

    participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .select_related("user")
        .order_by("user__username")
    )

    # Precompute next-not-yet-passed test per participant
    next_not_yet_passed_map: dict[int, int | None] = {}
    for cu in participants:
        nxt = _get_next_not_yet_passed_test(cu.user, course)
        next_not_yet_passed_map[cu.user_id] = nxt.id if nxt else None

    if request.method == "POST":
        errors: dict[int, str] = {}  # reg_id -> error message

        for reg in registrations:
            prefix = f"reg_{reg.id}"
            attended = request.POST.get(f"{prefix}_attended") == "on"
            score_str = request.POST.get(f"{prefix}_score", "").strip()
            passed_str = request.POST.get(f"{prefix}_passed", "")
            notes = request.POST.get(f"{prefix}_notes", "").strip()

            score: float | None = None
            if score_str:
                with contextlib.suppress(ValueError):
                    score = float(score_str)

                if score is not None and (score < 0 or score > 100):
                    errors[reg.id] = (
                        f"Score must be between 0 and 100 for "
                        f"{reg.user.get_full_name() or reg.user.username}."
                    )
                    continue

            # Build defaults — only include fields that have explicit values
            defaults: dict[str, object] = {
                "attended": attended,
                "notes": notes,
                "recorded_by": request.user,
            }

            if score is not None:
                defaults["score"] = score

            if passed_str == "true":
                defaults["passed"] = True
            elif passed_str == "false":
                defaults["passed"] = False
            # empty string / unset -> do NOT touch the existing passed value

            if reg.id not in errors:
                TestResult.objects.update_or_create(
                    test_registration=reg,
                    defaults=defaults,
                )

        if errors:
            for err in errors.values():
                messages.error(request, err)
            return render(
                request,
                "courses/instructor/record_test_results.html",
                {
                    "course": course,
                    "ctx": ctx,
                    "active_tab": "manage_course_runs",
                    "test_date": test_date,
                    "registrations": registrations,
                    "reg_errors": errors,
                    "course_run_id": course_run_id,
                    "tests": tests,
                    "participants": participants,
                    "next_not_yet_passed_map": next_not_yet_passed_map,
                },
            )

        messages.success(request, "Test results saved successfully.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            course_run_id=course_run_id,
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
            "course_run_id": course_run_id,
            "tests": tests,
            "participants": participants,
            "next_not_yet_passed_map": next_not_yet_passed_map,
        },
    )


# ---------------------------------------------------------------------------
# Course Run Overview (per-run participant view)
# ---------------------------------------------------------------------------


@login_required
@with_course_context()
def course_run_overview(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponse:
    """
    Per-run participant overview.

    Shows exactly the participants enrolled in this run with their progress
    figures, links to schedule/test dates/enrollments, and CSV export.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    calc = ProgressCalculator(course)
    participants = calc.get_run_participant_overview(course_run)

    # Handle CSV export
    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        filename = f"{course.slug}_run_{course_run_id}_overview.csv"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'

        writer = csv.writer(response)
        writer.writerow(
            [
                "Name",
                "Email",
                "Course runs",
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
            ]
        )

        for p in participants:
            open_fail_csv = "" if p.open_failures is None else str(p.open_failures)
            days_since_csv = "" if p.days_since_last_attended is None else str(p.days_since_last_attended)
            reg_ahead_csv = "Yes" if p.has_future_registration else ""
            writer.writerow(
                [
                    p.display_name,
                    p.email,
                    p.course_runs_count,
                    p.pace,
                    p.units_completed,
                    p.units_due,
                    f"{p.units_percentage}%",
                    p.tests_completed,
                    p.tests_due,
                    f"{p.tests_percentage}%",
                    p.total_test_failures,
                    open_fail_csv,
                    days_since_csv,
                    reg_ahead_csv,
                    p.overdue_units,
                    p.overdue_tests,
                    p.status.label,
                ]
            )

        return response

    # Summary stats for the header
    total = len(participants)
    green_count = sum(1 for p in participants if p.status.name == "GREEN")
    yellow_count = sum(1 for p in participants if p.status.name == "YELLOW")
    red_count = sum(1 for p in participants if p.status.name == "RED")

    # Next-test summary (Requirement 6) — computed per course test
    all_tests = list(Test.objects.filter(course=course).order_by("running_number"))
    next_test_summary: dict[int, dict[str, int]] = {}
    for test in all_tests:
        next_test_summary[test.id] = {"up_next": 0, "second_or_later_try": 0}

    for p in participants:
        if p.next_test_number is not None:
            # Find the matching test
            for test in all_tests:
                if test.running_number == p.next_test_number:
                    next_test_summary[test.id]["up_next"] += 1
                    # Check if this participant has any failed sitting of this test
                    if p.total_test_failures > 0 and p.open_failures is not None and p.open_failures > 0:
                        next_test_summary[test.id]["second_or_later_try"] += 1
                    break

    summary_rows = [
        {
            "test": test,
            "up_next": next_test_summary[test.id]["up_next"],
            "second_or_later_try": next_test_summary[test.id]["second_or_later_try"],
        }
        for test in all_tests
    ]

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
            "next_test_summary": summary_rows,
        },
    )


# ---------------------------------------------------------------------------
# Student detail page (read-only, reached from run overview)
# ---------------------------------------------------------------------------


@login_required
@with_course_context(require_instructor=True)
def student_detail(
    request: HttpRequest,
    slug: str,
    student_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponse:
    """
    Read-only detail page for a single student.

    Shows the student's whole history in the course: statistics matching the
    run overview figures, enrolled course runs, unit progress (finished and
    in-progress), and complete test history with recorded results.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    # Load the student user
    from accounts.models import User

    student_user = get_object_or_404(User, id=student_id)

    # Verify they are a participant of this course
    course_user_obj = CourseUser.objects.filter(
        user=student_user, course=course, is_participant=True
    ).first()
    if not course_user_obj:
        from django.http import Http404

        raise Http404("Participant not found in this course.")

    pace = course_user_obj.pace or "normal"

    # ---- Statistics (reuse ProgressCalculator) ----
    calc = ProgressCalculator(course)
    overview_rows = calc.get_instructor_overview()
    row = next((r for r in overview_rows if r.user_id == student_user.id), None)

    # Next test
    all_tests = list(Test.objects.filter(course=course).order_by("running_number"))
    next_test_obj = _get_next_not_yet_passed_test(student_user, course)

    next_test_label: str | None = None
    if next_test_obj:
        next_test_label = f"Test {next_test_obj.running_number}: {next_test_obj.title}"

    stats = {
        "course_runs_count": row.course_runs_count if row else 0,
        "units_completed": row.units_completed if row else 0,
        "units_due": row.units_due if row else 0,
        "units_percentage": row.units_percentage if row else 0,
        "tests_completed": row.tests_completed if row else 0,
        "tests_due": row.tests_due if row else 0,
        "tests_percentage": row.tests_percentage if row else 0,
        "total_test_failures": row.total_test_failures if row else 0,
        "open_failures": row.open_failures if row else None,
        "days_since_last_attended": row.days_since_last_attended if row else None,
        "has_future_registration": row.has_future_registration if row else False,
        "next_test": next_test_label,
        "pace": pace.title() if pace else "Normal",
        "status_label": row.status.label if row else "Unknown",
        "status_css": row.status.css_class if row else "status-grey",
    }

    # ---- Course runs the student is enrolled in ----
    enrollments = (
        CourseRunEnrollment.objects.filter(
            user=student_user, course_run__course=course
        )
        .select_related("course_run")
        .order_by("sequence")
    )

    run_list = []
    for enrollment in enrollments:
        run = enrollment.course_run
        run_list.append({
            "title": run.title,
            "start_date": run.start_date,
            "end_date": run.end_date,
            "status": run.get_status_display(),
            "sequence": enrollment.sequence,
        })

    # ---- Unit progress ----
    all_progress = (
        UnitProgress.objects.filter(user=student_user, unit__course=course)
        .select_related("unit")
        .order_by("unit__running_number")
    )

    finished_units = []
    in_progress_units = []
    for prog in all_progress:
        if prog.finished_at:
            finished_units.append({
                "number": prog.unit.running_number,
                "title": prog.unit.title,
                "finished_at": prog.finished_at,
            })
        elif prog.started_at:
            in_progress_units.append({
                "number": prog.unit.running_number,
                "title": prog.unit.title,
            })

    # ---- Test history (all registrations for this student) ----
    all_registrations = (
        TestRegistration.objects.filter(
            user=student_user, test__course=course
        )
        .select_related("test", "test_date", "result")
        .order_by("test_date__scheduled_at", "test__running_number")
    )

    test_history = []
    for reg in all_registrations:
        entry: dict[str, object] = {
            "test_number": reg.test.running_number,
            "test_title": reg.test.title,
            "test_date": reg.test_date.scheduled_at,
        }
        result = getattr(reg, "result", None)
        if result:
            entry["has_result"] = True
            entry["attended"] = result.attended
            entry["score"] = result.score
            entry["passed"] = result.passed
            entry["notes"] = result.notes
        else:
            entry["has_result"] = False

        test_history.append(entry)  # type: ignore[arg-type]

    return render(
        request,
        "courses/student_detail.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "student_user": student_user,
            "stats": stats,
            "run_list": run_list,
            "finished_units": finished_units,
            "in_progress_units": in_progress_units,
            "test_history": test_history,
        },
    )


# ---------------------------------------------------------------------------
# Course Run Enrollments (per-run enrollment management)
# ---------------------------------------------------------------------------


@login_required
@with_course_context()
def course_run_enrollments(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponse:
    """
    Manage enrollments for a specific course run.

    Lists enrolled participants and allows enrolling/removing participants
    (instructor/staff only). Non-instructors see the roster with a message.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    # Get enrolled participants
    enrolled = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .order_by("user__username")
    )
    enrolled_user_ids = set(enrolled.values_list("user_id", flat=True))

    # Get all course participants not yet in this run (for enrollment select)
    available_participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .exclude(user_id__in=enrolled_user_ids)
        .select_related("user")
        .order_by("user__username")
    )

    # Build candidate runs for move operation: per user, runs they're NOT enrolled in
    all_course_runs = list(CourseRun.objects.filter(course=course).order_by("start_date"))

    # Get all enrollments for users currently in this run (across all runs)
    all_user_enrollments = CourseRunEnrollment.objects.filter(
        course_run__course=course, user_id__in=enrolled_user_ids
    ).values_list("user_id", "course_run_id")

    # Build map: user_id -> set of run_ids they're enrolled in
    user_enrolled_runs: dict[int, set[int]] = {}
    for uid, rid in all_user_enrollments:
        if uid not in user_enrolled_runs:
            user_enrolled_runs[uid] = set()
        user_enrolled_runs[uid].add(rid)

    # Build move candidates per enrollment
    move_candidates: dict[int, list[CourseRun]] = {}
    for enrollment in enrolled:
        uid = enrollment.user_id
        enrolled_rids = user_enrolled_runs.get(uid, set())
        candidates = [r for r in all_course_runs if r.id not in enrolled_rids]
        if candidates:  # Only include if there are candidates
            move_candidates[enrollment.id] = candidates

    return render(
        request,
        "courses/course_run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_run": course_run,
            "enrolled": enrolled,
            "available_participants": available_participants,
            "move_candidates": move_candidates,
        },
    )


@login_required
@with_course_context()
def enroll_participant_in_run(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """
    Enroll a participant in a specific course run.

    Expects POST with course_user_id. Creates CourseRunEnrollment.
    Only instructors/staff may perform this action.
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

    # Check if already enrolled
    if CourseRunEnrollment.objects.filter(
        user=course_user.user, course_run=course_run
    ).exists():
        messages.warning(
            request, f"{course_user.user.username} is already enrolled in this run."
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
def remove_participant_from_run(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    enrollment_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """
    Remove a participant from a specific course run.

    Deletes the CourseRunEnrollment. Only instructors/staff may perform this action.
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

    enrollment = get_object_or_404(
        CourseRunEnrollment, id=enrollment_id, course_run=course_run
    )

    username = enrollment.user.username
    enrollment.delete()
    messages.success(request, f"Removed {username} from {course_run.title}.")

    return redirect(
        "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
    )


@login_required
@with_course_context()
def move_participant_between_runs(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    enrollment_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """
    Move a participant from one course run to another.

    Removes the CourseRunEnrollment from the source run and creates one
    in the target run. All test results (TestRegistration/TestResult) are
    preserved because they reference Tests at the course level, not runs.
    Only instructors/staff may perform this action.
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

    source_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    enrollment = get_object_or_404(
        CourseRunEnrollment, id=enrollment_id, course_run=source_run
    )

    target_run_id = request.POST.get("target_run_id")
    if not target_run_id:
        messages.error(request, "No target run selected.")
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    target_run = get_object_or_404(CourseRun, id=target_run_id, course=course)

    # Safety check: don't move to the same run
    if target_run.id == source_run.id:
        messages.error(request, "Cannot move to the same run.")
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    # Safety check: don't enroll in a run they're already in
    if CourseRunEnrollment.objects.filter(
        user=enrollment.user, course_run=target_run
    ).exists():
        messages.error(
            request,
            f"{enrollment.user.username} is already enrolled in {target_run.title}.",
        )
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    username = enrollment.user.username
    target_title = target_run.title

    # Delete enrollment from source run (test results stay intact)
    enrollment.delete()

    # Create enrollment in target run
    CourseRunEnrollment.objects.create(
        user=enrollment.user, course_run=target_run
    )

    messages.success(request, f"Moved {username} to {target_title}.")

    return redirect(
        "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
    )


# ---------------------------------------------------------------------------
# Test registration correction views (walk-in / change test)
# ---------------------------------------------------------------------------


def _participant_user_ids_for_course(course: Course) -> set[int]:
    """Return the set of user IDs that are participants in the given course."""
    return set(
        CourseUser.objects.filter(course=course, is_participant=True)
        .values_list("user_id", flat=True)
    )


@login_required
@with_course_context(require_instructor=True)
def add_walk_in(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    test_date_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """
    Register a walk-in participant for a test on this date.

    Creates a TestRegistration with no result (no score, no pass/fail).
    The participant is chosen from the course participants; the test defaults
    to their next not-yet-passed test.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method != "POST":
        return redirect(
            "courses:record_test_results",
            slug=slug,
            course_run_id=course_run_id,
            test_date_id=test_date_id,
        )

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run_id=course_run_id, course_run__course=course
    )

    participant_id_str = request.POST.get("walk_in_participant")
    if not participant_id_str:
        messages.error(request, "No participant selected.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            course_run_id=course_run_id,
            test_date_id=test_date_id,
        )

    try:
        participant_id = int(participant_id_str)
    except ValueError:
        messages.error(request, "Invalid participant selection.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            course_run_id=course_run_id,
            test_date_id=test_date_id,
        )

    # Validate participant is actually a participant of this course
    if participant_id not in _participant_user_ids_for_course(course):
        messages.error(request, "Selected user is not a participant of this course.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            course_run_id=course_run_id,
            test_date_id=test_date_id,
        )

    from accounts.models import User

    try:
        participant_user = User.objects.get(id=participant_id)
    except User.DoesNotExist:
        messages.error(request, "Participant not found.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            course_run_id=course_run_id,
            test_date_id=test_date_id,
        )

    # Determine which test to register for
    test_id_str = request.POST.get("walk_in_test", "").strip()
    if test_id_str:
        try:
            test = Test.objects.get(id=int(test_id_str), course=course)
        except (ValueError, Test.DoesNotExist):
            messages.error(request, "Invalid test selection.")
            return redirect(
                "courses:record_test_results",
                slug=slug,
                course_run_id=course_run_id,
                test_date_id=test_date_id,
            )
    else:
        # Default to participant's next not-yet-passed test
        default_test = _get_next_not_yet_passed_test(participant_user, course)
        if default_test is None:
            messages.error(
                request,
                "Participant has passed all tests. Please select a test explicitly.",
            )
            return redirect(
                "courses:record_test_results",
                slug=slug,
                course_run_id=course_run_id,
                test_date_id=test_date_id,
            )
        test = default_test

    # Check for duplicate registration
    if TestRegistration.objects.filter(
        user=participant_user, test=test, test_date=test_date
    ).exists():
        messages.warning(
            request,
            f"{participant_user.username} is already registered for "
            f"{test.title} on this date.",
        )
        return redirect(
            "courses:record_test_results",
            slug=slug,
            course_run_id=course_run_id,
            test_date_id=test_date_id,
        )

    # Create the registration
    TestRegistration.objects.create(
        user=participant_user, test=test, test_date=test_date
    )

    messages.success(
        request,
        f"Registered {participant_user.username} for {test.title} on this date.",
    )

    return redirect(
        "courses:record_test_results",
        slug=slug,
        course_run_id=course_run_id,
        test_date_id=test_date_id,
    )


@login_required
@with_course_context(require_instructor=True)
def change_registration_test(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    test_date_id: int,
    registration_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """
    Change which test a registration is for (on the same test date).

    The registration's score, pass/fail, attendance, and notes are preserved.
    Defaults to the participant's next not-yet-passed test if no specific test
    is chosen.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method != "POST":
        return redirect(
            "courses:record_test_results",
            slug=slug,
            course_run_id=course_run_id,
            test_date_id=test_date_id,
        )

    registration = get_object_or_404(
        TestRegistration, id=registration_id, test_date_id=test_date_id
    )

    # Determine which test to change to
    test_id_str = request.POST.get("change_test", "").strip()
    if test_id_str:
        try:
            new_test = Test.objects.get(id=int(test_id_str), course=course)
        except (ValueError, Test.DoesNotExist):
            messages.error(request, "Invalid test selection.")
            return redirect(
                "courses:record_test_results",
                slug=slug,
                course_run_id=course_run_id,
                test_date_id=test_date_id,
            )
    else:
        # Default to participant's next not-yet-passed test
        default_new_test = _get_next_not_yet_passed_test(registration.user, course)
        if default_new_test is None:
            messages.error(
                request,
                "Participant has passed all tests. Please select a test explicitly.",
            )
            return redirect(
                "courses:record_test_results",
                slug=slug,
                course_run_id=course_run_id,
                test_date_id=test_date_id,
            )
        new_test = default_new_test

    # Check for duplicate registration (another registration for same user+test+date)
    if TestRegistration.objects.filter(
        user=registration.user, test=new_test, test_date=registration.test_date
    ).exclude(id=registration.id).exists():
        messages.warning(
            request,
            f"{registration.user.username} is already registered for "
            f"{new_test.title} on this date.",
        )
        return redirect(
            "courses:record_test_results",
            slug=slug,
            course_run_id=course_run_id,
            test_date_id=test_date_id,
        )

    old_test_title = registration.test.title
    registration.test = new_test
    registration.save(update_fields=["test"])

    messages.success(
        request,
        f"Moved {registration.user.username}'s registration from "
        f"{old_test_title} to {new_test.title}.",
    )

    return redirect(
        "courses:record_test_results",
        slug=slug,
        course_run_id=course_run_id,
        test_date_id=test_date_id,
    )


@login_required
@with_course_context()
def test_options_for_participant(
    request: HttpRequest,
    slug: str,
    participant_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponse:
    """
    Return HTML <option> elements for a test dropdown, pre-selecting the
    participant's next not-yet-passed test (if any).

    Used by JavaScript to dynamically populate test selects when a participant
    is chosen on the record-results page.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.headers.get("HX-Request") or request.headers.get(
        "HTTP_X-Requested-With"
    ) == "XMLHttpRequest":
        pass  # AJAX request, return HTML fragment
    elif request.method != "GET":
        from django.http import HttpResponseNotAllowed

        return HttpResponseNotAllowed(["GET"])

    tests = list(Test.objects.filter(course=course).order_by("running_number"))

    from accounts.models import User

    try:
        participant_user = User.objects.get(id=participant_id)
    except (User.DoesNotExist, ValueError):
        return HttpResponse("")

    next_test = _get_next_not_yet_passed_test(participant_user, course)

    options_html = '<option value="">-- Choose a test --</option>\n'
    for test in tests:
        selected = ' selected' if test.id == (next_test.id if next_test else -1) else ""
        options_html += (
            f'<option value="{test.id}"{selected}>{test.title}</option>\n'
        )

    return HttpResponse(options_html)
