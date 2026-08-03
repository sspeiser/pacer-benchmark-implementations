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
from django.db.models import Count, Q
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


def _next_not_yet_passed_test(course, user):
    """
    Return the lowest-numbered test in the course for which *user* has no
    recorded passing result.

    A passing result is a TestResult where both ``attended`` and ``passed``
    are True.  Returns None when every test has been passed.
    """
    all_tests = list(Test.objects.filter(course=course).order_by("running_number"))
    if not all_tests:
        return None

    # Gather the user's registrations that carry a passing result
    passing_test_ids = set(
        TestRegistration.objects.filter(
            user=user, test__course=course, result__attended=True, result__passed=True
        ).values_list("test_id", flat=True)
    )

    for test in all_tests:
        if test.id not in passing_test_ids:
            return test
    return None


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
            num_enrolled=Count(
                "enrollments__user",
                distinct=True,
                filter=~Q(enrollments__user__is_staff=True),
            ),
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
@with_course_context()
def create_course_run(
    request, slug, ctx = None
):
    """Create a new course run through an in-application form. Instructors/staff only."""
    assert ctx is not None

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect("courses:detail", slug=slug)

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
@with_course_context()
def edit_course_run(
    request, slug, course_run_id, ctx = None
):
    """Edit an existing course run through an in-application form. Instructors/staff only."""
    assert ctx is not None

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect("courses:detail", slug=slug)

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
@with_course_context()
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
            "active_tab": "course_run_overview",
            "course_run": course_run,
            "current_run_id": course_run_id,
            "test_dates": test_dates,
            "form": CreateTestDatesForm(),
        },
    )


@login_required
@with_course_context()
def create_test_dates(
    request, slug, course_run_id, ctx = None
):
    """
    Generate test dates for a course run. Instructors/staff only.

    Handles form submission to bulk-create test dates with regular intervals.
    """
    assert ctx is not None

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect(
            "courses:course_run_test_dates", slug=slug, course_run_id=course_run_id
        )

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
            "active_tab": "course_run_overview",
            "course_run": course_run,
            "current_run_id": course_run_id,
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
@with_course_context()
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
            "active_tab": "course_run_overview",
            "weeks": weeks,
            "columns": columns,
            "course_run": course_run,
            "current_run_id": course_run_id,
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

    Also supports adding a walk-in participant and changing a registration's
    test — both take effect immediately without touching grades.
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

    # Gather context needed for the template
    all_participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .select_related("user")
        .order_by("user__username")
    )
    all_tests = list(Test.objects.filter(course=course).order_by("running_number"))

    # Build a map: user_id -> next-not-yet-passed test (or None)
    participant_user_ids = [p.user_id for p in all_participants]
    passing_test_ids_map = {}
    if participant_user_ids:
        passing_regs = TestRegistration.objects.filter(
            user_id__in=participant_user_ids,
            test__course=course,
            result__attended=True,
            result__passed=True,
        ).values_list("user_id", "test_id")
        for uid, tid in passing_regs:
            passing_test_ids_map.setdefault(uid, set()).add(tid)

    next_not_passed_map = {}
    for p in all_participants:
        passed_ids = passing_test_ids_map.get(p.user_id, set())
        user_next = None
        for t in all_tests:
            if t.id not in passed_ids:
                user_next = t
                break
        next_not_passed_map[p.user_id] = user_next

    # --- Handle POST actions ---
    if request.method == "POST":
        action = request.POST.get("action", "")

        if action == "add_participant":
            # Add a walk-in registration
            cu_id = request.POST.get("walkin_user_id")
            test_id_choice = request.POST.get("walkin_test_id", "").strip()

            if not cu_id:
                messages.error(request, "No participant selected.")
            else:
                target_cuser = get_object_or_404(
                    CourseUser, id=cu_id, course=course, is_participant=True
                )
                target_user = target_cuser.user

                if not test_id_choice:
                    # Default to next-not-yet-passed test (keyed by User.id)
                    default_test = next_not_passed_map.get(target_user.id)
                    if default_test is None:
                        messages.error(
                            request,
                            "This participant has passed all tests; "
                            "please select a test explicitly.",
                        )
                    else:
                        test_id_choice = str(default_test.id)

                if test_id_choice:
                    target_test = get_object_or_404(
                        Test, id=test_id_choice, course=course
                    )

                    # Check for duplicate
                    if TestRegistration.objects.filter(
                        user=target_user, test=target_test, test_date=test_date
                    ).exists():
                        messages.warning(
                            request,
                            f"{target_user.username} is already registered for "
                            f"{target_test.title} on this date.",
                        )
                    else:
                        TestRegistration.objects.create(
                            user=target_user,
                            test=target_test,
                            test_date=test_date,
                        )
                        messages.success(
                            request,
                            f"Registered {target_user.username} for "
                            f"{target_test.title}.",
                        )

            # Re-fetch registrations after potential change
            registrations = (
                TestRegistration.objects.filter(test_date=test_date)
                .select_related("user", "test", "result")
                .order_by("user__last_name", "user__first_name", "user__username")
            )

        elif action == "change_test":
            reg_id = request.POST.get("change_reg_id")
            new_test_id = request.POST.get("change_test_id", "").strip()

            if reg_id:
                reg = get_object_or_404(
                    TestRegistration, id=reg_id, test_date=test_date
                )

                # If no specific test chosen, default to next-not-passed
                if not new_test_id:
                    np_test = next_not_passed_map.get(reg.user.id)
                    if np_test is None:
                        messages.error(
                            request,
                            f"{reg.user.username} has passed all tests; "
                            "please select a test explicitly.",
                        )
                    else:
                        new_test_id = str(np_test.id)

                if new_test_id:
                    new_test = get_object_or_404(
                        Test, id=new_test_id, course=course
                    )

                    # Check for duplicate
                    if TestRegistration.objects.exclude(pk=reg.id).filter(
                        user=reg.user, test=new_test, test_date=test_date
                    ).exists():
                        messages.warning(
                            request,
                            f"{reg.user.username} is already registered for "
                            f"{new_test.title} on this date.",
                        )
                    else:
                        old_title = reg.test.title
                        reg.test = new_test
                        reg.save()
                        messages.success(
                            request,
                            f"Changed {reg.user.username}'s registration from "
                            f"{old_title} to {new_test.title}.",
                        )

            registrations = (
                TestRegistration.objects.filter(test_date=test_date)
                .select_related("user", "test", "result")
                .order_by("user__last_name", "user__first_name", "user__username")
            )

        else:
            # Default: save grades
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
            else:
                # Read all existing results to merge partial updates.
                existing_by_reg = {
                    r.test_registration_id: r
                    for r in TestResult.objects.filter(
                        test_registration__in=[r.id for r in parsed]
                    )
                }

                for reg, attended, score, passed, notes in parsed:
                    existing = existing_by_reg.get(reg.id)
                    defaults = {
                        "attended": attended,
                        "notes": notes,
                        "recorded_by": request.user,
                    }

                    if score is not None:
                        # User entered a value — use it
                        defaults["score_percentage"] = score
                        defaults["passed"] = passed
                    elif existing is not None:
                        # No new value — preserve the existing record's data
                        defaults["score_percentage"] = existing.score_percentage
                        defaults["passed"] = existing.passed

                    TestResult.objects.update_or_create(
                        test_registration=reg,
                        defaults=defaults,
                    )
                messages.success(request, "Test results saved successfully.")

    return render(
        request,
        "courses/instructor/record_test_results.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "course_run_overview",
            "test_date": test_date,
            "registrations": registrations,
            "all_participants": all_participants,
            "all_tests": all_tests,
            "next_not_passed_map": next_not_passed_map,
        },
    )


@login_required
@with_course_context()
def course_run_overview(
    request, slug, course_run_id, ctx = None
):
    """
    Overview of a single course run's enrolled participants.

    Shows exactly the participants enrolled in this run (not all course
    participants), with their progress figures and overall status.
    Supports CSV export via ?format=csv.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    calc = ProgressCalculator(course)
    participants = calc.get_instructor_overview_for_run(course_run)

    # Handle CSV export
    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        filename = f"{course.slug}_run_{course_run_id}_overview.csv"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'

        writer = csv.writer(response)
        writer.writerow([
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
            "active_tab": "course_run_overview",
            "current_run_id": course_run_id,
            "course_run": course_run,
            "participants": participants,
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
    Manage enrollments for a specific course run.

    Shows enrolled participants, allows enrolling new ones and removing existing.
    Also provides move-to-another-run control.
    Non-instructors can view the roster but cannot change enrollments.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    # Get users enrolled in this run
    enrolled_enrollments = CourseRunEnrollment.objects.filter(
        course_run=course_run
    ).select_related("user").order_by("user__username")

    # Get all course participants not yet enrolled in this run
    enrolled_user_ids = set(e.user_id for e in enrolled_enrollments)
    available_participants = CourseUser.objects.filter(
        course=course, is_participant=True
    ).exclude(user_id__in=enrolled_user_ids).select_related("user").order_by("user__username")

    # Get all runs of the course (for move destination options)
    all_course_runs = list(CourseRun.objects.filter(course=course).order_by("start_date"))

    # Build map: user_id -> set of run IDs they are enrolled in
    all_enrollments_for_participants = CourseRunEnrollment.objects.filter(
        course_run__course=course,
        user_id__in=enrolled_user_ids,
    ).values_list("user_id", "course_run_id")
    user_enrolled_run_ids = {}
    for uid, rid in all_enrollments_for_participants:
        if uid not in user_enrolled_run_ids:
            user_enrolled_run_ids[uid] = set()
        user_enrolled_run_ids[uid].add(rid)

    # Build move candidates for each enrollment
    move_candidates = {}
    for enrollment in enrolled_enrollments:
        uid = enrollment.user_id
        already_in = user_enrolled_run_ids.get(uid, set())
        # Candidate runs are those the user is NOT enrolled in
        candidates = [r for r in all_course_runs if r.id not in already_in]
        if candidates:
            move_candidates[enrollment.id] = candidates

    return render(
        request,
        "courses/course_run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "course_run_overview",
            "current_run_id": course_run_id,
            "course_run": course_run,
            "enrolled_enrollments": enrolled_enrollments,
            "available_participants": available_participants,
            "move_candidates": move_candidates,
        },
    )


@login_required
@with_course_context()
def enroll_in_run(
    request, slug, course_run_id, ctx = None
):
    """Enroll a participant in a specific course run. Only instructors can do this."""
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method != "POST":
        return redirect("courses:manage_course_runs", slug=slug)

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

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
    existing = CourseRunEnrollment.objects.filter(
        user=course_user.user, course_run=course_run
    ).exists()

    if existing:
        messages.warning(
            request, f"{course_user.user.username} is already enrolled in this run."
        )
    else:
        CourseRunEnrollment.objects.create(user=course_user.user, course_run=course_run)
        messages.success(
            request, f"Enrolled {course_user.user.username} in {course_run.title}."
        )

    return redirect(
        "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
    )


@login_required
@with_course_context()
def remove_from_run(
    request, slug, course_run_id, enrollment_id, ctx = None
):
    """Remove a participant from a specific course run. Only instructors can do this."""
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method != "POST":
        return redirect("courses:manage_course_runs", slug=slug)

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    enrollment = get_object_or_404(
        CourseRunEnrollment,
        id=enrollment_id,
        course_run=course_run,
    )

    username = enrollment.user.username
    run_title = course_run.title
    enrollment.delete()
    messages.success(request, f"Removed {username} from {run_title}.")

    return redirect(
        "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
    )


@login_required
@with_course_context()
def move_participant(
    request, slug, course_run_id, enrollment_id, ctx = None
):
    """Move a participant from one run to another. Only instructors can do this."""
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method != "POST":
        return redirect("courses:manage_course_runs", slug=slug)

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    source_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    enrollment = get_object_or_404(
        CourseRunEnrollment,
        id=enrollment_id,
        course_run=source_run,
    )

    target_run_id = request.POST.get("target_run_id")
    if not target_run_id:
        messages.error(request, "No target run selected.")
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    target_run = get_object_or_404(CourseRun, id=target_run_id, course=course)

    # Update enrollment to point to the target run
    enrollment.course_run = target_run
    enrollment.save()

    username = enrollment.user.username
    target_title = target_run.title
    messages.success(request, f"Moved {username} to {target_title}.")

    return redirect(
        "courses:course_run_enrollments", slug=slug, course_run_id=target_run_id
    )
