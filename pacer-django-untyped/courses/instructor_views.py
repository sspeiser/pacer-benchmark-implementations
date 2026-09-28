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
from django.contrib.auth.decorators import login_required
from django.db import models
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
def instructor_dashboard(
    request, slug, ctx = None
):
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

    pace_breakdown = {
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
    request, slug, ctx = None
):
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
    request, slug, request_id, ctx = None
):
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
    request, slug, request_id, ctx = None
):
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
    request, slug, ctx = None
):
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
    request, slug, course_user_id, ctx = None
):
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
    request, slug, course_user_id, ctx = None
):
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
    request, slug, ctx = None
):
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

    course_runs = course_runs.order_by(
        "-semester", "study_program", "course_level"
    )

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
def create_course_run(
    request, slug, ctx = None
):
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
def edit_course_run(
    request, slug, course_run_id, ctx = None
):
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
def course_run_test_dates(
    request, slug, course_run_id, ctx = None
):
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
            "current_run_id": course_run.id,
            "course_run": course_run,
            "test_dates": test_dates,
            "form": CreateTestDatesForm(),
        },
    )


@login_required
@with_course_context(require_instructor=True)
def create_test_dates(
    request, slug, course_run_id, ctx = None
):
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
def export_test_date_registrations(
    request, slug, test_date_id, ctx = None
):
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
    past_registrations_by_user = {}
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
                history_entry["score_percentage"] = past_reg.result.score_percentage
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
    request, slug, ctx = None
):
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


def _build_schedule_grid(
    course, course_run
):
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
    request,
    slug,
    course_run_id,
    ctx = None,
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
            "current_run_id": course_run.id,
            "weeks": weeks,
            "columns": columns,
            "course_run": course_run,
        },
    )


def _get_next_not_yet_passed_test(user, course):
    """
    Get the next not-yet-passed test for a user in a course.

    A passing result is one where the participant attended and was graded as
    having passed. Returns None if the participant has passed all tests.
    """
    from django.db.models import Prefetch

    tests = Test.objects.filter(course=course).order_by("running_number")

    for test in tests:
        # Check if user has a passing result for this test
        registrations = TestRegistration.objects.filter(
            user=user, test=test, test_date__course_run__course=course
        ).select_related("result")

        has_passed = False
        for reg in registrations:
            if hasattr(reg, "result") and reg.result:
                result = reg.result
                # A passing result requires attendance AND a pass grade
                if result.attended and result.passed == True:
                    has_passed = True
                    break

        if not has_passed:
            return test

    return None


@login_required
@with_course_context(require_instructor=True)
def record_test_results(
    request,
    slug,
    test_date_id,
    ctx = None,
):
    """
    Record or edit test results for all registrations on a test date.

    Also supports adding walk-ins and changing registration tests.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run__course=course
    )

    # Get all participants with their next not-yet-passed test for the add participant form
    participant_users = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .select_related("user")
        .order_by("user__last_name", "user__first_name", "user__username")
    )

    # Build data for each participant: user + their next not-yet-passed test id
    participants_with_next_tests = []
    for cu in participant_users:
        nxt = _get_next_not_yet_passed_test(cu.user, course)
        participants_with_next_tests.append({
            "user": cu.user,
            "next_test_id": nxt.id if nxt else None,
        })

    # Get all tests of the course for the test dropdowns
    all_tests = list(Test.objects.filter(course=course).order_by("running_number"))

    registrations = (
        TestRegistration.objects.filter(test_date=test_date)
        .select_related("user", "test", "result")
        .order_by("user__last_name", "user__first_name", "user__username")
    )

    # Also compute next not-yet-passed test for each registration's user
    # so we can populate the default in the change-test select
    registrations_with_next_test = []
    for reg in registrations:
        nxt = _get_next_not_yet_passed_test(reg.user, course)
        reg.next_not_yet_passed_test = nxt
        registrations_with_next_test.append(reg)

    if request.method == "POST":
        parsed = []
        errors = []

        for reg in registrations_with_next_test:
            prefix = f"reg_{reg.id}"
            attended = request.POST.get(f"{prefix}_attended") == "on"
            score_str = request.POST.get(f"{prefix}_score_percentage", "").strip()
            passed_str = request.POST.get(f"{prefix}_passed", "")
            notes = request.POST.get(f"{prefix}_notes", "").strip()

            name = reg.user.get_full_name() or reg.user.username
            score = None
            has_score_change = False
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
                has_score_change = True

            passed = None
            has_passed_change = False
            if passed_str == "true":
                passed = True
                has_passed_change = True
            elif passed_str == "false":
                passed = False
                has_passed_change = True

            parsed.append((reg, attended, score, passed, notes, has_score_change, has_passed_change))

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
                    "registrations": registrations_with_next_test,
                    "participants": participant_users,
                    "participants_with_next_tests": participants_with_next_tests,
                    "all_tests": all_tests,
                },
            )

        for reg, attended, score, passed, notes, has_score_change, has_passed_change in parsed:
            # Build defaults dict with only the fields being updated
            defaults = {
                "attended": attended,
                "notes": notes,
                "recorded_by": request.user,
            }
            
            # Only update score if explicitly changed (requirement 6)
            if has_score_change:
                defaults["score_percentage"] = score
            
            # Only update passed if explicitly changed (requirement 6)
            if has_passed_change:
                defaults["passed"] = passed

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

    # GET request - render the page
    registrations_with_next_test = []
    for reg in registrations:
        nxt = _get_next_not_yet_passed_test(reg.user, course)
        reg.next_not_yet_passed_test = nxt
        registrations_with_next_test.append(reg)

    return render(
        request,
        "courses/instructor/record_test_results.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "test_date": test_date,
            "registrations": registrations_with_next_test,
            "participants": participant_users,
            "participants_with_next_tests": participants_with_next_tests,
            "all_tests": all_tests,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def add_participant_to_test_date(
    request,
    slug,
    test_date_id,
    ctx = None,
):
    """
    Add a walk-in participant to a test date.

    Registers a participant who was not already registered for the chosen
    test on this date. The registration is created with no result recorded.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method != "POST":
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run__course=course
    )

    user_id = request.POST.get("add_user_id")
    test_id = request.POST.get("add_test_id")

    if not user_id or not test_id:
        messages.error(request, "Please select a participant and a test.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    try:
        from django.contrib.auth import get_user_model
        User = get_user_model()
        user = User.objects.get(id=user_id)
    except User.DoesNotExist:
        messages.error(request, "Participant not found.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    # Verify the user is a participant of this course
    if not CourseUser.objects.filter(
        user=user, course=course, is_participant=True
    ).exists():
        messages.error(request, f"{user.username} is not a participant of this course.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    try:
        test = Test.objects.get(id=test_id, course=course)
    except Test.DoesNotExist:
        messages.error(request, "Test not found.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    # Check for duplicate registration (Requirement 9)
    if TestRegistration.objects.filter(
        user=user, test=test, test_date=test_date
    ).exists():
        messages.warning(
            request,
            f"{user.username} is already registered for {test.title} on this date."
        )
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    # Create the registration (no result created)
    TestRegistration.objects.create(
        user=user, test=test, test_date=test_date
    )

    messages.success(
        request,
        f"{user.username} has been registered for {test.title}."
    )

    return redirect(
        "courses:record_test_results",
        slug=slug,
        test_date_id=test_date_id,
    )


@login_required
@with_course_context(require_instructor=True)
def change_registration_test(
    request,
    slug,
    test_date_id,
    ctx = None,
):
    """
    Change which test a registration is for.

    The registration stays on the same test date; only the test changes.
    Any existing result (score, pass/fail, attendance, notes) is preserved.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method != "POST":
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run__course=course
    )

    registration_id = request.POST.get("change_registration_id")
    new_test_id = request.POST.get("change_test_id")

    if not registration_id or not new_test_id:
        messages.error(request, "Please select a registration and a test.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    try:
        registration = TestRegistration.objects.get(
            id=registration_id, test_date=test_date
        )
    except TestRegistration.DoesNotExist:
        messages.error(request, "Registration not found for this test date.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    try:
        new_test = Test.objects.get(id=new_test_id, course=course)
    except Test.DoesNotExist:
        messages.error(request, "Test not found.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    # Check for duplicate registration (Requirement 9)
    if TestRegistration.objects.filter(
        user=registration.user, test=new_test, test_date=test_date
    ).exists():
        messages.warning(
            request,
            f"{registration.user.username} is already registered for {new_test.title} on this date."
        )
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    # Change the test (preserving all existing result data)
    old_test_title = registration.test.title
    registration.test = new_test
    registration.save()

    messages.success(
        request,
        f"Registration for {registration.user.username} was moved from {old_test_title} to {new_test.title}."
    )

    return redirect(
        "courses:record_test_results",
        slug=slug,
        test_date_id=test_date_id,
    )


@login_required
@with_course_context(require_instructor=True)
def course_run_overview(
    request, slug, course_run_id, ctx = None
):
    """
    Overview of a specific course run.

    Shows participants enrolled in this run with their progress data:
    - Unit and test completion with percentages
    - Failed tests count (total test failures)
    - Open failures, days since last attended, registered ahead
    - Overall status (green/yellow/red / On track/Behind/At risk)

    Also shows a next-test summary for each test in the course.

    Supports CSV export via ?format=csv query parameter.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    from .services import ProgressCalculator

    calc = ProgressCalculator(course)
    participants = calc.get_instructor_overview_for_run(course_run_id)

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
                p.units_completed,
                p.units_due,
                f"{p.units_percentage}%",
                p.tests_completed,
                p.tests_due,
                f"{p.tests_percentage}%",
                p.total_test_failures,
                p.open_failures if p.open_failures is not None else "",
                p.days_since_last_attended if p.days_since_last_attended is not None else "",
                "Yes" if p.registered_ahead else "",
                p.status.label,
            ])

        return response

    # Get summary stats for the header
    total = len(participants)
    green_count = sum(1 for p in participants if p.status.name == "GREEN")
    yellow_count = sum(1 for p in participants if p.status.name == "YELLOW")
    red_count = sum(1 for p in participants if p.status.name == "RED")

    # Build next-test summary: for each test, count how many participants have it up next
    # and how many of those are on 2nd+ try (have at least one failed sitting)
    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    
    # Track failed sittings per user per test (already computed in open_failures data)
    # We need to know: for each participant with next_test = test_N, do they have any failures on test_N?
    next_test_summary = []
    for test in tests:
        up_next_count = 0
        second_try_count = 0
        
        for p in participants:
            if p.next_test_number == test.running_number:
                up_next_count += 1
                # Second try means they have at least one failed sitting of this test
                if p.open_failures is not None and p.open_failures > 0:
                    second_try_count += 1
        
        next_test_summary.append({
            "test_number": test.running_number,
            "test_title": test.title,
            "up_next_count": up_next_count,
            "second_try_count": second_try_count,
        })

    return render(
        request,
        "courses/course_run_overview.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "current_run_id": course_run.id,
            "course_run": course_run,
            "participants": participants,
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
def course_run_enrollments(
    request, slug, course_run_id, ctx = None
):
    """
    Manage enrollments for a specific course run.

    Shows participants enrolled in this run with their email.
    Allows enrolling new participants and removing existing ones (instructor/staff only).
    For each enrollment, offers move options to runs not already held (Requirement 4).
    
    Non-instructor participants can view the roster but cannot change enrollments.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    # Get enrolled participants for this run (show all for management)
    enrollments = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .order_by("user__username")
    )

    # Only build mutation-related data if user is instructor/staff
    enrollment_move_options = {}
    available_participants = []
    
    if ctx.is_instructor:
        # Get all course runs for the "move to another run" feature
        all_course_runs = list(CourseRun.objects.filter(course=course).order_by("title"))

        # Build move options per enrollment: runs excluding current run and already-enrolled ones
        for enrollment in enrollments:
            user_enrolled_run_ids = set(
                CourseRunEnrollment.objects.filter(user=enrollment.user, course_run__course=course)
                .values_list("course_run_id", flat=True)
            )
            # Exclude current run and runs already enrolled in
            move_options = [
                r for r in all_course_runs 
                if r.id != course_run.id and r.id not in user_enrolled_run_ids
            ]
            enrollment_move_options[enrollment.id] = move_options

        # Get all course participants who are NOT in this run yet (show all for management)
        all_participants = CourseUser.objects.filter(
            course=course, is_participant=True
        ).values_list("user_id", flat=True)

        enrolled_user_ids = set(enrollment.user_id for enrollment in enrollments)
        available_participants = (
            CourseUser.objects
            .filter(course=course, is_participant=True, user_id__in=all_participants)
            .exclude(user_id__in=enrolled_user_ids)
            .select_related("user")
            .order_by("user__username")
        )

    return render(
        request,
        "courses/course_run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "current_run_id": course_run.id,
            "course_run": course_run,
            "enrollments": enrollments,
            "available_participants": available_participants,
            "enrollment_move_options": enrollment_move_options,
            "can_manage_enrollments": ctx.is_instructor,
        },
    )


@login_required
@with_course_context()
def enroll_in_course_run_from_run(
    request, slug, course_run_id, ctx = None
):
    """
    Enroll a participant in a specific course run.

    The enrollment form is on the course_run_enrollments page.
    Only instructors (or staff) can perform this action.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    # Check instructor permission
    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    if request.method != "POST":
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)
    course_user_id = request.POST.get("course_user_id")

    if not course_user_id:
        messages.error(request, "Please select a participant to enroll.")
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    try:
        course_user = CourseUser.objects.get(
            id=course_user_id, course=course, is_participant=True
        )
    except CourseUser.DoesNotExist:
        messages.error(request, "Participant not found.")
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    # Check if already enrolled
    existing = CourseRunEnrollment.objects.filter(
        user=course_user.user, course_run=course_run
    ).first()

    if existing:
        messages.info(request, f"{course_user.user.username} is already enrolled in this run.")
    else:
        # Determine sequence: max current sequence + 1 for this user
        user_max_seq = CourseRunEnrollment.objects.filter(
            user=course_user.user, course_run__course=course
        ).aggregate(max_seq=Max("sequence"))["max_seq"]
        next_seq = (user_max_seq or 0) + 1

        CourseRunEnrollment.objects.create(
            user=course_user.user,
            course_run=course_run,
            sequence=next_seq,
        )
        messages.success(
            request, f"Enrolled {course_user.user.username} in {course_run.title}."
        )

    return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)


@login_required
@with_course_context()
def remove_from_course_run(
    request, slug, course_run_id, enrollment_id, ctx = None
):
    """
    Remove a participant from a specific course run.
    Only instructors (or staff) can perform this action.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    # Check instructor permission
    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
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
def move_participant_to_run(
    request, slug, course_run_id, enrollment_id, ctx = None
):
    """
    Move a participant from one run to another.
    
    The participant's test results are preserved (Requirement 3).
    Only runs the participant is not already enrolled in are offered as destinations (Requirement 4).
    Only instructors (or staff) can perform this action.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    # Check instructor permission
    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    if request.method != "POST":
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    source_run = get_object_or_404(CourseRun, id=course_run_id, course=course)
    enrollment = get_object_or_404(
        CourseRunEnrollment, id=enrollment_id, course_run=source_run
    )
    
    target_run_id = request.POST.get("target_run_id")
    if not target_run_id:
        messages.error(request, "Please select a run to move to.")
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)
    
    target_run = get_object_or_404(CourseRun, id=target_run_id, course=course)
    
    # Verify participant is not already enrolled in the target run (Requirement 4)
    if CourseRunEnrollment.objects.filter(
        user=enrollment.user, course_run=target_run
    ).exists():
        messages.error(request, f"{enrollment.user.username} is already enrolled in {target_run.title}.")
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)
    
    # Determine sequence for target run
    user_max_seq = CourseRunEnrollment.objects.filter(
        user=enrollment.user, course_run__course=course
    ).aggregate(max_seq=Max("sequence"))["max_seq"]
    next_seq = (user_max_seq or 0) + 1
    
    # Create enrollment in target run
    CourseRunEnrollment.objects.create(
        user=enrollment.user,
        course_run=target_run,
        sequence=next_seq,
    )
    
    # Remove enrollment from source run
    username = enrollment.user.username
    enrollment.delete()
    
    messages.success(request, f"Moved {username} to {target_run.title}.")

    return redirect("courses:course_run_enrollments", slug=slug, course_run_id=source_run.id)


@login_required
@with_course_context(require_instructor=True)
def student_detail(
    request, slug, user_id, ctx = None
):
    """
    Read-only detail page for a specific student.

    Shows the student's whole history across all their course runs in this course:
    - Headline statistics (matching run overview data)
    - Course runs they are enrolled in
    - Unit progress (finished and in-progress)
    - Complete test history (all registrations with results)
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    from django.contrib.auth import get_user_model
    from django.utils import timezone

    User = get_user_model()
    user = get_object_or_404(User, id=user_id)

    # Verify the user is a participant of this course
    course_user = CourseUser.objects.filter(
        user=user, course=course, is_participant=True
    ).first()

    if not course_user:
        return redirect("courses:instructor_dashboard", slug=slug)

    pace = course_user.pace or "normal"
    now = timezone.now()

    # --- Gather statistics directly from models ---

    # 1. Course runs count (all runs including Demo - the spec says "runs they have been part of")
    student_enrollments = (
        CourseRunEnrollment.objects.filter(
            user=user, course_run__course=course
        )
        .exclude(course_run__status=CourseRun.Status.DEMO)
        .select_related("course_run")
        .order_by("sequence")
    )
    course_runs_count = student_enrollments.count()

    # For display: all enrollments including Demo
    all_student_enrollments = (
        CourseRunEnrollment.objects.filter(
            user=user, course_run__course=course
        )
        .select_related("course_run")
        .order_by("sequence")
    )

    # 2. Unit progress counts
    units = list(Unit.objects.filter(course=course).order_by("running_number"))
    all_progress = dict(
        UnitProgress.objects.filter(
            user=user, unit__course=course
        ).values_list("unit_id", "finished_at")
    )

    units_completed = 0
    units_due = len(units)  # All units are eventually due

    for unit in units:
        finished_at = all_progress.get(unit.id)
        if finished_at is not None:
            units_completed += 1

    # Find next unfinished unit
    next_unit_number = None
    next_unit_title = None
    for unit in units:
        if all_progress.get(unit.id) is None:
            next_unit_number = unit.running_number
            next_unit_title = unit.title
            break

    # 3. Test statistics (aggregated across ALL runs)
    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    test_registrations = TestRegistration.objects.filter(
        user=user, test__course=course
    ).select_related("result", "test", "test_date")

    # Group registrations by test_id for aggregation
    regs_by_test = {}
    for reg in test_registrations:
        if reg.test_id not in regs_by_test:
            regs_by_test[reg.test_id] = []
        regs_by_test[reg.test_id].append(reg)

    tests_completed = 0
    tests_failed = 0
    total_test_failures = 0
    open_failures = None
    next_test_number = None
    next_test_title = None
    registered_ahead = False
    days_since_last_attended = None
    latest_attended_date = None

    for test in tests:
        regs = regs_by_test.get(test.id, [])

        # Check if passed (any passing result for this test)
        is_passed = any(
            hasattr(r, "result") and r.result and r.result.passed == True 
            for r in regs
        )

        # Count total failures across all sittings of this test
        for reg in regs:
            if hasattr(reg, "result") and reg.result:
                r = reg.result
                if r.attended and r.passed == False:
                    total_test_failures += 1

                # Track days since last attended
                if r.attended:
                    test_dt = reg.test_date.scheduled_at
                    if latest_attended_date is None or test_dt > latest_attended_date:
                        latest_attended_date = test_dt

        # Register as ahead if any future registration
        for reg in regs:
            if reg.test_date.scheduled_at > now:
                registered_ahead = True

        if is_passed:
            tests_completed += 1
        else:
            # Count failed (any failing result)
            has_failed = any(
                hasattr(r, "result") and r.result 
                and r.result.passed == False and r.result.attended
                for r in regs
            )
            if has_failed:
                tests_failed += 1

        # Track next unpassed test
        if not is_passed and next_test_number is None:
            next_test_number = test.running_number
            next_test_title = test.title

    # Calculate open failures (failures on next test)
    if next_test_number is not None:
        for test in tests:
            if test.running_number == next_test_number:
                next_test_regs = regs_by_test.get(test.id, [])
                open_failures = sum(
                    1 for reg in next_test_regs
                    if hasattr(reg, "result") and reg.result
                    and reg.result.attended and reg.result.passed == False
                )
                break

    # Days since last attended
    if latest_attended_date is not None:
        days_since_last_attended = (now - latest_attended_date).days

    # Determine overall status using same logic as run overview
    # For simplicity, use the progress calculator for this
    from .services import ProgressCalculator
    from .services.progress import ParticipantStatus

    calc = ProgressCalculator(course)
    participant_data = calc.get_instructor_overview()
    overall_status = ParticipantStatus.GREEN  # Default
    
    for p in participant_data:
        if p.user_id == user.id:
            overall_status = p.status
            break

    # If not found (e.g., staff), compute basic status
    if overall_status == ParticipantStatus.GREEN and len(participant_data) == 0:
        # Simple default - could be computed from overdue logic but GREEN is safe default
        pass

    # Build a stats dict for the template
    student_stats = {
        "course_runs_count": course_runs_count,
        "units_completed": units_completed,
        "units_due": units_due if units_due > 0 else 1,  # Avoid division by zero
        "tests_completed": tests_completed,
        "tests_due": len(tests),
        "tests_failed": tests_failed,
        "total_test_failures": total_test_failures,
        "open_failures": open_failures,
        "days_since_last_attended": days_since_last_attended,
        "registered_ahead": registered_ahead,
        "next_test_number": next_test_number,
        "next_test_title": next_test_title,
        "status": overall_status,
    }

    # Compute percentages
    if student_stats["units_due"] > 0:
        student_stats["units_percentage"] = round(
            student_stats["units_completed"] / student_stats["units_due"] * 100
        )
    else:
        student_stats["units_percentage"] = 0

    if student_stats["tests_due"] > 0:
        student_stats["tests_percentage"] = round(
            student_stats["tests_completed"] / student_stats["tests_due"] * 100
        )
    else:
        student_stats["tests_percentage"] = 0

    # --- Unit progress details ---
    from courses.models import UnitProgress as UPModel

    all_progress_detail = UPModel.objects.filter(
        user=user, unit__course=course
    ).select_related("unit").order_by("unit__running_number")

    finished_units = [
        {"unit": p.unit, "finished_at": p.finished_at}
        for p in all_progress_detail
        if p.finished_at is not None
    ]

    in_progress_units = [
        {"unit": p.unit, "started_at": p.started_at}
        for p in all_progress_detail
        if p.finished_at is None and p.started_at is not None
    ]

    # --- Test history (all registrations across all runs) ---
    all_registrations_for_history = (
        TestRegistration.objects.filter(
            user=user, test__course=course
        )
        .select_related("test", "test_date", "test_date__course_run", "result")
        .order_by("-test_date__scheduled_at")
    )

    # Build test sittings list
    test_sittings = []
    for reg in all_registrations_for_history:
        sitting = {
            "registration": reg,
            "test_number": reg.test.running_number,
            "test_title": reg.test.title,
            "test_date": reg.test_date.scheduled_at,
        }

        # Check if result exists (with select_related, we check None)
        result = reg.result  # None if no TestResult exists, due to select_related
        if result is not None:
            sitting["has_result"] = True
            sitting["attended"] = result.attended
            sitting["score_percentage"] = result.score_percentage
            sitting["passed"] = result.passed
            sitting["notes"] = result.notes
        else:
            sitting["has_result"] = False

        test_sittings.append(sitting)

    return render(
        request,
        "courses/student_detail.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "participant_overview",
            "student_user": user,
            "student_stats": student_stats,
            "pace": pace,
            "student_enrollments": all_student_enrollments,
            "finished_units": finished_units,
            "in_progress_units": in_progress_units,
            "test_sittings": test_sittings,
        },
    )