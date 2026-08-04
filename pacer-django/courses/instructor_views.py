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
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, F, Prefetch, Q
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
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
from .services import (
    ProgressCalculator,
    next_not_yet_passed_test,
    next_not_yet_passed_tests_for_users,
)

if TYPE_CHECKING:
    from accounts.models import User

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

    Presents every run of the course in one table, sorted by semester
    descending then study program then course level. A status filter and a
    scope (my runs / all runs) narrow the table; the default shows every run.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    status_filter = request.GET.get("status", "all")
    scope = request.GET.get("scope", "all")

    # The Enrolled count excludes staff-role users and any enrollment made in a
    # Demo run, so neither leaks into a real run's figures.
    course_runs = (
        CourseRun.objects.filter(course=course)
        .select_related("instructor")
        .annotate(
            num_test_dates=Count("test_dates", distinct=True),
            num_enrolled=Count(
                "enrollments",
                filter=Q(enrollments__user__is_staff=False)
                & ~Q(enrollments__course_run__status=CourseRun.RunStatus.DEMO),
                distinct=True,
            ),
        )
    )

    if status_filter in ("active", "completed", "demo"):
        course_runs = course_runs.filter(status=status_filter)

    if scope == "mine":
        course_runs = course_runs.filter(instructor=request.user)

    course_runs = course_runs.order_by(
        F("semester").desc(nulls_last=True),
        F("study_program").asc(nulls_last=True),
        F("course_level").asc(nulls_last=True),
    )

    return render(
        request,
        "courses/manage_course_runs.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_courseruns",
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
    Create a new course run through the in-application form.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if not ctx.is_instructor:
        if request.method == "POST":
            messages.error(request, "Only instructors can change enrollments.")
            return redirect("courses:create_course_run", slug=slug)
        return render(
            request,
            "courses/course_run_form.html",
            {
                "form": CourseRunForm(course=course),
                "course": course,
                "ctx": ctx,
                "active_tab": "manage_courseruns",
                "heading": "Create course run",
                "button_label": "Create course run",
            },
        )

    if request.method == "POST":
        form = CourseRunForm(request.POST, course=course)
        if form.is_valid():
            form.save(course=course)
            messages.success(request, "Course run created.")
            return redirect("courses:manage_course_runs", slug=slug)
    else:
        form = CourseRunForm(course=course)

    return render(
        request,
        "courses/course_run_form.html",
        {
            "form": form,
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_courseruns",
            "heading": "Create course run",
            "button_label": "Create course run",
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
    Edit an existing course run through the in-application form.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if not ctx.is_instructor:
        if request.method == "POST":
            messages.error(request, "Only instructors can change enrollments.")
            return redirect(
                "courses:edit_course_run", slug=slug, course_run_id=course_run_id
            )
        return render(
            request,
            "courses/course_run_form.html",
            {
                "form": CourseRunForm.for_instance(course_run, course=course),
                "course": course,
                "ctx": ctx,
                "active_tab": "manage_courseruns",
                "heading": "Edit course run",
                "button_label": "Save",
            },
        )

    if request.method == "POST":
        form = CourseRunForm(request.POST, instance=course_run, course=course)
        if form.is_valid():
            form.save(course=course, instance=course_run)
            messages.success(request, "Course run updated.")
            return redirect("courses:manage_course_runs", slug=slug)
    else:
        form = CourseRunForm.for_instance(course_run, course=course)

    return render(
        request,
        "courses/course_run_form.html",
        {
            "form": form,
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_courseruns",
            "heading": "Edit course run",
            "button_label": "Save",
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
    Show a run's test dates and offer generating new ones.

    Lists the run's test dates (with recording/export actions) and renders the
    test-date generation form inline, posting to create_test_dates.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(
        CourseRun.objects.prefetch_related(
            Prefetch(
                "test_dates",
                queryset=TestDate.objects.prefetch_related("registrations").order_by(
                    "scheduled_at"
                ),
            )
        ),
        id=course_run_id,
        course=course,
    )

    return render(
        request,
        "courses/course_run_test_dates.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_courseruns",
            "course_run": course_run,
            "test_date_form": CreateTestDatesForm(),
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

    if request.method == "POST":
        form = CreateTestDatesForm(request.POST)
        if form.is_valid():
            course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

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
            "active_tab": "manage_courseruns",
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
@with_course_context(require_instructor=True)
def course_run_overview(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponse:
    """
    Overview of a single course run.

    Shows the run's identity attributes (title, instructor, status) and the
    progress figures of exactly the participants enrolled in this run. The
    same per-participant figures the course-wide overview showed, scoped to
    one run's roster. Supports CSV export via ?format=csv.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(
        CourseRun.objects.select_related("instructor"),
        id=course_run_id,
        course=course,
    )

    from .services import ProgressCalculator

    calc = ProgressCalculator(course)
    # A run's overview lists only non-staff participants, and Demo-run
    # enrollments contribute to no run's overview.
    enrolled_user_ids = list(
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .exclude(user__is_staff=True)
        .exclude(course_run__status=CourseRun.RunStatus.DEMO)
        .values_list("user_id", flat=True)
    )
    participants = calc.get_instructor_overview(user_ids=enrolled_user_ids)

    # Next-test summary: for each test of the course in order, how many of this
    # run's participants have it up next, and of those how many have already
    # failed it at least once (a second-or-later try). A participant who has
    # passed every test has no next test and contributes to no test's count.
    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    next_test_summary = [
        {
            "test": test,
            "up_next": sum(1 for p in participants if p.next_test_id == test.id),
            "second_or_later": sum(
                1
                for p in participants
                if p.next_test_id == test.id and (p.open_failures or 0) > 0
            ),
        }
        for test in tests
    ]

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
            "Earliest Course Run",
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
                p.earliest_course_run or "",
                p.units_completed,
                p.units_due,
                f"{p.units_percentage}%",
                p.tests_completed,
                p.tests_due,
                f"{p.tests_percentage}%",
                p.test_failures_total,
                p.open_failures if p.open_failures is not None else "",
                p.days_since_last_attended
                if p.days_since_last_attended is not None
                else "",
                "✓" if p.registered_ahead else "",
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
            "active_tab": "manage_courseruns",
            "course_run": course_run,
            "participants": participants,
            "next_test_summary": next_test_summary,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def student_detail(
    request: HttpRequest,
    slug: str,
    user_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponse:
    """
    Read-only detail page for a single participant.

    Gathers the participant's whole history in the course into one page: the
    headline statistics the run overview shows, the course runs they are
    enrolled in, the units they have finished and are still working on, and
    their complete test history. It changes nothing; it only shows.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_user = get_object_or_404(
        CourseUser.objects.select_related("user"),
        course=course,
        user_id=user_id,
        is_participant=True,
    )
    student = course_user.user

    from .services import ProgressCalculator

    calc = ProgressCalculator(course)
    overview = calc.get_instructor_overview(user_ids=[student.id])
    stats = overview[0] if overview else None

    # The course runs the participant is enrolled in, with their sequence.
    # Demo-run enrollments contribute to no run's figures, so they are omitted
    # here too, keeping the listed count consistent with the statistics.
    enrollments = list(
        CourseRunEnrollment.objects.filter(
            user=student, course_run__course=course
        )
        .exclude(course_run__status=CourseRun.RunStatus.DEMO)
        .select_related("course_run")
        .order_by("sequence")
    )
    course_runs = [
        {
            "title": e.course_run.title,
            "start_date": e.course_run.start_date,
            "end_date": e.course_run.end_date,
            "status": e.course_run.status,
            "status_display": e.course_run.get_status_display(),
            "sequence": e.sequence,
        }
        for e in enrollments
    ]

    # Unit progress: finished units and started-but-not-finished units.
    progress_records = list(
        UnitProgress.objects.filter(user=student, unit__course=course)
        .select_related("unit")
        .order_by("unit__running_number")
    )
    finished_units = [
        {
            "number": p.unit.running_number,
            "title": p.unit.title,
            "finished_at": p.finished_at,
        }
        for p in progress_records
        if p.finished_at is not None
    ]
    in_progress_units = [
        {
            "number": p.unit.running_number,
            "title": p.unit.title,
            "started_at": p.started_at,
        }
        for p in progress_records
        if p.started_at is not None and p.finished_at is None
    ]

    # Test history: one row per registration, with its recorded result (if
    # any). Results are collected in a lookup dict so a registration without a
    # result maps to None (the reverse one-to-one descriptor would otherwise
    # raise on a missing result).
    registrations = list(
        TestRegistration.objects.filter(user=student, test__course=course)
        .select_related("test", "test_date", "test_date__course_run")
        .order_by("test__running_number", "test_date__scheduled_at")
    )
    results_by_registration = {
        r.test_registration_id: r
        for r in TestResult.objects.filter(
            test_registration_id__in=[reg.id for reg in registrations]
        )
    }
    test_history = [
        {
            "test_number": reg.test.running_number,
            "test_title": reg.test.title,
            "test_date": reg.test_date.scheduled_at,
            "result": results_by_registration.get(reg.id),
        }
        for reg in registrations
    ]

    next_test = None
    if stats is not None and stats.next_test_id is not None:
        next_test = Test.objects.filter(id=stats.next_test_id).first()

    return render(
        request,
        "courses/student_detail.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_courseruns",
            "student": student,
            "pace": course_user.pace,
            "stats": stats,
            "course_runs": course_runs,
            "finished_units": finished_units,
            "in_progress_units": in_progress_units,
            "test_history": test_history,
            "next_test": next_test,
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
    Manage a course run's roster.

    Lists the participants enrolled in the run, offers enrolling course
    participants who are not yet in the run, and removing those who are.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    enrolled = list(
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .order_by("user__last_name", "user__first_name", "user__username")
    )

    enrolled_user_ids = [e.user_id for e in enrolled]
    available_participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .exclude(user_id__in=enrolled_user_ids)
        .select_related("user")
        .order_by("user__username")
    )

    # Compute each enrolled participant's Move to another run candidates: every
    # other run of the course they are not already enrolled in.
    other_runs = list(
        CourseRun.objects.filter(course=course)
        .exclude(id=course_run.id)
        .order_by("title")
    )
    user_run_ids = (
        CourseRunEnrollment.objects.filter(
            user_id__in=enrolled_user_ids, course_run__course=course
        )
        .values_list("user_id", "course_run_id")
    )
    user_enrolled_run_ids: dict[int, set[int]] = defaultdict(set)
    for user_id, run_id in user_run_ids:
        user_enrolled_run_ids[user_id].add(run_id)

    for enrollment in enrolled:
        already = user_enrolled_run_ids.get(enrollment.user_id, set())
        enrollment.move_targets = [
            run for run in other_runs if run.id not in already
        ]

    return render(
        request,
        "courses/course_run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_courseruns",
            "course_run": course_run,
            "enrolled": enrolled,
            "available_participants": available_participants,
        },
    )


@login_required
@with_course_context()
def course_run_enroll(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """
    Enroll a course participant in a course run.

    The participant must be a course participant (CourseUser with
    is_participant=True) and not already enrolled in this run.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    if request.method != "POST":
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
            request, f"Enrolled {course_user.user.username} in {course_run.title}."
        )

    return redirect(
        "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
    )


@login_required
@with_course_context()
def course_run_remove_enrollment(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    enrollment_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """
    Remove a participant from a course run.

    Deletes the CourseRunEnrollment linking the user to this run.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    if request.method != "POST":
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
def course_run_move_enrollment(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    enrollment_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """
    Move a participant from one course run to another.

    The destination must be another run of the same course that the participant
    is not already enrolled in. Moving only re-points the enrollment; previously
    recorded test results stay attached to their test dates and keep counting
    toward the participant's cross-run progress.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    if request.method != "POST":
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)
    enrollment = get_object_or_404(
        CourseRunEnrollment, id=enrollment_id, course_run=course_run
    )

    target_run_id = request.POST.get("target_run_id")
    if not target_run_id:
        messages.error(request, "No target run selected.")
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    target_run = get_object_or_404(CourseRun, id=target_run_id, course=course)

    if target_run.id == course_run.id:
        messages.error(request, "Cannot move a participant to the same run.")
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    already = CourseRunEnrollment.objects.filter(
        user=enrollment.user, course_run=target_run
    ).exists()
    if already:
        messages.warning(
            request,
            f"{enrollment.user.username} is already enrolled in {target_run.title}.",
        )
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    username = enrollment.user.username
    enrollment.course_run = target_run
    enrollment.save()
    messages.success(request, f"Moved {username} to {target_run.title}.")

    return redirect(
        "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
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

    GET: Shows the grid pre-filled with existing results, plus controls to
    add a walk-in participant and to change which test a registration is for.
    POST: Creates or updates TestResult for each registration.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run__course=course
    )

    registrations = list(
        TestRegistration.objects.filter(test_date=test_date)
        .select_related("user", "test", "result")
        .order_by("user__last_name", "user__first_name", "user__username")
    )

    if request.method == "POST":
        # Validate every submitted percentage before saving anything so an
        # invalid score rejects the whole form and leaves stored scores intact.
        errors: list[str] = []
        to_save: list[tuple[TestRegistration, dict[str, object]]] = []

        for reg in registrations:
            prefix = f"reg_{reg.id}"
            attended = request.POST.get(f"{prefix}_attended") == "on"
            percentage_str = request.POST.get(f"{prefix}_percentage", "").strip()
            passed_str = request.POST.get(f"{prefix}_passed", "")
            notes = request.POST.get(f"{prefix}_notes", "").strip()

            percentage: float | None = None
            if percentage_str:
                try:
                    percentage = float(percentage_str)
                except ValueError:
                    errors.append(
                        f"Score for {reg.user.get_full_name() or reg.user.username} "
                        f"must be a number, got '{percentage_str}'."
                    )
                    continue
                if percentage < 0 or percentage > 100:
                    errors.append(
                        f"Score for {reg.user.get_full_name() or reg.user.username} "
                        f"must be between 0 and 100, got {percentage}."
                    )
                    continue

            passed: bool | None = None
            if passed_str == "true":
                passed = True
            elif passed_str == "false":
                passed = False

            to_save.append(
                (
                    reg,
                    {
                        "attended": attended,
                        "percentage": percentage,
                        "passed": passed,
                        "notes": notes,
                    },
                )
            )

        if errors:
            for error in errors:
                messages.error(request, error)
        else:
            for reg, defaults in to_save:
                TestResult.objects.update_or_create(
                    test_registration=reg,
                    defaults={**defaults, "recorded_by": request.user},
                )
            messages.success(request, "Test results saved successfully.")

        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    # Data for the correction controls: every test of the course and every
    # participant, plus each participant's next not-yet-passed test.
    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    participants = list(
        CourseUser.objects.filter(course=course, is_participant=True)
        .select_related("user")
        .order_by("user__username")
    )
    next_test_by_user = next_not_yet_passed_tests_for_users(
        course, [cu.user for cu in participants]
    )

    participant_options = []
    for cu in participants:
        nxt = next_test_by_user.get(cu.user_id)
        participant_options.append(
            {
                "user": cu.user,
                "next_test_id": nxt.id if nxt else "",
            }
        )

    # Each registration's change-test select defaults to that participant's
    # next not-yet-passed test.
    for reg in registrations:
        nxt = next_test_by_user.get(reg.user_id)
        reg.next_test_id = nxt.id if nxt else ""

    default_add_test_id = (
        participant_options[0]["next_test_id"] if participant_options else ""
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
            "tests": tests,
            "participant_options": participant_options,
            "default_add_test_id": default_add_test_id,
        },
    )


def _resolve_registration_test(
    request: HttpRequest, course: Course, user: User
) -> Test | None:
    """
    Resolve the test chosen for a walk-in add or a test change.

    Uses the submitted test id when present; otherwise defaults to the user's
    next not-yet-passed test (None when they have passed every test).

    Args:
        request: The current request whose POST data names the test
        course: The course the test must belong to
        user: The participant being registered or moved

    Returns:
        The resolved Test, or None when no test was chosen and the user has
        no next not-yet-passed test.
    """
    test_id = request.POST.get("test_id", "").strip()
    if not test_id:
        test_id = request.POST.get("test", "").strip()
    if not test_id:
        return next_not_yet_passed_test(course, user)
    try:
        test_id_int = int(test_id)
    except ValueError:
        return None
    return get_object_or_404(Test, id=test_id_int, course=course)


@login_required
@require_POST
@with_course_context(require_instructor=True)
def add_test_registration(
    request: HttpRequest,
    slug: str,
    test_date_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """
    Register a participant (walk-in) for a test on this test date.

    The instructor reconciles the recorded state from the record-results page;
    this is available regardless of the registration deadline and whether the
    test date has already passed. Choosing no test registers the participant
    for their next not-yet-passed test. Never creates or changes a score or
    pass/fail.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run__course=course
    )

    participant_user_id = request.POST.get("participant", "").strip()
    if not participant_user_id:
        messages.error(request, "No participant selected.")
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    course_user = get_object_or_404(
        CourseUser,
        course=course,
        user_id=participant_user_id,
        is_participant=True,
    )
    user = course_user.user

    test = _resolve_registration_test(request, course, user)
    if test is None:
        messages.error(request, "Please choose a test.")
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    existing = TestRegistration.objects.filter(
        user=user, test=test, test_date=test_date
    ).exists()
    if existing:
        messages.warning(
            request,
            f"{user.username} is already registered for {test.title} on this date.",
        )
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    TestRegistration.objects.create(user=user, test=test, test_date=test_date)
    messages.success(request, f"Registered {user.username} for {test.title}.")
    return redirect(
        "courses:record_test_results", slug=slug, test_date_id=test_date_id
    )


@login_required
@require_POST
@with_course_context(require_instructor=True)
def change_test_registration(
    request: HttpRequest,
    slug: str,
    test_date_id: int,
    registration_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """
    Change which test a registration on a test date is for.

    The registration stays on the same test date; only the test changes.
    Choosing no test moves the registration to the participant's next
    not-yet-passed test. Any already-recorded score, pass/fail, attendance
    and note on the registration stay intact.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run__course=course
    )
    registration = get_object_or_404(
        TestRegistration, id=registration_id, test_date=test_date
    )

    test = _resolve_registration_test(request, course, registration.user)
    if test is None:
        messages.error(request, "Please choose a test.")
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    if test.id == registration.test_id:
        messages.warning(
            request,
            f"{registration.user.username} is already registered for "
            f"{test.title} on this date.",
        )
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    existing = (
        TestRegistration.objects.filter(
            user=registration.user, test=test, test_date=test_date
        )
        .exclude(id=registration.id)
        .exists()
    )
    if existing:
        messages.warning(
            request,
            f"{registration.user.username} is already registered for "
            f"{test.title} on this date.",
        )
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    registration.test = test
    registration.save()
    messages.success(
        request, f"Moved {registration.user.username}'s registration to {test.title}."
    )
    return redirect(
        "courses:record_test_results", slug=slug, test_date_id=test_date_id
    )
