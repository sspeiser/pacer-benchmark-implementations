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
from django.db.models import Count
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

    The Enrolled count excludes staff users and Demo-run enrollments
    (Requirement 6).
    """
    assert ctx is not None

    # For non-Demo runs, count only enrollments from non-staff participants
    # who are not enrolled in any Demo run
    course_runs = (
        CourseRun.objects.filter(course=ctx.course)
        .select_related("instructor")
        .annotate(
            num_test_dates=Count("test_dates", distinct=True),
        )
        .order_by("-semester", "study_program", "course_level")
    )

    # Compute enrolled count separately, excluding staff and demo-participants
    final_run_data = []
    for run in course_runs:
        if run.status == CourseRun.Status.DEMO:
            # For Demo runs, count all enrollments (they're internal)
            enrolled_count = run.enrollments.count()
        else:
            # For non-Demo runs: exclude staff users and users with ANY demo enrollment
            # Get user IDs who have any Demo enrollment for this course
            demo_enrolled_user_ids = set(
                CourseRunEnrollment.objects.filter(
                    course_run__course=ctx.course,
                    course_run__status=CourseRun.Status.DEMO,
                ).values_list("user_id", flat=True)
            )

            enrolled_count = (
                CourseRunEnrollment.objects.filter(
                    course_run=run,
                )
                .exclude(user__is_staff=True)
                .exclude(user_id__in=demo_enrolled_user_ids)
                .count()
            )

        run.num_enrolled = enrolled_count
        final_run_data.append(run)

    status_choices = CourseRun.Status.choices
    valid_statuses = {value for value, _ in status_choices}

    status_filter = request.GET.get("status", "all")
    if status_filter in valid_statuses:
        final_run_data = [r for r in final_run_data if r.status == status_filter]

    scope = request.GET.get("scope", "all")
    if scope == "mine":
        final_run_data = [r for r in final_run_data if r.instructor_id == ctx.user_id]
    else:
        scope = "all"

    return render(
        request,
        "courses/manage_course_runs.html",
        {
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_runs": final_run_data,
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
    request, slug, course_run_id, ctx = None
):
    """
    Overview of a specific course run.

    Shows participants enrolled in this specific run with their progress data,
    unit/test completion, failed tests count, next unit/test, and status badge.

    Requirements:
    - R5: Course runs count column showing number of runs participant is enrolled in
    - R6: Exclude staff users and Demo-run enrollments from progression figures
    - R2: Aggregate test results by test number across ALL runs participant is enrolled in
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    from courses.models import TestRegistration as TR
    from courses.models import UnitProgress
    from courses.services.progress import ParticipantOverviewRow, ParticipantStatus

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    # Determine if this run is a Demo run (affects filtering)
    is_demo_run = course_run.status == CourseRun.Status.DEMO

    # Get user IDs who have ANY Demo enrollment for this course (for exclusion if non-Demo)
    demo_enrolled_user_ids = set()
    if not is_demo_run:
        demo_enrolled_user_ids = set(
            CourseRunEnrollment.objects.filter(
                course_run__course=course,
                course_run__status=CourseRun.Status.DEMO,
            ).values_list("user_id", flat=True)
        )

    # Get all enrollments for this run
    enrollment_qs = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .order_by("user__last_name", "user__first_name", "user__username")
    )

    # R6: Filter out staff users
    enrollment_qs = enrollment_qs.exclude(user__is_staff=True)

    # R6: If non-Demo run, filter out participants with ANY demo enrollment
    if not is_demo_run and demo_enrolled_user_ids:
        enrollment_qs = enrollment_qs.exclude(user_id__in=demo_enrolled_user_ids)

    enrollments = list(enrollment_qs)

    # Get participant user IDs
    participant_user_ids = [e.user_id for e in enrollments]

    if not participant_user_ids:
        # No participants to show, render empty
        return render(
            request,
            "courses/course_run_overview.html",
            {
                "course": course,
                "ctx": ctx,
                "active_tab": "manage_course_runs",
                "course_run": course_run,
                "participants": [],
                "stats": {"total": 0, "green": 0, "yellow": 0, "red": 0},
            },
        )

    # Get all participants in the course (needed for pace info)
    course_participants = (
        CourseUser.objects.filter(
            course=course, is_participant=True, user_id__in=participant_user_ids
        )
        .select_related("user")
    )
    pace_by_user = {cu.user_id: cu.pace for cu in course_participants}

    # Count runs each participant is enrolled in (for Course Runs column, Requirement 5)
    all_enrollments_for_users = (
        CourseRunEnrollment.objects.filter(
            user_id__in=participant_user_ids,
            course_run__course=course,
        )
        .values("user_id")
        .annotate(run_count=Count("id"))
    )
    runs_count_by_user = {item["user_id"]: item["run_count"] for item in all_enrollments_for_users}

    # R5: For Demo runs, only count non-Demo enrollments; for non-Demo runs, count all
    if not is_demo_run:
        # Count non-Demo run enrollments for course_runs column
        actual_runs_count_by_user = {}
        for uid in participant_user_ids:
            actual_runs_count_by_user[uid] = (
                CourseRunEnrollment.objects.filter(
                    user_id=uid,
                    course_run__course=course,
                )
                .exclude(course_run__status=CourseRun.Status.DEMO)
                .count()
            )
    else:
        actual_runs_count_by_user = runs_count_by_user

    # Get all units and tests for the course
    units = list(Unit.objects.filter(course=course).order_by("running_number"))
    tests = list(Test.objects.filter(course=course).order_by("running_number"))

    # Batch load unit progress
    all_progress = UnitProgress.objects.filter(
        unit__course=course, user_id__in=participant_user_ids
    )
    progress_lookup = {(p.user_id, p.unit_id): p for p in all_progress}

    # R2: Aggregate test results by test NUMBER across ALL runs participant is enrolled in
    # Get the test number (running_number) to test mapping
    test_by_running_number = {t.running_number: t.id for t in tests}
    test_id_set = set(test_by_running_number.values())

    # Build a lookup of test results by user and test running_number
    # For each test number, determine if passed or failed from ANY run
    all_user_run_ids = set()
    for uid in participant_user_ids:
        all_user_run_ids.update(
            CourseRunEnrollment.objects.filter(user_id=uid).values_list("course_run_id", flat=True)
        )

    # Get all test results across all runs these users are enrolled in
    all_registrations = TR.objects.filter(
        test_id__in=test_id_set,
        user_id__in=participant_user_ids,
        test_date__course_run_id__in=all_user_run_ids,
    ).select_related("result", "test")

    # Build lookup: {user_id: set of test_running_numbers they passed}
    # and {user_id: set of test_running_numbers they failed}
    passed_tests_by_user = {}  # user_id -> set of test running_numbers
    failed_tests_by_user = {}  # user_id -> set of test running_numbers

    for reg in all_registrations:
        if hasattr(reg, "result") and reg.result:
            test_running_number = reg.test.running_number
            uid = reg.user_id
            if reg.result.passed:
                passed_tests_by_user.setdefault(uid, set()).add(test_running_number)
            elif reg.result.passed is False:  # Explicitly failed (not None)
                failed_tests_by_user.setdefault(uid, set()).add(test_running_number)

    from django.utils import timezone as dt_timezone
    now = dt_timezone.now()
    calc = ProgressCalculator(course)

    results = []
    for enrollment in enrollments:
        user = enrollment.user
        pace = pace_by_user.get(user.id, "normal") or "normal"
        course_runs_count = actual_runs_count_by_user.get(user.id, 0)

        # Build schedule for this single run
        unit_schedule = calc._build_schedule(pace, runs=[course_run])
        test_schedule = calc._build_test_schedule(pace, runs=[course_run])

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

        # R2: Calculate test stats aggregated by test number across ALL runs
        tests_completed = 0
        tests_due = 0
        tests_failed = 0
        overdue_tests = 0
        next_test_number = None
        next_test_title = None

        user_passed = passed_tests_by_user.get(user.id, set())
        user_failed = failed_tests_by_user.get(user.id, set())

        for test in tests:
            due_date = test_schedule.get(test.id)
            test_running_number = test.running_number

            # Cross-run aggregation: check if this test running_number is passed/failed in ANY run
            is_passed = test_running_number in user_passed
            is_failed = test_running_number in user_failed

            if is_failed:
                tests_failed += 1

            if due_date and due_date <= now:
                tests_due += 1
                if is_passed:
                    tests_completed += 1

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
            "Course Runs",
            "Pace",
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
                p.course_runs_count,
                p.pace,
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
@with_course_context(require_instructor=True)
def course_run_enrollments(
    request, slug, course_run_id, ctx = None
):
    """
    Enrollment management page for a specific course run.

    Lists participants enrolled in this run and allows enrolling/removing.
    Also provides move-to-another-run controls (Requirement 4).
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    # Determine if this run is a Demo run (affects filtering)
    is_demo_run = course_run.status == CourseRun.Status.DEMO

    # R6: For non-Demo runs, get user IDs with any demo enrollment to exclude them
    demo_enrolled_user_ids = set()
    if not is_demo_run:
        demo_enrolled_user_ids = set(
            CourseRunEnrollment.objects.filter(
                course_run__course=course,
                course_run__status=CourseRun.Status.DEMO,
            ).values_list("user_id", flat=True)
        )

    # Get enrolled participants, excluding staff and demo-enrolled users (for non-Demo runs)
    enrollment_qs = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .order_by("user__last_name", "user__first_name", "user__username")
        .exclude(user__is_staff=True)
    )

    if not is_demo_run and demo_enrolled_user_ids:
        enrollment_qs = enrollment_qs.exclude(user_id__in=demo_enrolled_user_ids)

    enrollments = list(enrollment_qs)

    # Build per-participant candidate runs for moving (Requirement 4)
    # For each enrolled participant, find runs they are NOT already in
    all_course_runs = list(
        CourseRun.objects.filter(course=course).order_by("-start_date")
    )
    move_candidates_by_enrollment = {}

    for enrollment in enrollments:
        user_id = enrollment.user.id
        # Get IDs of runs this participant is already enrolled in
        current_run_ids = set(
            CourseRunEnrollment.objects.filter(user_id=user_id)
            .values_list("course_run_id", flat=True)
        )

        # Candidate runs: not currently enrolled in
        candidates = [r for r in all_course_runs if r.id not in current_run_ids]
        move_candidates_by_enrollment[enrollment.id] = candidates

    # Get all course participants not in this run (for enrollment select)
    enrolled_user_ids = {e.user_id for e in enrollments}
    available_participants = (
        CourseUser.objects.filter(
            course=course,
            is_participant=True,
        ).exclude(
            user_id__in=enrolled_user_ids
        ).exclude(
            user__is_staff=True
        ).select_related("user").order_by("user__username")
    )

    # For non-Demo runs, also exclude demo-enrolled users from available participants
    if not is_demo_run and demo_enrolled_user_ids:
        available_participants = available_participants.exclude(
            user_id__in=demo_enrolled_user_ids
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
            "available_participants": available_participants,
            "move_candidates_by_enrollment": move_candidates_by_enrollment,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def move_participant_to_run(
    request, slug, enrollment_id, ctx = None
):
    """
    Move a participant from their current run(s) to another run.

    Removes the participant from ALL runs of this course and enrolls them
    in the target run. Test results are preserved (Requirement 3).
    
    The move offers only runs the participant is not already enrolled in
    (Requirement 4).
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

    target_run_id = request.POST.get("target_run_id")
    if not target_run_id:
        messages.error(request, "Please select a target run.")
        return redirect(
            "courses:course_run_enrollments",
            slug=slug,
            course_run_id=enrollment.course_run_id,
        )

    target_run = get_object_or_404(CourseRun, id=target_run_id, course=course)

    # Requirement 4: verify participant is not already in the target run
    if CourseRunEnrollment.objects.filter(
        user=enrollment.user, course_run=target_run
    ).exists():
        messages.error(
            request,
            f"{enrollment.user.username} is already enrolled in {target_run.title}.",
        )
        return redirect(
            "courses:course_run_enrollments",
            slug=slug,
            course_run_id=enrollment.course_run_id,
        )

    username = enrollment.user.username
    target_title = target_run.title

    # Requirement 3: Move preserves test results by removing ALL enrollments and re-enrolling
    # in the target run only. Test registrations/results are NOT deleted.

    # Delete all course run enrollments for this user in this course
    CourseRunEnrollment.objects.filter(
        user=enrollment.user,
        course_run__course=course,
    ).delete()

    # Enroll them in the target run with sequence based on current max
    max_seq = CourseRunEnrollment.objects.filter(
        course_run=target_run
    ).aggregate(max_seq=models.Max("sequence"))
    next_seq = (max_seq["max_seq"] or 0) + 1

    try:
        CourseRunEnrollment.objects.create(
            user=enrollment.user,
            course_run=target_run,
            sequence=next_seq,
        )
        messages.success(request, f"Moved {username} to {target_title}.")
    except Exception as e:
        messages.error(request, f"Could not move participant: {e}")

    return redirect(
        "courses:course_run_enrollments",
        slug=slug,
        course_run_id=target_run.id,
    )


@login_required
@with_course_context(require_instructor=True)
def enroll_participant_in_run(
    request, slug, course_run_id, ctx = None
):
    """
    Enroll a participant in this course run.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method != "POST":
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
@with_course_context(require_instructor=True)
def remove_participant_from_run(
    request, slug, enrollment_id, ctx = None
):
    """
    Remove a participant from this course run.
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

    username = enrollment.user.username
    run_title = enrollment.course_run.title
    course_run_id = enrollment.course_run.id

    enrollment.delete()
    messages.success(request, f"Removed {username} from {run_title}.")

    return redirect("courses:course_run_enrollments", slug=slug, course_run_id=course_run_id)

