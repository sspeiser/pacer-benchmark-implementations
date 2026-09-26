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

    Enrollment counts exclude:
    - Staff-role users (is_staff, is_superuser, or CourseUser.is_instructor=True)
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    # Get user IDs who have staff role - these should never appear in counts
    from django.contrib.auth import get_user_model
    User = get_user_model()
    
    staff_user_ids = set(
        User.objects.filter(is_staff=True).values_list("id", flat=True)
    )
    superuser_ids = set(
        User.objects.filter(is_superuser=True).values_list("id", flat=True)
    )
    instructor_user_ids = set(
        CourseUser.objects.filter(
            course=course, is_instructor=True
        ).values_list("user_id", flat=True)
    )
    excluded_user_ids = staff_user_ids | superuser_ids | instructor_user_ids

    course_runs = (
        CourseRun.objects.filter(course=course)
        .select_related("instructor")
        .annotate(
            num_test_dates=Count("test_dates", distinct=True),
        )
    )

    # For enrollment count, we need to exclude staff users
    if excluded_user_ids:
        course_runs = course_runs.annotate(
            num_enrolled=Count(
                "enrollments",
                distinct=True,
                filter=~models.Q(enrollments__user_id__in=excluded_user_ids)
            )
        )
    else:
        course_runs = course_runs.annotate(
            num_enrolled=Count("enrollments", distinct=True)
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
            "course": course,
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
            "weeks": weeks,
            "columns": columns,
            "course_run": course_run,
        },
    )


def _get_next_not_yet_passed_test(user, course):
    """
    Find the next not-yet-passed test for a participant.

    This is the lowest-numbered test in the course for which the participant
    has no recorded passing result. A passing result requires attendance and
    passed=True.

    Args:
        user: The participant user
        course: The course object

    Returns:
        Test object or None if all tests are passed or no tests exist
    """
    from courses.models import Test, TestRegistration

    tests = list(Test.objects.filter(course=course).order_by("running_number"))

    for test in tests:
        # Check if user has a passing result for this test
        reg = TestRegistration.objects.filter(
            user=user, test=test
        ).select_related("result").first()

        is_passed = (
            reg is not None
            and hasattr(reg, "result")
            and reg.result is not None
            and reg.result.attended == True
            and reg.result.passed == True
        )

        if not is_passed:
            return test

    # All tests are passed
    return None


def _build_next_tests_context(registrations, available_to_add, course):
    """
    Build context dict for next-test lookups used in change-test and add-form dropdowns.

    Returns a dict with keys:
        - next_test_by_user_id: {user_id: Test object or None}
        - next_test_for_add: {user_id: Test object or None}
    """
    # Build next-not-yet-passed test lookup for each registration'schange-dropdown default
    # Map user_id -> test object (or None)
    next_test_by_user_id = {}
    for reg in registrations:
        if reg.user_id not in next_test_by_user_id:
            next_test_by_user_id[reg.user_id] = _get_next_not_yet_passed_test(
                reg.user, course
            )

    # Build next-not-yet-passed test lookup for each available-to-add participant
    next_test_for_add = {}
    for cu in available_to_add:
        next_test_for_add[cu.user_id] = _get_next_not_yet_passed_test(cu.user, course)

    return {
        "next_test_by_user_id": next_test_by_user_id,
        "next_test_for_add": next_test_for_add,
    }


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

    Also supports adding walk-in participants and changing registration tests.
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

    # Get all course participants for the add-walk-in select
    all_participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .select_related("user")
        .order_by("user__username")
    )

    # Get participant IDs who are already registered for this test date
    registered_user_ids = set(
        TestRegistration.objects.filter(test_date=test_date).values_list(
            "user_id", flat=True
        )
    )

    # Available participants to add (not yet registered for this date)
    available_to_add = [
        cu for cu in all_participants
        if cu.user_id not in registered_user_ids
    ]

    # Get all tests in the course for dropdowns
    course_tests = list(Test.objects.filter(course=course).order_by("running_number"))

    if request.method == "POST":
        # Handle "Add participant" (walk-in) action
        add_action = request.POST.get("add_participant")
        if add_action:
            new_user_id = request.POST.get("add_user_id")
            new_test_id = request.POST.get("add_test_id")

            if new_user_id:
                new_user = get_object_or_404(
                    CourseUser, user_id=new_user_id, course=course, is_participant=True
                )

                # Determine which test to register for
                if new_test_id:
                    target_test = get_object_or_404(Test, id=new_test_id, course=course)
                else:
                    # Default to next not-yet-passed test
                    target_test = _get_next_not_yet_passed_test(new_user.user, course)
                    if target_test is None:
                        # No default available - need to pick one explicitly
                        messages.error(
                            request,
                            f"No default test available for {new_user.user.username}. "
                            "Please select a specific test."
                        )
                        _build_next_tests_context(registrations, available_to_add, course)
                        return render(
                            request,
                            "courses/instructor/record_test_results.html",
                            {
                                "course": course,
                                "ctx": ctx,
                                "active_tab": "manage_course_runs",
                                "test_date": test_date,
                                "registrations": registrations,
                                "available_to_add": available_to_add,
                                "course_tests": course_tests,
                                **_build_next_tests_context(registrations, available_to_add, course),
                            },
                        )

                # Check for duplicate registration
                existing = TestRegistration.objects.filter(
                    user=new_user.user, test=target_test, test_date=test_date
                ).first()

                if existing:
                    messages.error(
                        request,
                        f"{new_user.user.username} is already registered for "
                        f"{target_test.title} on this date."
                    )
                else:
                    new_reg = TestRegistration.objects.create(
                        user=new_user.user, test=target_test, test_date=test_date
                    )
                    messages.success(
                        request,
                        f"Registered {new_user.user.username} for {target_test.title}."
                    )
                    # Reload registrations to include the new one
                    registrations = (
                        TestRegistration.objects.filter(test_date=test_date)
                        .select_related("user", "test", "result")
                        .order_by("user__last_name", "user__first_name", "user__username")
                    )
                    # Update available participants
                    registered_user_ids = set(
                        TestRegistration.objects.filter(test_date=test_date).values_list(
                            "user_id", flat=True
                        )
                    )
                    available_to_add = [
                        cu for cu in all_participants
                        if cu.user_id not in registered_user_ids
                    ]
            # Re-render after add action (don't save grades)
            next_tests_ctx = _build_next_tests_context(registrations, available_to_add, course)
            return render(
                request,
                "courses/instructor/record_test_results.html",
                {
                    "course": course,
                    "ctx": ctx,
                    "active_tab": "manage_course_runs",
                    "test_date": test_date,
                    "registrations": registrations,
                    "available_to_add": available_to_add,
                    "course_tests": course_tests,
                    **next_tests_ctx,
                },
            )

        # Handle "Change test" action for any registration
        change_test_reg_id = None
        for key in request.POST.keys():
            if key.startswith("change_test_for_"):
                change_test_reg_id = request.POST[key]
                break

        if change_test_reg_id:
            reg_id = change_test_reg_id
            new_test_id_key = f"change_select_{reg_id}"
            new_test_id = request.POST.get(new_test_id_key)

            if reg_id and new_test_id:
                reg = get_object_or_404(
                    TestRegistration, id=reg_id, test_date=test_date
                )
                target_test = get_object_or_404(Test, id=new_test_id, course=course)

                # Check for duplicate registration (exclude current registration)
                existing = TestRegistration.objects.filter(
                    user=reg.user, test=target_test, test_date=test_date
                ).exclude(id=reg.id).first()

                if existing:
                    messages.error(
                        request,
                        f"{reg.user.username} is already registered for "
                        f"{target_test.title} on this date."
                    )
                else:
                    old_test_title = reg.test.title
                    reg.test = target_test
                    reg.save()
                    messages.success(
                        request,
                        f"Moved {reg.user.username}'s registration from "
                        f"{old_test_title} to {target_test.title}."
                    )
                    # Reload registrations
                    registrations = (
                        TestRegistration.objects.filter(test_date=test_date)
                        .select_related("user", "test", "result")
                        .order_by("user__last_name", "user__first_name", "user__username")
                    )

            # Re-render after change test action (don't save grades)
            next_tests_ctx = _build_next_tests_context(registrations, available_to_add, course)
            return render(
                request,
                "courses/instructor/record_test_results.html",
                {
                    "course": course,
                    "ctx": ctx,
                    "active_tab": "manage_course_runs",
                    "test_date": test_date,
                    "registrations": registrations,
                    "available_to_add": available_to_add,
                    "course_tests": course_tests,
                    **next_tests_ctx,
                },
            )

        # Handle grade saving (only if no add/change action was triggered)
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
            next_tests_ctx = _build_next_tests_context(registrations, available_to_add, course)
            return render(
                request,
                "courses/instructor/record_test_results.html",
                {
                    "course": course,
                    "ctx": ctx,
                    "active_tab": "manage_course_runs",
                    "test_date": test_date,
                    "registrations": registrations,
                    "available_to_add": available_to_add,
                    "course_tests": course_tests,
                    **next_tests_ctx,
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

    # Build next-not-yet-passed test lookup for each registration'schange-dropdown default
    # Map user_id -> test object (or None)
    next_tests_ctx = _build_next_tests_context(registrations, available_to_add, course)

    return render(
        request,
        "courses/instructor/record_test_results.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "test_date": test_date,
            "registrations": registrations,
            "available_to_add": available_to_add,
            "course_tests": course_tests,
            **next_tests_ctx,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def course_run_overview(
    request, slug, course_run_id, ctx = None
):
    """
    Overview of a specific course run.

    Shows participants enrolled in this specific run with their progress data,
    unit/test completion, failed tests count, next unit/test, and status badge.

    Excludes:
    - Staff-role users (CourseUser.is_instructor=True)
    - Demo-run enrollments from appearing on Active or Completed run overviews

    Test results are aggregated across ALL runs the participant is enrolled in,
    not just this specific run.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    from courses.services.progress import ParticipantStatus, ParticipantOverviewRow
    from courses.models import UnitProgress, TestRegistration as TR

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    # Get user IDs who have staff role (is_staff, is_superuser, or CourseUser.is_instructor)
    # These should never appear on any run's overview
    from django.contrib.auth import get_user_model
    User = get_user_model()
    
    # Staff/superusers can access admin site - exclude from all overviews
    staff_user_ids = set(
        User.objects.filter(is_staff=True).values_list("id", flat=True)
    )
    superuser_ids = set(
        User.objects.filter(is_superuser=True).values_list("id", flat=True)
    )
    # Course instructors - also excluded
    instructor_user_ids = set(
        CourseUser.objects.filter(
            course=course, is_instructor=True
        ).values_list("user_id", flat=True)
    )
    # All staff-role users (union of all three sets)
    excluded_user_ids = staff_user_ids | superuser_ids | instructor_user_ids

    # Get all enrollments for this run, excluding staff users
    enrollments = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .exclude(user_id__in=excluded_user_ids)
        .select_related("user")
        .order_by("user__last_name", "user__first_name", "user__username")
    )

    # Get participant user IDs enrolled in this run
    participant_user_ids = [e.user_id for e in enrollments]

    # Get all participants in the course (needed for pace info)
    course_participants = (
        CourseUser.objects.filter(
            course=course, is_participant=True, user_id__in=participant_user_ids
        )
        .select_related("user")
    )
    pace_by_user = {cu.user_id: cu.pace for cu in course_participants}

    # Get all units and tests for the course
    units = list(Unit.objects.filter(course=course).order_by("running_number"))
    tests = list(Test.objects.filter(course=course).order_by("running_number"))

    # Count runs per participant (across all non-Demo enrollments, excluding staff)
    # This is the "Course runs" count - same value on every run's overview
    course_runs_counts = {}
    if participant_user_ids:
        # For each participant, count how many non-Demo runs they're enrolled in
        user_enrollment_counts = (
            CourseRunEnrollment.objects.filter(
                user_id__in=participant_user_ids,
                course_run__course=course,
                course_run__status__in=[CourseRun.Status.ACTIVE, CourseRun.Status.COMPLETED]
            )
            .exclude(user_id__in=excluded_user_ids)
            .values("user_id")
            .annotate(count=models.Count("id", distinct=True))
        )
        course_runs_counts = {item["user_id"]: item["count"] for item in user_enrollment_counts}

    # Batch load unit progress
    if participant_user_ids:
        all_progress = UnitProgress.objects.filter(
            unit__course=course, user_id__in=participant_user_ids
        )
        progress_lookup = {(p.user_id, p.unit_id): p for p in all_progress}

        # Batch load test registrations with results - ACROSS ALL RUNS
        # This is key for cross-run aggregation: we get ALL registrations for these users
        all_registrations = TR.objects.filter(
            test__course=course,
            user_id__in=participant_user_ids,
        ).select_related("result", "test", "test_date")

        # Aggregate results by test - keep the best/latest result per user per test
        registration_lookup = {}
        for reg in all_registrations:
            if reg.user_id not in registration_lookup:
                registration_lookup[reg.user_id] = {}
            existing = registration_lookup[reg.user_id].get(reg.test_id)
            # Keep the most recent registration/result for each test
            if existing is None or (reg.test_date and existing.test_date and
                                    reg.test_date.scheduled_at > existing.test_date.scheduled_at):
                registration_lookup[reg.user_id][reg.test_id] = reg
    else:
        progress_lookup = {}
        registration_lookup = {}
        course_runs_counts = {}

    from django.utils import timezone as dt_timezone
    now = dt_timezone.now()
    calc = ProgressCalculator(course)

    results = []
    for enrollment in enrollments:
        user = enrollment.user
        pace = pace_by_user.get(user.id, "normal") or "normal"

        # Get course_runs_count for this participant (across all non-Demo runs)
        user_course_runs_count = course_runs_counts.get(user.id, 0)

        # Build schedule for this single run (for due dates)
        unit_schedule = calc._build_schedule(pace, runs=[course_run])
        test_schedule = calc._build_test_schedule(pace, runs=[course_run])

        # Calculate unit stats using the schedule for THIS run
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

        # Calculate test stats - these are aggregated across ALL runs
        tests_completed = 0
        tests_due = 0
        tests_failed = 0
        overdue_tests = 0
        next_test_number = None
        next_test_title = None

        user_registrations = registration_lookup.get(user.id, {})

        for test in tests:
            due_date = test_schedule.get(test.id)
            reg = user_registrations.get(test.id)  # Best result across all runs

            # A test counts as failed only when attended=True AND passed=False
            # (not when absent or ungraded)
            is_passed = reg and hasattr(reg, "result") and reg.result and reg.result.passed == True
            is_failed = (reg and hasattr(reg, "result") and reg.result 
                        and reg.result.attended == True 
                        and reg.result.passed == False)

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
                course_runs_count=user_course_runs_count,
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

    # Handle CSV export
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
            "Course Runs",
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

        for p in results:
            writer.writerow([
                p.display_name,
                p.username,
                p.email,
                p.pace,
                p.course_runs_count,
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

    # Get summary stats (counts exclude staff and demo enrollments)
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
        },
    )


@login_required
@with_course_context()
def course_run_enrollments(
    request, slug, course_run_id, ctx = None
):
    """
    Enrollment management page for a specific course run.

    Lists participants enrolled in this run. Instructors can enroll/remove/move.
    Non-instructors can view the roster but are told they cannot change it.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    # Get enrolled participants
    enrollments_qs = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .order_by("user__last_name", "user__first_name", "user__username")
    )

    # Get all course participants not in this run (for enrollment select)
    enrolled_user_ids = set(e.user_id for e in enrollments_qs)
    available_participants = (
        CourseUser.objects.filter(
            course=course,
            is_participant=True,
        ).exclude(
            user_id__in=enrolled_user_ids
        ).select_related("user").order_by("user__username")
    )

    # Get all runs for this course (for move dropdown)
    all_runs = CourseRun.objects.filter(course=course).order_by("-start_date")
    all_runs_by_id = {run.id: run for run in all_runs}

    # Get set of all run IDs each user is already enrolled in
    from collections import defaultdict
    user_enrolled_run_ids = defaultdict(set)
    for enrollment in enrollments_qs:
        # Get all runs this user is enrolled in (for the course)
        user_run_ids = set(
            CourseRunEnrollment.objects.filter(
                user=enrollment.user, course_run__course=course
            ).values_list("course_run_id", flat=True)
        )
        user_enrolled_run_ids[enrollment.user_id] = user_run_ids

    # Enrich enrollments with move candidate runs
    enrollments = []
    for enrollment in enrollments_qs:
        user_run_ids = user_enrolled_run_ids.get(enrollment.user_id, set())
        # Candidate runs are all runs minus those the user is already enrolled in
        candidate_runs = [
            all_runs_by_id[rid]
            for rid in all_runs_by_id
            if rid not in user_run_ids
        ]
        enrollment.move_candidate_runs = candidate_runs
        enrollments.append(enrollment)

    return render(
        request,
        "courses/course_run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_run": course_run,
            "enrollments": enrollments,
            "available_participants": available_participants,
            "all_runs": all_runs_by_id.values(),
        },
    )


@login_required
@with_course_context()
def enroll_participant_in_run(
    request, slug, course_run_id, ctx = None
):
    """
    Enroll a participant in this course run.

    Only instructors can perform this action.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method != "POST":
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    course_user_id = request.POST.get("course_user_id")
    if not course_user_id:
        messages.error(request, "Please select a participant to enroll.")
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    course_user = get_object_or_404(
        CourseUser,
        id=course_user_id,
        course=course,
        is_participant=True,
    )

    # Check if already enrolled in this run
    existing = CourseRunEnrollment.objects.filter(
        user=course_user.user, course_run=course_run
    ).first()

    if existing:
        messages.info(request, f"{course_user.user.username} is already enrolled in {course_run.title}.")
    else:
        # Enroll them with sequence based on current max
        max_seq = CourseRunEnrollment.objects.filter(
            user=course_user.user, course_run__course=course
        ).aggregate(max_seq=models.Max("sequence"))
        next_seq = (max_seq["max_seq"] or 0) + 1

        try:
            new_enrollment = CourseRunEnrollment.objects.create(
                user=course_user.user,
                course_run=course_run,
                sequence=next_seq,
            )
            messages.success(
                request, f"Enrolled {course_user.user.username} in {course_run.title}."
            )
        except Exception as e:
            messages.error(request, f"Could not enroll participant: {e}")

    return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)


@login_required
@with_course_context()
def remove_participant_from_run(
    request, slug, enrollment_id, ctx = None
):
    """
    Remove a participant from this course run.

    Only instructors can perform this action.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method != "POST":
        return redirect("courses:manage_course_runs", slug=slug)

    enrollment = get_object_or_404(
        CourseRunEnrollment,
        id=enrollment_id,
        course_run__course=course,
    )

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=enrollment.course_run.id)

    username = enrollment.user.username
    run_title = enrollment.course_run.title
    course_run_id = enrollment.course_run.id

    enrollment.delete()
    messages.success(request, f"Removed {username} from {run_title}.")

    return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)


@login_required
@with_course_context()
def move_participant_to_run(
    request, slug, enrollment_id, ctx = None
):
    """
    Move a participant from one run to another within the same course.

    The participant's sequence is updated but all test results remain intact.
    Only offers runs the participant is not already enrolled in.
    Only instructors can perform this action.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method != "POST":
        return redirect("courses:manage_course_runs", slug=slug)

    enrollment = get_object_or_404(
        CourseRunEnrollment,
        id=enrollment_id,
        course_run__course=course,
    )

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=enrollment.course_run.id)

    target_run_id = request.POST.get("target_run_id")
    if not target_run_id:
        messages.error(request, "Please select a run to move to.")
        return redirect(
            "courses:course_run_enrollments",
            slug=slug,
            course_run_id=enrollment.course_run.id,
        )

    target_run = get_object_or_404(CourseRun, id=target_run_id, course=course)
    username = enrollment.user.username
    title = target_run.title

    # Check if already enrolled in the target run
    existing = CourseRunEnrollment.objects.filter(
        user=enrollment.user, course_run=target_run
    ).first()
    if existing:
        messages.error(request, f"{username} is already enrolled in {title}.")
    else:
        # Update the enrollment to point to the new run
        enrollment.course_run = target_run
        # Keep the sequence but update for the new run's context
        enrollment.save()
        messages.success(request, f"Moved {username} to {title}.")

    return redirect(
        "courses:course_run_enrollments",
        slug=slug,
        course_run_id=enrollment.course_run.id,
    )

