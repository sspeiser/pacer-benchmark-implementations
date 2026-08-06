"""
Instructor-specific views for course management.

All views in this file require instructor role, enforced by
@with_course_context(require_instructor=True).

The ctx object provides:
- ctx.course: The course being managed
- ctx.is_instructor: Always True in this file
- ctx.is_staff, ctx.is_superuser: Global permissions
"""

import csv
import json
import math
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Max
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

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
)
from .services import ProgressCalculator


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
@with_course_context(require_instructor=True)
def manage_course_runs(request, slug, ctx=None):
    """
    Course-run list: every run of the course in one sortable table.

    Defaults to showing every run (every status, every instructor). A status
    filter and a scope (my runs / all runs) narrow it.
    """
    assert ctx is not None

    course_runs = (
        CourseRun.objects.filter(course=ctx.course)
        .select_related("instructor")
        .annotate(
            num_test_dates=Count("test_dates", distinct=True),
            num_enrolled=Count("enrollments", distinct=True),
        )
    )

    status_choices = CourseRun.Status.choices
    valid_statuses = {value for value, _ in status_choices}

    status_filter = request.GET.get("status", "all")
    if status_filter in valid_statuses:
        course_runs = course_runs.filter(status=status_filter)
    else:
        status_filter = "all"

    scope = request.GET.get("scope", "all")
    if scope == "mine":
        course_runs = course_runs.filter(instructor_id=ctx.user_id)
    else:
        scope = "all"

    course_runs = course_runs.order_by("-semester", "study_program", "course_level")

    return render(
        request,
        "courses/manage_course_runs.html",
        {
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_runs": course_runs,
            "status_choices": status_choices,
            "status_filter": status_filter,
            "scope": scope,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def create_course_run(request, slug, ctx=None):
    """Create a new course run through an in-application form."""
    assert ctx is not None

    if request.method == "POST":
        form = CourseRunForm(request.POST, course=ctx.course)
        if form.is_valid():
            course_run = form.save(commit=False)
            course_run.course = ctx.course
            course_run.save()
            messages.success(request, "Course run created.")
            return redirect("courses:manage_course_runs", slug=slug)
    else:
        form = CourseRunForm(course=ctx.course)

    return render(
        request,
        "courses/course_run_form.html",
        {
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "form": form,
            "heading": "Create course run",
        },
    )


@login_required
@with_course_context(require_instructor=True)
def edit_course_run(request, slug, course_run_id, ctx=None):
    """Edit an existing course run through an in-application form."""
    assert ctx is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=ctx.course)

    if request.method == "POST":
        form = CourseRunForm(request.POST, instance=course_run, course=ctx.course)
        if form.is_valid():
            form.save()
            messages.success(request, "Course run updated.")
            return redirect("courses:manage_course_runs", slug=slug)
    else:
        form = CourseRunForm(instance=course_run, course=ctx.course)

    return render(
        request,
        "courses/course_run_form.html",
        {
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "form": form,
            "course_run": course_run,
            "heading": "Edit course run",
        },
    )


@login_required
@with_course_context(require_instructor=True)
def course_run_test_dates(request, slug, course_run_id, ctx=None):
    """
    A run's test-dates page.

    Lists the run's test dates and offers recording results, exporting
    registrations, and generating new test dates.
    """
    assert ctx is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=ctx.course)
    test_dates = course_run.test_dates.prefetch_related("registrations").all()

    return render(
        request,
        "courses/course_run_test_dates.html",
        {
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_run": course_run,
            "test_dates": test_dates,
            "form": CreateTestDatesForm(),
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

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=ctx.course)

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
                history_entry["score_percentage"] = past_reg.result.score_percentage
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
                "Course Runs",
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
                    p.course_runs_count,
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

    Supports:
    - Recording grades (existing functionality)
    - Adding walk-in participants who weren't registered
    - Changing a registration's test assignment
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    user_model = get_user_model()
    test_date = get_object_or_404(TestDate, id=test_date_id, course_run__course=course)

    # Get registrations with related data for display and grading
    registrations = (
        TestRegistration.objects.filter(test_date=test_date)
        .select_related("user", "test", "result")
        .order_by("user__last_name", "user__first_name", "user__username")
    )

    # Get all tests for this course (for dropdowns and validation)
    tests = list(Test.objects.filter(course=course).order_by("running_number"))

    # Get all course participants who could be added as walk-ins
    # (including those already registered for other tests on this date)
    course_participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .select_related("user")
        .exclude(user__is_staff=True)
        .order_by("user__username")
    )

    calc = ProgressCalculator(course)

    if request.method == "POST":
        action = request.POST.get("action", "")

        # Handle adding a walk-in registration
        if action == "add_walkin":
            participant_id = request.POST.get("participant_id")
            test_id = request.POST.get("test_id", "")  # May be empty to use default

            if not participant_id:
                messages.error(request, "Participant is required.")
            else:
                try:
                    user = user_model.objects.get(id=participant_id)

                    # Determine which test to register for
                    target_test = None

                    if test_id and test_id.strip():
                        # Use the selected test
                        target_test = get_object_or_404(Test, id=test_id, course=course)
                    else:
                        # Default to next not-yet-passed test
                        target_test = calc.get_next_not_yet_passed_test(user)
                        if target_test is None:
                            messages.error(
                                request,
                                f"{user.username} has no next not-yet-passed test. "
                                "Please select a test.",
                            )
                            return redirect(
                                "courses:record_test_results",
                                slug=slug,
                                test_date_id=test_date_id,
                            )

                    # Check if already registered for this test on this date
                    # (Requirement 9)
                    existing_reg = TestRegistration.objects.filter(
                        user=user, test=target_test, test_date=test_date
                    ).first()

                    if existing_reg:
                        messages.warning(
                            request,
                            f"{user.username} is already registered for {target_test.title} on this date.",
                        )
                    else:
                        # Create the registration (no result yet - walk-in)
                        TestRegistration.objects.create(
                            user=user, test=target_test, test_date=test_date
                        )
                        messages.success(
                            request,
                            f"Registered {user.username} for {target_test.title}.",
                        )

                except user_model.DoesNotExist:
                    messages.error(request, "Participant not found.")

            return redirect(
                "courses:record_test_results",
                slug=slug,
                test_date_id=test_date_id,
            )

        # Handle changing a registration's test
        if action == "change_registration_test":
            reg_id = request.POST.get("registration_id")
            new_test_id = request.POST.get(
                "new_test_id", ""
            )  # May be empty to use default

            if not reg_id:
                messages.error(request, "Registration is required.")
            else:
                try:
                    registration = TestRegistration.objects.get(
                        id=reg_id, test_date=test_date
                    )

                    # Determine which test to change to
                    target_test = None
                    if new_test_id and new_test_id.strip():
                        selected_test = get_object_or_404(
                            Test, id=new_test_id, course=course
                        )
                        # If they're trying to change to the same test, treat as "no selection"
                        # and use next not-yet-passed instead (per spec requirement 4)
                        if selected_test.id == registration.test_id:
                            target_test = calc.get_next_not_yet_passed_test(
                                registration.user
                            )
                        else:
                            target_test = selected_test
                    else:
                        # Default to next not-yet-passed test for the user
                        target_test = calc.get_next_not_yet_passed_test(
                            registration.user
                        )

                    if target_test is None:
                        messages.error(
                            request,
                            f"{registration.user.username} has no next not-yet-passed test. "
                            "Please select a test.",
                        )
                        return redirect(
                            "courses:record_test_results",
                            slug=slug,
                            test_date_id=test_date_id,
                        )

                    # Check for duplicate - user already registered for this new test on this date?
                    existing_reg = (
                        TestRegistration.objects.filter(
                            user=registration.user,
                            test=target_test,
                            test_date=test_date,
                        )
                        .exclude(id=reg_id)
                        .first()
                    )

                    if existing_reg:
                        messages.warning(
                            request,
                            f"{registration.user.username} is already registered for {target_test.title} on this date.",
                        )
                    else:
                        # Update the registration's test (keeping all other data)
                        old_test_title = registration.test.title
                        registration.test = target_test
                        registration.save()

                        messages.success(
                            request,
                            f"Moved {registration.user.username} from {old_test_title} to {target_test.title}.",
                        )

                except TestRegistration.DoesNotExist:
                    messages.error(request, "Registration not found.")

            return redirect(
                "courses:record_test_results",
                slug=slug,
                test_date_id=test_date_id,
            )

        # Handle saving grades (existing functionality)
        parsed = []
        errors = []

        for reg in registrations:
            prefix = f"reg_{reg.id}"
            attended = request.POST.get(f"{prefix}_attended") == "on"
            score_str = request.POST.get(f"{prefix}_score_percentage", "").strip()
            passed_str = request.POST.get(f"{prefix}_passed", "")
            notes = request.POST.get(f"{prefix}_notes", "").strip()

            name = reg.user.get_full_name() or reg.user.username
            score = None
            if score_str:
                try:
                    score = float(score_str.replace(",", "."))
                except ValueError:
                    errors.append(
                        f"{name}: '{score_str}' is not a number. "
                        "Enter a percentage between 0 and 100."
                    )
                    continue
                if not 0 <= score <= 100:
                    errors.append(
                        f"{name}: {score_str} is outside the allowed range. "
                        "Enter a percentage between 0 and 100."
                    )
                    continue

            passed = None
            if passed_str == "true":
                passed = True
            elif passed_str == "false":
                passed = False

            parsed.append((reg, attended, score, passed, notes))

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
                    "tests": tests,
                    "participants": course_participants,
                },
            )

        for reg, attended, score, passed, notes in parsed:
            TestResult.objects.update_or_create(
                test_registration=reg,
                defaults={
                    "attended": attended,
                    "score_percentage": score,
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

    # GET request - show the form with all data for dropdowns
    return render(
        request,
        "courses/instructor/record_test_results.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "test_date": test_date,
            "registrations": registrations,
            "tests": tests,  # All tests for dropdowns
            "participants": course_participants,  # Walk-in candidates
        },
    )


@login_required
@with_course_context(require_instructor=True)
def course_run_overview(request, slug, course_run_id, ctx=None):
    """
    Course run overview showing participants enrolled in this specific run.

    Shows exactly the participants enrolled in this run (not all course participants).
    Each row shows unit-completion and test-completion figures, a Failed count,
    next unit/test, and overall Status badge.

    Excludes staff-role users from participant list.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    # Get enrollments for this specific run with user info, excluding staff users
    enrollments = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .exclude(user__is_staff=True)
        .order_by("user__username")
    )

    participant_ids = [e.user_id for e in enrollments]

    if not participant_ids:
        # No participants enrolled, return empty view
        return render(
            request,
            "courses/course_run_overview.html",
            {
                "course": course,
                "ctx": ctx,
                "active_tab": "manage_course_runs",
                "course_run": course_run,
                "participants": [],
                "stats": {"total": 0},
                "next_test_summary": [],
            },
        )

    # Get pace levels for enrolled participants (excluding staff)
    course_users = CourseUser.objects.filter(
        course=course, user_id__in=participant_ids, is_participant=True
    ).select_related("user")
    pace_by_user = {cu.user_id: cu.pace for cu in course_users}

    # Load all units and tests
    units = list(Unit.objects.filter(course=course).order_by("running_number"))
    tests = list(Test.objects.filter(course=course).order_by("running_number"))

    # Batch load all progress records
    from courses.models import UnitProgress as UnitProgressModel

    all_progress = UnitProgressModel.objects.filter(
        unit__course=course, user_id__in=participant_ids
    )
    progress_lookup = {(p.user_id, p.unit_id): p for p in all_progress}

    # Batch load ALL test registrations with results (across all runs)
    from courses.models import TestRegistration as TestRegModel

    all_registrations = TestRegModel.objects.filter(
        test__course=course,
        user_id__in=participant_ids,
    ).select_related("result", "test", "test_date")

    # Build lookup for most recent registration per (user, test) across ALL runs
    # This is needed to calculate total_test_failures and open_failures
    all_user_registrations = {}  # {user_id: {test_id: [reg1, reg2, ...]}}
    for reg in all_registrations:
        if reg.user_id not in all_user_registrations:
            all_user_registrations[reg.user_id] = {}
        if reg.test_id not in all_user_registrations[reg.user_id]:
            all_user_registrations[reg.user_id][reg.test_id] = []
        all_user_registrations[reg.user_id][reg.test_id].append(reg)

    # Build lookup for latest registration per (user, test) - used for current run stats
    registration_lookup = {}
    for user_id, test_regs in all_user_registrations.items():
        if user_id not in registration_lookup:
            registration_lookup[user_id] = {}
        for test_id, regs in test_regs.items():
            # Keep the most recent registration for each test (by test_date)
            latest = max(
                regs, key=lambda r: r.test_date.scheduled_at if r.test_date else r.registered_at
            )
            registration_lookup[user_id][test_id] = latest

    # Build schedules cache per user based on their enrolled runs (excluding Demo)
    from django.utils import timezone

    now = timezone.now()
    schedule_cache = {}
    test_schedule_cache = {}

    results = []

    for enrollment in enrollments:
        user = enrollment.user
        user_id = user.id

        # Get the runs this user is enrolled in (for pace calculation)
        from courses.models import CourseRunEnrollment as CREModel

        user_enrollments = (
            CREModel.objects.filter(user=user, course_run__course=course)
            .select_related("course_run")
            .order_by("sequence")
        )

        # Separate Demo and non-Demo runs for schedule calculation
        all_runs_list = [e.course_run for e in user_enrollments]
        non_demo_runs = [r for r in all_runs_list if r.status != CourseRun.Status.DEMO]

        # Count of all course runs (including Demo) for display
        course_runs_count = len(all_runs_list)

        pace = pace_by_user.get(user_id, "normal")

        # Use non-Demo runs for schedule calculation to exclude Demo from progression figures
        run_ids = tuple(r.id for r in non_demo_runs) if non_demo_runs else ()
        cache_key = (pace, run_ids)

        if cache_key not in schedule_cache:
            calc = ProgressCalculator(course)
            schedule_cache[cache_key] = calc._build_schedule(pace, runs=non_demo_runs)
            test_schedule_cache[cache_key] = calc._build_test_schedule(
                pace, runs=non_demo_runs
            )

        unit_schedule = schedule_cache[cache_key]
        test_schedule = test_schedule_cache[cache_key]

        user_registrations = registration_lookup.get(user_id, {})
        user_all_regs = all_user_registrations.get(user_id, {})

        # Calculate stats for this participant
        units_completed = 0
        units_due = 0
        overdue_units = 0
        next_unit_number = None
        next_unit_title = None

        for unit in units:
            due_date = unit_schedule.get(unit.id)
            progress = progress_lookup.get((user_id, unit.id))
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

        tests_completed = 0
        tests_due = 0
        tests_failed = 0
        overdue_tests = 0
        next_test_number = None
        next_test_title = None

        for test in tests:
            due_date = test_schedule.get(test.id)
            reg = user_registrations.get(test.id)

            # A test counts as passed or failed only if attended=True
            is_passed = (
                reg
                and hasattr(reg, "result")
                and reg.result
                and reg.result.passed == True
                and reg.result.attended
            )
            is_failed = (
                reg
                and hasattr(reg, "result")
                and reg.result
                and reg.result.passed == False
                and reg.result.attended
            )

            if is_failed:
                tests_failed += 1

            if due_date and due_date <= now:
                tests_due += 1
                if is_passed:
                    tests_completed += 1
                elif not reg or (
                    reg
                    and hasattr(reg, "result")
                    and reg.result
                    and not reg.result.attended
                ):
                    # Not registered OR absent (attended=False) -> overdue
                    overdue_tests += 1

            if not is_passed and next_test_number is None:
                next_test_number = test.running_number
                next_test_title = test.title

        # Calculate NEW metrics for run overview
        # 1. Total test failures - count ALL failed sittings across all runs/tests
        total_test_failures = 0
        open_failures = 0
        last_attended_date = None
        has_future_registration = False

        if user_all_regs:  # Check if user has any registrations (non-empty dict)
            for test_id, regs in user_all_regs.items():
                # Count ALL failed sittings across all tests and all runs
                for reg in regs:
                    result = getattr(reg, "result", None)
                    if result and result.attended and not result.passed:  # Failed sitting
                        total_test_failures += 1

            # Find next test number to count open failures
            next_test_id = None
            for test in tests:
                if test.running_number == next_test_number:
                    next_test_id = test.id
                    break

            # Count failed sittings of the next test (open failures)
            if next_test_id and next_test_id in user_all_regs:
                for reg in user_all_regs[next_test_id]:
                    result = getattr(reg, "result", None)
                    if result and result.attended and not result.passed:  # Failed sitting
                        open_failures += 1

            # Find most recent test attended date (among all registrations where they attended)
            for test_id, regs in user_all_regs.items():
                for reg in regs:
                    result = getattr(reg, "result", None)
                    if result and result.attended:  # They actually took the test
                        test_date = reg.test_date.scheduled_at if reg.test_date else None
                        if test_date:
                            if last_attended_date is None or test_date > last_attended_date:
                                last_attended_date = test_date

            # Check for future registrations (any registration with test_date in the future)
            for test_id, regs in user_all_regs.items():
                for reg in regs:
                    if reg.test_date and reg.test_date.scheduled_at > now:
                        has_future_registration = True
                        break
                if has_future_registration:
                    break

        # Calculate days since last attended (None means never attended)
        if last_attended_date:
            delta = now - last_attended_date
            days_since_last_attended = delta.days
        else:
            # Either no registrations, or no tests they attended
            days_since_last_attended = None

        # Calculate days since last attended
        if last_attended_date:
            delta = now - last_attended_date
            days_since_last_attended = delta.days
        else:
            days_since_last_attended = None  # Never attended a test

        from courses.services.progress import ParticipantStatus as PartStat

        if overdue_units >= 4 or overdue_tests >= 2:
            status = PartStat.RED
        elif overdue_units >= 2 or overdue_tests >= 1:
            status = PartStat.YELLOW
        else:
            status = PartStat.GREEN

        from courses.services.progress import ParticipantOverviewRow

        results.append(
            ParticipantOverviewRow(
                user_id=user.id,
                username=user.username,
                first_name=user.first_name,
                last_name=user.last_name,
                email=user.email,
                pace=pace_by_user.get(user_id, "normal"),
                earliest_course_run=None,  # Not relevant for run-scoped overview
                course_runs_count=course_runs_count,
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
                total_test_failures=total_test_failures,
                open_failures=open_failures if next_test_number else None,
                days_since_last_attended=days_since_last_attended,
                has_future_registration=has_future_registration,
            )
        )

    total = len(results)
    green_count = sum(1 for p in results if p.status.name == "GREEN")
    yellow_count = sum(1 for p in results if p.status.name == "YELLOW")
    red_count = sum(1 for p in results if p.status.name == "RED")

    # Calculate next-test summary for this run's participants
    # For each test, count how many have it as their next test and how many are on 2nd+ try
    participant_next_test_map = {}  # {user_id: (test_number, has_failed_it)}
    for p in results:
        if p.next_test_number:
            # Check if they've failed this test at least once
            user_id = p.user_id
            next_test_num = p.next_test_number

            # Find the test object
            target_test = None
            for t in tests:
                if t.running_number == next_test_num:
                    target_test = t
                    break

            has_failed_next = False
            if user_id in all_user_registrations and target_test:
                regs_list = all_user_registrations[user_id].get(target_test.id, [])
                for reg in regs_list:
                    result = getattr(reg, "result", None)
                    if result and result.attended and not result.passed:  # Failed sitting
                        has_failed_next = True
                        break

            participant_next_test_map[user_id] = (next_test_num, has_failed_next)

    # Build next-test summary: for each test, count up-next and 2nd+ try counts
    next_test_summary = []
    for test in tests:
        up_next_count = 0
        second_plus_try_count = 0
        for user_id, (next_num, has_failed) in participant_next_test_map.items():
            if next_num == test.running_number:
                up_next_count += 1
                if has_failed:
                    second_plus_try_count += 1

        next_test_summary.append({
            "test": test,
            "up_next": up_next_count,
            "second_plus_try": second_plus_try_count,
        })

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
            "next_test_summary": next_test_summary,
        },
    )


@login_required
@with_course_context()
def course_run_enrollments(request, slug, course_run_id, ctx=None):
    """
    Manage enrollments for a specific course run.

    Shows participants enrolled in this run and allows:
    - Enrolling new participants from the course
    - Removing participants from the run
    - Moving participants to another run
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    # Get all other course runs for this course (potential move targets)
    other_course_runs = (
        CourseRun.objects.filter(course=course)
        .exclude(id=course_run.id)
        .exclude(status=CourseRun.Status.DEMO)
        .order_by("start_date")
    )

    # Get enrollments for this specific run with user info
    enrolled_users = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .order_by("user__username")
    )

    # Get participants who are NOT yet in this run
    # Must be course participants, not staff, and not already enrolled
    potential_enrollees = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .select_related("user")
        .exclude(user__is_staff=True)
        .exclude(
            user_id__in=CourseRunEnrollment.objects.filter(
                course_run=course_run
            ).values("user_id")
        )
        .order_by("user__username")
    )

    calc = ProgressCalculator(course)

    if request.method == "POST":
        # Check if user is instructor or staff - only they can change enrollments
        if not ctx.is_instructor and not ctx.is_staff:
            messages.error(request, "Only instructors can change enrollments.")
            return redirect(
                "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
            )

        # Handle enrollment or removal or move
        action = request.POST.get("action")

        if action == "enroll":
            course_user_id = request.POST.get("course_user_id")
            if course_user_id:
                try:
                    course_user = CourseUser.objects.get(
                        id=course_user_id, course=course, is_participant=True
                    )
                    # Create enrollment (sequence will be auto-calculated)
                    max_sequence = (
                        CourseRunEnrollment.objects.filter(
                            user=course_user.user, course_run=course_run
                        ).aggregate(Max("sequence"))["sequence__max"]
                        or 0
                    )

                    CourseRunEnrollment.objects.create(
                        user=course_user.user,
                        course_run=course_run,
                        sequence=max_sequence + 1,
                    )
                    messages.success(
                        request,
                        f"Enrolled {course_user.user.username} in {course_run.title}.",
                    )
                except CourseUser.DoesNotExist:
                    pass

        elif action == "remove":
            enrollment_id = request.POST.get("enrollment_id")
            if enrollment_id:
                try:
                    enrollment = CourseRunEnrollment.objects.get(
                        id=enrollment_id, course_run=course_run
                    )
                    username = enrollment.user.username
                    enrollment.delete()
                    messages.success(
                        request, f"Removed {username} from {course_run.title}."
                    )
                except CourseRunEnrollment.DoesNotExist:
                    pass

        elif action == "move":
            enrollment_id = request.POST.get("enrollment_id")
            target_run_id = request.POST.get("target_run_id")
            if enrollment_id and target_run_id:
                try:
                    enrollment = CourseRunEnrollment.objects.get(
                        id=enrollment_id, course_run=course_run
                    )
                    username = enrollment.user.username

                    # Check that the user is not already enrolled in the target run
                    if CourseRunEnrollment.objects.filter(
                        user=enrollment.user, course_run_id=target_run_id
                    ).exists():
                        messages.warning(
                            request,
                            f"{username} is already enrolled in the target run.",
                        )
                    else:
                        # Get the target run title for the success message
                        target_run = CourseRun.objects.get(id=target_run_id)

                        # Delete from current run and create new enrollment in target run
                        # This preserves test results since they're linked to tests, not runs
                        enrollment.delete()

                        max_sequence = (
                            CourseRunEnrollment.objects.filter(
                                user=enrollment.user, course_run_id=target_run_id
                            ).aggregate(Max("sequence"))["sequence__max"]
                            or 0
                        )

                        CourseRunEnrollment.objects.create(
                            user=enrollment.user,
                            course_run_id=target_run_id,
                            sequence=max_sequence + 1,
                        )
                        messages.success(
                            request, f"Moved {username} to {target_run.title}."
                        )
                except (CourseRunEnrollment.DoesNotExist, CourseRun.DoesNotExist):
                    pass

        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    # Calculate display names for potential enrollees
    # We need to annotate with the formatted display string

    # Build list of options with display name pre-formatted
    enrollee_options = []
    for cu in potential_enrollees:
        username = cu.user.username
        email = cu.user.email
        enrollee_options.append(
            {
                "id": cu.id,
                "display": f"{username} ({email})",
            }
        )

    # For each enrolled user, find which other runs they're not enrolled in (for move targets)
    # Also count total course runs for display
    user_move_targets = {}
    course_runs_count_by_user = {}
    for enrollment in enrolled_users:
        user_id = enrollment.user.id
        if user_id not in user_move_targets:
            # Get all course runs this user is already enrolled in (including Demo)
            user_run_ids = CourseRunEnrollment.objects.filter(
                user=enrollment.user
            ).values_list("course_run_id", flat=True)

            # Count of all course runs for this user
            course_runs_count_by_user[user_id] = len(list(user_run_ids))

            # Find other non-Demo runs they're NOT enrolled in (for move targets)
            available_runs = [
                r
                for r in other_course_runs
                if r.id
                not in list(
                    CourseRunEnrollment.objects.filter(
                        user=enrollment.user
                    ).values_list("course_run_id", flat=True)
                )
            ]
            user_move_targets[user_id] = available_runs

    return render(
        request,
        "courses/course_run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_run": course_run,
            "enrolled_users": enrolled_users,
            "potential_enrollees": enrollee_options,
            "target_runs_for_user": user_move_targets,
            "course_runs_count_by_user": course_runs_count_by_user,
        },
    )
