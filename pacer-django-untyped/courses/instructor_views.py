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
import re
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Case, When, Value, F, CharField, IntegerField
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .decorators import with_course_context
from .forms import CreateTestDatesForm, CourseRunForm
from .models import (
    CourseAccessRequest,
    CourseRun,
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
    View and manage course runs.

    Lists all course runs with identity attributes, status badges,
    and allows filtering by status and scope.
    """
    assert ctx is not None
    course = ctx.course
    
    # Get all course runs for this course
    course_runs = (
        CourseRun.objects.filter(course=course)
        .annotate(
            num_test_dates=Count("test_dates"),
            num_enrolled=Count("enrollments"),
        )
        .select_related("instructor")
        .order_by(
            # semester descending (nulls last, then reverse)
            # Then study program ascending
            # Then course level ascending
        )
    )
    
    # Status filter
    status_filter = request.GET.get('status', 'all').lower().strip()
    if status_filter and status_filter != 'all':
        course_runs = course_runs.filter(status=status_filter)
    
    # Scope filter (My runs / All runs)
    scope = request.GET.get('scope', 'all').lower().strip()
    if scope == 'my' or scope == 'myruns':
        course_runs = course_runs.filter(instructor=request.user)
    
    # Apply sorting: semester descending, study program ascending, course level ascending
    # Runs with null semester sort last
    course_runs = course_runs.annotate(
        semester_sort=Case(
            When(semester__isnull=True, then=Value('')),
            default=F('semester'),
            output_field=CharField(max_length=10),
        ),
        semester_null_flag=Case(
            When(semester__isnull=True, then=Value(1)),
            default=Value(0),
            output_field=IntegerField(),
        )
    ).order_by(
        'semester_null_flag',  # nulls last
        '-semester_sort',      # semester descending
        'study_program',       # study program ascending (nulls first)
        'course_level',        # course level ascending (nulls first)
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
@with_course_context(require_instructor=True)
def create_course_run(
    request, slug, ctx = None
):
    """
    Create a new course run.

    Renders the creation form and handles POST submission.
    """
    assert ctx is not None
    course = ctx.course
    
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
@with_course_context(require_instructor=True)
def edit_course_run(
    request, slug, course_run_id, ctx = None
):
    """
    Edit an existing course run.

    Renders the editing form and handles POST submission.
    """
    assert ctx is not None
    course = ctx.course
    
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
def course_run_test_dates(
    request, slug, course_run_id, ctx = None
):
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
        .annotate(num_registrations=Count('registrations'))
        .order_by('scheduled_at')
    )
    
    form = CreateTestDatesForm()
    if request.method == "POST":
        # Check if this is a test dates generation POST
        first_date = request.POST.get('first_date')
        if first_date:
            form = CreateTestDatesForm(request.POST)
            if form.is_valid():
                course_run.generate_test_dates(
                    first_date=form.cleaned_data['first_date'],
                    first_time=form.cleaned_data['first_time'],
                    interval_weeks=form.cleaned_data['interval'],
                    number_of_tests=form.cleaned_data['number_of_tests'],
                    skip_dates=form.get_skip_dates(),
                    remove_existing=form.cleaned_data['remove_existing_test_dates'],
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
                    .annotate(num_registrations=Count('registrations'))
                    .order_by('scheduled_at')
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
def create_test_dates(
    request, slug, course_run_id, ctx = None
):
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
    ctx = None,
):
    """
    Instructor overview of participants enrolled in a specific course run.

    Shows participant progress data scoped to this single run:
    - Name (and email)
    - Unit and test completion with percentages
    - Failed tests count
    - Next unit and next test
    - Overall status (green/yellow/red)

    Supports CSV export via ?format=csv query parameter.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    from .models import CourseRunEnrollment, TestRegistration, Unit, UnitProgress

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    # Get users enrolled in this specific run
    enrollments = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .order_by("user__last_name", "user__first_name", "user__username")
    )

    # Build participants list with progress data
    participant_rows = _build_participant_rows_for_run(course, course_run, enrollments)

    # Handle CSV export
    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        filename = f"{course.slug}_{course_run.title}_participants.csv"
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
            "Tests Failed",
            "Next Unit",
            "Next Test",
            "Status",
        ])

        for p in participant_rows:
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
    total = len(participant_rows)
    green_count = sum(1 for p in participant_rows if p.status.name == "GREEN")
    yellow_count = sum(1 for p in participant_rows if p.status.name == "YELLOW")
    red_count = sum(1 for p in participant_rows if p.status.name == "RED")

    return render(
        request,
        "courses/course_run_overview.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_run": course_run,
            "participants": participant_rows,
            "stats": {
                "total": total,
                "green": green_count,
                "yellow": yellow_count,
                "red": red_count,
            },
        },
    )


@login_required
@with_course_context(require_instructor=True)
def course_run_enrollments(
    request,
    slug,
    course_run_id,
    ctx = None,
):
    """
    Manage enrollments for a specific course run.

    Handles:
    - Listing participants enrolled in this run
    - Enrolling a new participant from the course roster
    - Removing a participant from this run
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    from .models import CourseRunEnrollment, CourseUser

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if request.method == "POST":
        # Check which action was performed
        action = request.POST.get("action")

        if action == "enroll":
            # Enroll a participant who is not already in this run
            course_user_id = request.POST.get("course_user_id")
            if course_user_id:
                try:
                    cu = CourseUser.objects.get(id=course_user_id)
                    # Verify they're a participant in this course
                    if cu.course == course and cu.is_participant:
                        user = cu.user
                        # Check if already enrolled
                        existing = CourseRunEnrollment.objects.filter(
                            user=user, course_run=course_run
                        ).first()
                        if not existing:
                            # Find their next sequence number for this run
                            enrollments_for_user = CourseRunEnrollment.objects.filter(
                                user=user, course_run__course=course
                            )
                            next_seq = max([e.sequence for e in enrollments_for_user], default=0) + 1
                            CourseRunEnrollment.objects.create(
                                user=user,
                                course_run=course_run,
                                sequence=next_seq,
                            )
                            messages.success(
                                request,
                                f"Enrolled {user.username} in {course_run.title}.",
                            )
                        else:
                            messages.info(
                                request,
                                f"{user.username} is already enrolled in this run.",
                            )
                    else:
                        messages.error(request, "User is not a participant in this course.")
                except CourseUser.DoesNotExist:
                    messages.error(request, "Participant not found.")

        elif action == "unenroll":
            # Remove a participant from this run
            enrollment_id = request.POST.get("enrollment_id")
            if enrollment_id:
                try:
                    enrollment = CourseRunEnrollment.objects.get(
                        id=enrollment_id, course_run=course_run
                    )
                    username = enrollment.user.username
                    enrollment.delete()
                    messages.success(
                        request,
                        f"Removed {username} from {course_run.title}.",
                    )
                except CourseRunEnrollment.DoesNotExist:
                    messages.error(request, "Enrollment not found.")

        return redirect(
            "courses:course_run_enrollments",
            slug=slug,
            course_run_id=course_run_id,
        )

    # Get participants enrolled in this run (for GET request)
    enrollments = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .order_by("user__username")
    )

    # Get all course participants not already in this run (for enrollment select)
    enrolled_user_ids = set(e.user_id for e in enrollments)
    available_users = (
        CourseUser.objects.filter(course=course, is_participant=True)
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
            "course_run": course_run,
            "enrollments": enrollments,
            "available_users": available_users,
        },
    )


def _build_participant_rows_for_run(course, course_run, enrollments):
    """
    Build participant overview rows for a specific course run.

    Returns list of dicts with participant progress data scoped to this run only.
    """
    from .models import TestRegistration, Unit, UnitProgress
    from .services.progress import ParticipantOverviewRow, ParticipantStatus

    # Get user IDs enrolled in this run
    enrollment_map = {e.user_id: e for e in enrollments}
    user_ids = list(enrollment_map.keys())

    if not user_ids:
        return []

    # Load units and tests
    units = list(Unit.objects.filter(course=course).order_by("running_number"))
    from .models import Test as TestModel
    tests = list(TestModel.objects.filter(course=course).order_by("running_number"))

    # Batch load unit progress for all users in this run
    all_progress = UnitProgress.objects.filter(
        unit__course=course, user_id__in=user_ids
    )
    progress_lookup = {(p.user_id, p.unit_id): p for p in all_progress}

    # Batch load test registrations with results for all users in this run
    # Consider only test_dates associated with THIS course run
    course_run_test_date_ids = list(
        TestDate.objects.filter(course_run=course_run).values_list("id", flat=True)
    )
    all_registrations = TestRegistration.objects.filter(
        test__course=course,
        user_id__in=user_ids,
        test_date_id__in=course_run_test_date_ids,
    ).select_related("result", "test", "test_date")

    # Build lookup: {user_id: {test_id: registration}}
    registration_lookup = {}
    for reg in all_registrations:
        if reg.user_id not in registration_lookup:
            registration_lookup[reg.user_id] = {}
        existing = registration_lookup[reg.user_id].get(reg.test_id)
        if existing is None or (reg.test_date and
                                getattr(existing, "test_date", None) and
                                reg.test_date.scheduled_at > existing.test_date.scheduled_at):
            registration_lookup[reg.user_id][reg.test_id] = reg

    now = timezone.now()
    results = []

    # Build a simple schedule for this run based on its weeks
    # For simplicity, use unit distribution across the run's weeks
    run_weeks = course_run.weeks
    excluded_weeks_set = set(course_run.excluded_weeks or [])
    actual_weeks = run_weeks - len(excluded_weeks_set)

    for enrollment in enrollments:
        user = enrollment.user

        # Get pace from their CourseUser record
        cu = enrollment_map.get(user.id)
        try:
            course_user_obj = CourseUser.objects.filter(
                user=user, course=course, is_participant=True
            ).first()
            pace = course_user_obj.pace if course_user_obj and course_user_obj.pace else "normal"
        except Exception:
            pace = "normal"

        # Build a simple schedule for this run (treating it as the only run for pacing)
        # This gives a reasonable approximation of unit/test due dates
        unit_schedule = _build_simple_run_schedule(course, course_run, pace, units)
        test_schedule = _build_simple_test_schedule(unit_schedule, tests)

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

        # Calculate test stats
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

            is_passed = (
                reg and hasattr(reg, "result") and reg.result and reg.result.passed
            )
            is_failed = (
                reg and hasattr(reg, "result") and reg.result and not reg.result.passed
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
            _ParticipantRunRow(
                user_id=user.id,
                username=user.username,
                first_name=user.first_name,
                last_name=user.last_name,
                email=user.email,
                pace=pace or "normal",
                course_run_title=course_run.title,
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

    return results


def _build_simple_run_schedule(course, course_run, pace, units):
    """
    Build a simple unit schedule for a single run.
    Units are distributed evenly across available weeks.
    """
    import math
    from datetime import time as dt_time

    if not units:
        return {}

    excluded_weeks_set = set(course_run.excluded_weeks or [])
    run_weeks = course_run.weeks
    actual_weeks = run_weeks - len(excluded_weeks_set)

    if actual_weeks <= 0:
        return {}

    # Calculate first Sunday of the run
    start_date = course_run.start_date
    days_until_sunday = (6 - start_date.weekday()) % 7
    first_sunday = start_date + timedelta(days=days_until_sunday)

    # Build week-to-date mapping for non-excluded weeks
    week_to_date = {}
    overall_week = 0
    calendar_week = 1
    current_sunday = first_sunday

    while overall_week < actual_weeks and calendar_week <= run_weeks:
        if calendar_week not in excluded_weeks_set:
            overall_week += 1
            week_to_date[overall_week] = current_sunday
        current_sunday += timedelta(days=7)
        calendar_week += 1

    # Distribute units across weeks
    total_units = len(units)
    schedule = {}

    for i, unit in enumerate(units):
        if pace == "marathon":
            due_week = math.ceil((i + 1) * actual_weeks / total_units)
        else:
            due_week = math.floor(i * actual_weeks / total_units) + 1

        due_week = min(due_week, actual_weeks)
        if due_week in week_to_date:
            due_date = week_to_date[due_week]
            schedule[unit.id] = timezone.make_aware(
                __import__("datetime").datetime.combine(due_date, dt_time(23, 59, 59))
            )

    return schedule


def _build_simple_test_schedule(unit_schedule, tests):
    """Build test schedule where each test is due when its after_unit is due."""
    from .models import Test as TestModel

    schedule = {}
    for test in tests:
        if test.after_unit_id in unit_schedule:
            schedule[test.id] = unit_schedule[test.after_unit_id]
    return schedule


class _ParticipantRunRow:
    """A row in the run-specific participant overview table."""

    def __init__(
        self,
        user_id,
        username,
        first_name,
        last_name,
        email,
        pace,
        course_run_title,
        units_completed,
        units_due,
        tests_completed,
        tests_due,
        tests_failed,
        next_unit_number,
        next_unit_title,
        next_test_number,
        next_test_title,
        overdue_units,
        overdue_tests,
        status,
    ):
        self.user_id = user_id
        self.username = username
        self.first_name = first_name
        self.last_name = last_name
        self.email = email
        self.pace = pace
        self.course_run_title = course_run_title
        self.units_completed = units_completed
        self.units_due = units_due
        self.tests_completed = tests_completed
        self.tests_due = tests_due
        self.tests_failed = tests_failed
        self.next_unit_number = next_unit_number
        self.next_unit_title = next_unit_title
        self.next_test_number = next_test_number
        self.next_test_title = next_test_title
        self.overdue_units = overdue_units
        self.overdue_tests = overdue_tests
        self.status = status

    @property
    def units_percentage(self):
        if self.units_due == 0:
            return 0
        return round(self.units_completed / self.units_due * 100)

    @property
    def tests_percentage(self):
        if self.tests_due == 0:
            return 0
        return round(self.tests_completed / self.tests_due * 100)

    @property
    def display_name(self):
        if self.first_name or self.last_name:
            return f"{self.last_name}, {self.first_name}".strip(", ")
        return self.username


# Import needed models for use in the views above
from .models import CourseRunEnrollment, TestDate
