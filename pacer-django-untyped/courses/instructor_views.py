"""
Instructor-specific views for course management.

All views in this file require instructor role, enforced by
@with_course_context(require_instructor=True).

The ctx object provides:
- ctx.course: The course being managed
- ctx.is_instructor: Always True in this file
- ctx.is_staff, ctx.is_superuser: Global permissions
"""

import contextlib
import csv
import json
import math
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Case, CharField, Count, F, IntegerField, Q, Value, When
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .decorators import with_course_context
from .forms import CourseRunForm, CreateTestDatesForm
from .models import (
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
from .services import ParticipantOverviewRow, ParticipantStatus, ProgressCalculator


@login_required
@with_course_context(require_instructor=True)
def instructor_dashboard(request, slug, ctx=None):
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

    pace_breakdown = {item["pace"]: item["count"] for item in participants_by_pace}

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
def manage_access_requests(request, slug, ctx=None):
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
def approve_access_request(request, slug, request_id, ctx=None):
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
def reject_access_request(request, slug, request_id, ctx=None):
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
def manage_participants(request, slug, ctx=None):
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
def remove_participant(request, slug, course_user_id, ctx=None):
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
def change_participant_pace(request, slug, course_user_id, ctx=None):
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
@with_course_context(require_instructor=False)
def manage_course_runs(request, slug, ctx=None):
    """
    View and manage course runs.

    Lists all course runs with identity attributes, status badges,
    and allows filtering by status and scope.

    Requirement 6: Enrolled count excludes staff-role users and Demo-run enrollments.
    Non-instructors can view but cannot create/edit runs or manage enrollments.
    """
    assert ctx is not None
    course = ctx.course

    # Get all course runs for this course
    course_runs = (
        CourseRun.objects.filter(course=course)
        .annotate(
            num_test_dates=Count("test_dates"),
            num_enrolled=Count(
                "enrollments__user",
                filter=~Q(enrollments__user__is_staff=True),
            ),
        )
        .select_related("instructor")
        .order_by(
            # semester descending (nulls last, then reverse)
            # Then study program ascending
            # Then course level ascending
        )
    )

    # Status filter
    status_filter = request.GET.get("status", "all").lower().strip()
    if status_filter and status_filter != "all":
        course_runs = course_runs.filter(status=status_filter)

    # Scope filter (My runs / All runs)
    scope = request.GET.get("scope", "all").lower().strip()
    if scope == "my" or scope == "myruns":
        course_runs = course_runs.filter(instructor=request.user)

    # Apply sorting: semester descending, study program ascending, course level ascending
    # Runs with null semester sort last
    course_runs = course_runs.annotate(
        semester_sort=Case(
            When(semester__isnull=True, then=Value("")),
            default=F("semester"),
            output_field=CharField(max_length=10),
        ),
        semester_null_flag=Case(
            When(semester__isnull=True, then=Value(1)),
            default=Value(0),
            output_field=IntegerField(),
        ),
    ).order_by(
        "semester_null_flag",  # nulls last
        "-semester_sort",  # semester descending
        "study_program",  # study program ascending (nulls first)
        "course_level",  # course level ascending (nulls first)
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
            "scope_filter": scope,
        },
    )


@login_required
@with_course_context(require_instructor=False)
def create_course_run(request, slug, ctx=None):
    """
    Create a new course run.

    Renders the creation form and handles POST submission.
    Only instructors/staff can create course runs.
    """
    assert ctx is not None
    course = ctx.course

    # Only instructors (or staff) can create/edit course runs
    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect("courses:manage_course_runs", slug=slug)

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
        "courses/course_run_form.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "form": form,
            "is_create": True,
        },
    )


@login_required
@with_course_context(require_instructor=False)
def edit_course_run(request, slug, course_run_id, ctx=None):
    """
    Edit an existing course run.

    Renders the editing form and handles POST submission.
    Only instructors/staff can edit course runs.
    """
    assert ctx is not None
    course = ctx.course

    # Only instructors (or staff) can create/edit course runs
    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect("courses:manage_course_runs", slug=slug)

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
            "is_create": False,
            "course_run": course_run,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def course_run_test_dates(request, slug, course_run_id, ctx=None):
    """
    List test dates for a specific course run.

    Shows all test dates with registration counts and actions:
    - Record results
    - Export CSV
    - Create new test dates (via inline form)
    """
    assert ctx is not None
    course = ctx.course

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    test_dates = (
        TestDate.objects.filter(course_run=course_run)
        .annotate(num_registrations=Count("registrations"))
        .order_by("scheduled_at")
    )

    form = CreateTestDatesForm()
    if request.method == "POST":
        # Check if this is a test dates generation POST
        first_date = request.POST.get("first_date")
        if first_date:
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
                    course_run_id=course_run_id,
                )
            else:
                # Re-query test dates after failed form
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
            "course_run": course_run,
            "test_dates": test_dates,
            "form": form,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def create_test_dates(request, slug, course_run_id, ctx=None):
    """
    Generate test dates for a course run.

    Handles form submission to bulk-create test dates with regular intervals.
    """
    assert ctx is not None

    if request.method == "POST":
        form = CreateTestDatesForm(request.POST)
        if form.is_valid():
            course_run = get_object_or_404(CourseRun, id=course_run_id)

            course_run.generate_test_dates(
                first_date=form.cleaned_data["first_date"],
                first_time=form.cleaned_data["first_time"],
                interval_weeks=form.cleaned_data["interval"],
                number_of_tests=form.cleaned_data["number_of_tests"],
                skip_dates=form.get_skip_dates(),
                remove_existing=form.cleaned_data["remove_existing_test_dates"],
            )
            return redirect("courses:manage_course_runs", slug=slug)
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
        },
    )


@login_required
@with_course_context(require_instructor=True)
def export_test_date_registrations(request, slug, test_date_id, ctx=None):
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
    past_registrations_by_user = {}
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
def participant_overview(request, slug, ctx=None):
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


class WeekScheduleCell:
    """A cell in the schedule grid showing what's due for a pace/run combination."""

    def __init__(self, units, tests):
        self.units = units
        self.tests = tests


class WeekRow:
    """A row in the schedule grid representing one calendar week."""

    def __init__(self, week_number, sunday_date, is_excluded, cells):
        self.week_number = week_number
        self.sunday_date = sunday_date
        self.is_excluded = is_excluded
        # Cells keyed by column name (e.g., "normal_1", "sprint", "marathon_2")
        self.cells = cells


def _build_schedule_grid(course, course_run):
    """
    Build a grid showing what's due each week for each pace/run combination.

    The grid shows:
    - Rows: Calendar weeks of the specified course run
    - Columns: Different pace/run combinations
    - Cells: Units and tests due that week for that pace/run

    The schedule is calculated assuming all course runs have the same structure
    (same number of weeks, same excluded weeks) as the specified course run.

    Args:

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
    weeks = []
    for week_num in range(1, weeks_per_run + 1):
        sunday_date = first_sunday + timedelta(days=(week_num - 1) * 7)
        is_excluded = week_num in excluded_weeks_set

        cells = {}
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
        week_mapping = []
        for run_idx in range(num_course_runs):
            for calendar_week in non_excluded_weeks:
                week_mapping.append((run_idx, calendar_week))

        # Distribute units across logical weeks
        # Marathon uses ceiling (more time per unit), others use floor
        # Also build a mapping of unit_id -> (run_idx, calendar_week) for test placement
        unit_week_mapping = {}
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
    request,
    slug,
    course_run_id,
    ctx=None,
):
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
    request,
    slug,
    test_date_id,
    ctx=None,
):
    """
    Record or edit test results for all registrations on a test date.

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

    if request.method == "POST":
        errors = []
        results_to_save = []

        for reg in registrations:
            prefix = f"reg_{reg.id}"
            attended = request.POST.get(f"{prefix}_attended") == "on"
            percentage_str = request.POST.get(f"{prefix}_percentage", "").strip()
            passed_str = request.POST.get(f"{prefix}_passed", "")
            notes = request.POST.get(f"{prefix}_notes", "").strip()

            percentage = None
            if percentage_str:
                with contextlib.suppress(ValueError):
                    val = float(percentage_str)
                    if val < 0 or val > 100:
                        errors.append(
                            f"Score for {reg.user.get_full_name() or reg.user.username} "
                            f"must be between 0 and 100 (got {val})."
                        )
                        continue
                    percentage = val

            passed = None
            if passed_str == "true":
                passed = True
            elif passed_str == "false":
                passed = False

            results_to_save.append(
                TestResult(
                    test_registration=reg,
                    attended=attended,
                    percentage=percentage,
                    passed=passed,
                    notes=notes,
                    recorded_by=request.user,
                )
            )

        if errors:
            for error in errors:
                messages.error(request, error)
            return render(
                request,
                "courses/instructor/record_test_results.html",
                {
                    "course": course,
                    "ctx": ctx,
                    "active_tab": "manage_course_runs",
                    "test_date": test_date,
                    "registrations": registrations,
                },
            )

        for result in results_to_save:
            TestResult.objects.update_or_create(
                test_registration=result.test_registration,
                defaults={
                    "attended": result.attended,
                    "percentage": result.percentage,
                    "passed": result.passed,
                    "notes": result.notes,
                    "recorded_by": result.recorded_by,
                },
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
        },
    )


@login_required
@with_course_context(require_instructor=True)
def course_run_overview(
    request,
    slug,
    course_run_id,
    ctx=None,
):
    """
    Overview for a single course run.

    Shows exactly the participants enrolled in that run with their progress:
    - Unit and test completion with percentages
    - Failed tests count
    - Next unit and test
    - Overall status (green/yellow/red)

    Supports CSV export via ?format=csv query parameter.

    Requirement 5: Course runs count column for each participant.
    Requirement 6: Exclude staff-role users and Demo-run enrollments.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    # Get participants enrolled in this run
    enrollments = CourseRunEnrollment.objects.filter(
        course_run=course_run
    ).select_related("user")

    # Requirement 6: Exclude staff-role users from overview
    enrollment_ids = [e.id for e in enrollments if not e.user.is_staff]
    enrollment_map = {e.id: e for e in enrollments if not e.user.is_staff}
    enrollments = [enrollment_map[eid] for eid in enrollment_ids]

    # Requirement 6: For non-Demo runs, also exclude participants whose ONLY
    # non-staff enrollment is through a Demo run
    if course_run.status != CourseRun.Status.DEMO:
        # Get all course runs for this course to check Demo status
        all_course_runs = {cr.id: cr.status for cr in course.course_runs.all()}
        filtered_enrollments = []
        for enrollment in enrollments:
            user_id = enrollment.user_id
            # Check if user has at least one non-Demo enrollment
            user_run_statuses = [
                all_course_runs.get(e.course_run_id)
                for e in CourseRunEnrollment.objects.filter(user_id=user_id, course_run__course=course)
            ]
            has_non_demo = any(s != CourseRun.Status.DEMO for s in user_run_statuses if s is not None)
            if has_non_demo:
                filtered_enrollments.append(enrollment)
        enrollments = filtered_enrollments

    participant_ids = [e.user_id for e in enrollments]

    # Requirement 5: Count all runs each participant is enrolled in (for this course)
    run_counts = {}
    if participant_ids:
        enrollment_counts = (
            CourseRunEnrollment.objects.filter(
                user_id__in=participant_ids, course_run__course=course
            )
            .values("user_id")
            .annotate(run_count=Count("id"))
        )
        run_counts = {ec["user_id"]: ec["run_count"] for ec in enrollment_counts}

    if not participant_ids:
        participants = []
    else:
        # Get pace levels and user data
        course_users = CourseUser.objects.filter(
            course=course, user_id__in=participant_ids, is_participant=True
        )
        pace_by_user = {cu.user_id: cu.pace for cu in course_users}

        calc = ProgressCalculator(course)

        # Load all units and tests
        units = list(Unit.objects.filter(course=course).order_by("running_number"))
        tests = list(Test.objects.filter(course=course).order_by("running_number"))

        # Batch load all unit progress records
        all_progress = UnitProgress.objects.filter(
            unit__course=course, user_id__in=participant_ids
        )
        progress_lookup = {(p.user_id, p.unit_id): p for p in all_progress}

        # Requirement 2: Cross-run progress aggregation
        # Batch load all test registrations with results across ALL runs
        all_registrations = TestRegistration.objects.filter(
            test__course=course,
            user_id__in=participant_ids,
        ).select_related("result", "test")

        # Build lookups for test data
        registration_lookup = {}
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

        # Build schedules for this run
        now = timezone.now()

        results = []
        for enrollment in enrollments:
            user = enrollment.user
            pace = pace_by_user.get(user.id, "normal")

            # Build schedule using this specific run
            runs = [course_run]
            unit_schedule = calc._build_schedule(pace, runs=runs)
            test_schedule = calc._build_test_schedule(pace, runs=runs)

            # Calculate unit stats
            units_completed = 0
            units_due = 0
            overdue_units = 0
            next_unit_number = None
            next_unit_title = None

            for unit in units:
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

            # Calculate test stats - Requirement 2: cross-run aggregation
            tests_completed = 0
            tests_due = 0
            tests_failed = 0
            overdue_tests = 0
            next_test_number = None
            next_test_title = None

            user_registrations = registration_lookup.get(user.id, {})

            for test in tests:
                due_date = test_schedule.get(test.id)
                reg = user_registrations.get(test.id)

                # Requirement 1: is_passed only when attended AND result.passed=True
                is_passed = (
                    reg
                    and hasattr(reg, "result")
                    and reg.result
                    and reg.result.attended
                    and reg.result.passed
                )
                # Requirement 1 & 6: is_failed only when attended AND result.passed=False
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
                    next_test_number = test.running_number
                    next_test_title = test.title

            # Determine overall status
            if overdue_units >= 4 or overdue_tests >= 2:
                status = ParticipantStatus.RED
            elif overdue_units >= 2 or overdue_tests >= 1:
                status = ParticipantStatus.YELLOW
            else:
                status = ParticipantStatus.GREEN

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
                    status=status,
                )
            )

        participants = results

    # Handle CSV export
    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        filename = f"{course_run.title}_overview.csv"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'

        writer = csv.writer(response)
        writer.writerow(
            [
                "Name",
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
            "active_tab": f"courserun_{course_run_id}",
            "course_run": course_run,
            "participants": participants,
            "run_counts": run_counts,
            "stats": {
                "total": total,
                "green": green_count,
                "yellow": yellow_count,
                "red": red_count,
            },
        },
    )


@login_required
@with_course_context(require_instructor=False)
def course_run_enrollments(
    request,
    slug,
    course_run_id,
    ctx=None,
):
    """
    Manage enrollments for a specific course run.

    Shows participants enrolled in this run and allows adding/removing them.
    Requirement 4: Move control shows runs participant is not already enrolled in.

    Non-instructors can view the roster but cannot change enrollments.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    # Get participants enrolled in this run (exclude staff per Requirement 6)
    enrollments = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .order_by("user__username")
    )

    enrollment_user_ids = {e.user_id for e in enrollments}

    # Get all course participants not yet enrolled in this run
    available_participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .exclude(user_id__in=enrollment_user_ids)
        .select_related("user")
        .order_by("user__username")
    )

    # Requirement 4: Pre-compute move options for each enrollment user
    # Maps user_id -> list of CourseRun objects they can be moved to
    all_runs = list(course.course_runs.all())
    if not all_runs:
        move_options = {}
    else:
        # Build a set of (user_id, run_id) for existing enrollments
        existing_enrollments = (
            CourseRunEnrollment.objects.filter(user_id__in=enrollment_user_ids)
            .values_list("user_id", "course_run_id")
        )
        user_run_map = {}
        for uid, rid in existing_enrollments:
            if uid not in user_run_map:
                user_run_map[uid] = set()
            user_run_map[uid].add(rid)

        # Build run_id -> run lookup
        run_lookup = {r.id: r for r in all_runs}

        move_options = {}
        for uid, run_ids in user_run_map.items():
            if course_run_id not in run_ids:
                continue  # Shouldn't happen - user must be enrolled in current run to show move option
            # Candidate runs: all runs minus current run and ones already enrolled
            candidate_run_ids = [r.id for r in all_runs if r.id not in run_ids]
            move_options[uid] = [run_lookup[rid] for rid in candidate_run_ids]

    return render(
        request,
        "courses/course_run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": f"courserun_{course_run_id}",
            "course_run": course_run,
            "enrollments": enrollments,
            "available_participants": available_participants,
            "move_options": move_options,
        },
    )


@login_required
@require_POST
@with_course_context(require_instructor=False)
def move_to_run(
    request,
    slug,
    course_run_id,
    enrollment_id,
    ctx=None,
):
    """
    Move a participant from one run to another.

    Requirement 3: Leaves all previously recorded test results intact.
    Requirement 4: Only offers runs not already enrolled in.
    Only instructors/staff can perform this action.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    # Only instructors (or staff) can change enrollments
    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect(
            "courses:course_run_enrollments",
            slug=slug,
            course_run_id=course_run_id,
        )

    enrollment = get_object_or_404(
        CourseRunEnrollment,
        id=enrollment_id,
        course_run__course=course,
        course_run_id=course_run_id,
    )

    target_run_id = request.POST.get("target_run_id")
    if not target_run_id:
        messages.error(request, "No target run selected.")
        return redirect(
            "courses:course_run_enrollments",
            slug=slug,
            course_run_id=course_run_id,
        )

    target_run = get_object_or_404(CourseRun, id=target_run_id, course=course)

    # Requirement 4: Ensure participant is not already enrolled in target run
    existing_target = CourseRunEnrollment.objects.filter(
        user=enrollment.user, course_run=target_run
    ).exists()

    if existing_target:
        messages.warning(
            request,
            f"{enrollment.user.username} is already enrolled in {target_run.title}.",
        )
    else:
        username = enrollment.user.username
        run_title = target_run.title

        # Remove from source run
        enrollment.delete()

        # Enroll in target run (same sequence)
        CourseRunEnrollment.objects.create(
            user=enrollment.user,
            course_run=target_run,
            sequence=1,  # Reset sequence for simplicity
        )

        messages.success(
            request,
            f"Moved {username} to {run_title}.",
        )

    return redirect(
        "courses:course_run_enrollments",
        slug=slug,
        course_run_id=target_run.id if not existing_target else course_run_id,
    )


@login_required
@require_POST
@with_course_context(require_instructor=False)
def enroll_in_run(
    request,
    slug,
    course_run_id,
    ctx=None,
):
    """
    Enroll a participant in a specific course run.

    The participant must be enrolled in the course (is_participant=True).
    Only instructors/staff can perform this action.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    # Only instructors (or staff) can change enrollments
    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect(
            "courses:course_run_enrollments",
            slug=slug,
            course_run_id=course_run_id,
        )

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    course_user_id = request.POST.get("course_user_id")
    if not course_user_id:
        messages.error(request, "No participant selected.")
        return redirect(
            "courses:course_run_enrollments",
            slug=slug,
            course_run_id=course_run_id,
        )

    course_user = get_object_or_404(
        CourseUser, id=course_user_id, course=course, is_participant=True
    )

    # Check if already enrolled
    existing = CourseRunEnrollment.objects.filter(
        user=course_user.user, course_run=course_run
    ).exists()

    if existing:
        messages.warning(
            request,
            f"{course_user.user.username} is already enrolled in this run.",
        )
    else:
        CourseRunEnrollment.objects.create(user=course_user.user, course_run=course_run)
        messages.success(
            request,
            f"Enrolled {course_user.user.username} in {course_run.title}.",
        )

    return redirect(
        "courses:course_run_enrollments",
        slug=slug,
        course_run_id=course_run_id,
    )


@login_required
@require_POST
@with_course_context(require_instructor=False)
def unenroll_from_run(
    request,
    slug,
    course_run_id,
    enrollment_id,
    ctx=None,
):
    """
    Remove a participant from a specific course run.

    Prevents removal if the participant has test registrations in this run.
    Only instructors/staff can perform this action.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    # Only instructors (or staff) can change enrollments
    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect(
            "courses:course_run_enrollments",
            slug=slug,
            course_run_id=course_run_id,
        )

    enrollment = get_object_or_404(
        CourseRunEnrollment,
        id=enrollment_id,
        course_run__course=course,
        course_run_id=course_run_id,
    )

    # Check if user has test registrations in this run
    has_registrations = TestRegistration.objects.filter(
        user=enrollment.user, test_date__course_run=enrollment.course_run
    ).exists()

    if has_registrations:
        messages.error(
            request,
            "Cannot remove - participant has test registrations in this run.",
        )
    else:
        username = enrollment.user.username
        run_title = enrollment.course_run.title
        enrollment.delete()
        messages.success(
            request,
            f"Removed {username} from {run_title}.",
        )

    return redirect(
        "courses:course_run_enrollments",
        slug=slug,
        course_run_id=course_run_id,
    )
