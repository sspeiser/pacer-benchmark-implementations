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
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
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
    UnitProgress,
)
from .services import ProgressCalculator

User = get_user_model()


def _get_instructor_runs(course, user):
    """Get active course runs for a course where the user is the assigned instructor."""
    return (
        CourseRun.objects.filter(
            course=course, status=CourseRun.Status.ACTIVE, instructor=user
        )
        .order_by("-start_date")
    )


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
            "instructor_runs": _get_instructor_runs(course, request.user),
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
            "instructor_runs": _get_instructor_runs(ctx.course, request.user),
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
            "instructor_runs": _get_instructor_runs(ctx.course, request.user),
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
    List all course runs for a course in a table.

    Supports filtering by status and scope (my runs / all runs).
    Sorted by semester descending (newest first), then study program,
    then course level ascending. Runs with unset semester sort last.

    The enrolled count excludes staff-role users and demo-run enrollments.
    """
    assert ctx is not None
    course = ctx.course

    # Count enrolled participants excluding staff and demo-run enrollments
    from django.db.models import (
        Case,
        CharField,
        IntegerField,
        OuterRef,
        Q,
        Subquery,
        Value,
        When,
    )

    valid_enrollment_count = CourseRunEnrollment.objects.filter(
        course_run=OuterRef("pk"),
    ).exclude(
        Q(user__is_staff=True) | Q(course_run__status=CourseRun.Status.DEMO)
    ).values("course_run").annotate(cnt=Count("id")).values("cnt")

    runs = CourseRun.objects.filter(course=course).annotate(
        num_test_dates=Count("test_dates"),
        num_enrolled_valid=Subquery(valid_enrollment_count, output_field=IntegerField()),
    )
    # Fill None values with 0 for runs with no valid enrollments
    runs = runs.annotate(
        num_enrolled=Case(
            When(num_enrolled_valid__isnull=True, then=Value(0)),
            default="num_enrolled_valid",
            output_field=IntegerField(),
        )
    )

    # Filter by status
    status_filter = request.GET.get("status", "all")
    if status_filter and status_filter != "all":
        runs = runs.filter(status=status_filter)

    # Filter by scope: "my" shows only runs assigned to current user
    scope = request.GET.get("scope", "all")
    if scope == "my":
        runs = runs.filter(instructor=request.user)

    # Sort: semester descending (NULL last), study program ascending, course level ascending
    # Use CASE for NULL handling in semester sort
    runs = runs.annotate(
        _semester_sort=Case(
            When(semester__isnull=True, then=Value("")),
            When(semester__isnull=False, then="semester"),
            output_field=CharField(),
        )
    ).order_by("-_semester_sort", "study_program", "course_level")

    return render(
        request,
        "courses/manage_course_runs.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "instructor_runs": _get_instructor_runs(course, request.user),
            "course_runs": runs,
            "status_filter": status_filter,
            "scope": scope,
            "status_choices": CourseRun.Status.choices,
        },
    )


@login_required
@with_course_context()
def create_course_run(
    request, slug, ctx = None
):
    """
    Create a new course run. Only instructors (or staff) may create runs.
    """
    assert ctx is not None

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect("courses:manage_course_runs", slug=slug)

    course = ctx.course

    if request.method == "POST":
        form = CourseRunForm(request.POST, course=course)
        if form.is_valid():
            run = CourseRun.objects.create(
                course=course,
                title=form.cleaned_data["title"],
                semester=form.cleaned_data.get("semester") or None,
                study_program=form.cleaned_data.get("study_program") or None,
                course_level=form.cleaned_data.get("course_level") or None,
                instructor=form.cleaned_data.get("instructor"),
                status=form.cleaned_data["status"],
                start_date=form.cleaned_data["start_date"],
                end_date=form.cleaned_data["end_date"],
                weeks=form.cleaned_data["weeks"],
                excluded_weeks=form.cleaned_data["excluded_weeks"],
                test_date_count=form.cleaned_data["test_date_count"],
            )
            messages.success(request, "Course run created.")
            return redirect("courses:manage_course_runs", slug=slug)
    else:
        form = CourseRunForm(course=course)

    return render(
        request,
        "courses/courserun_form.html",
        {
            "form": form,
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "instructor_runs": _get_instructor_runs(course, request.user),
            "editing": False,
        },
    )


@login_required
@with_course_context()
def edit_course_run(
    request, slug, run_id, ctx = None
):
    """
    Edit an existing course run. Only instructors (or staff) may edit runs.
    """
    assert ctx is not None

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect("courses:manage_course_runs", slug=slug)

    course = ctx.course

    run = get_object_or_404(CourseRun, id=run_id, course=course)

    if request.method == "POST":
        form = CourseRunForm(request.POST, course=course)
        if form.is_valid():
            run.title = form.cleaned_data["title"]
            run.semester = form.cleaned_data.get("semester") or None
            run.study_program = form.cleaned_data.get("study_program") or None
            run.course_level = form.cleaned_data.get("course_level") or None
            run.instructor = form.cleaned_data.get("instructor")
            run.status = form.cleaned_data["status"]
            run.start_date = form.cleaned_data["start_date"]
            run.end_date = form.cleaned_data["end_date"]
            run.weeks = form.cleaned_data["weeks"]
            run.excluded_weeks = form.cleaned_data["excluded_weeks"]
            run.test_date_count = form.cleaned_data["test_date_count"]
            run.save()
            messages.success(request, "Course run updated.")
            return redirect("courses:manage_course_runs", slug=slug)
    else:
        form = CourseRunForm(
            initial={
                "title": run.title,
                "semester": run.semester or "",
                "study_program": run.study_program or "",
                "course_level": run.course_level or "",
                "instructor": run.instructor_id,
                "status": run.status,
                "start_date": run.start_date,
                "end_date": run.end_date,
                "weeks": run.weeks,
                "excluded_weeks": ", ".join(str(w) for w in (run.excluded_weeks or [])),
                "test_date_count": run.test_date_count,
            },
            course=course,
        )

    return render(
        request,
        "courses/courserun_form.html",
        {
            "form": form,
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "instructor_runs": _get_instructor_runs(course, request.user),
            "editing": True,
            "run": run,
        },
    )


@login_required
@with_course_context()
def run_test_dates(
    request, slug, course_run_id, ctx = None
):
    """
    Show all test dates for a specific course run.

    Offers recording results, exporting registrations, and generating new test dates.
    """
    assert ctx is not None
    course = ctx.course

    course_run = get_object_or_404(
        CourseRun.objects.select_related("course"),
        id=course_run_id,
        course=course,
    )

    test_dates = (
        TestDate.objects.filter(course_run=course_run)
        .prefetch_related(
            "registrations__user",
            "registrations__test",
        )
        .order_by("scheduled_at")
    )

    return render(
        request,
        "courses/run_test_dates.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": f"run_{course_run.id}",
            "instructor_runs": _get_instructor_runs(course, request.user),
            "course_run": course_run,
            "test_dates": test_dates,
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
            return redirect("courses:run_test_dates", slug=slug, course_run_id=course_run_id)
    else:
        form = CreateTestDatesForm()

    return render(
        request,
        "courses/create_test_dates.html",
        {
            "form": form,
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": f"run_{course_run_id}",
            "instructor_runs": _get_instructor_runs(ctx.course, request.user),
            "course_run_id": course_run_id,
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
            "instructor_runs": _get_instructor_runs(course, request.user),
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
            "active_tab": f"run_{course_run.id}",
            "instructor_runs": _get_instructor_runs(course, request.user),
            "weeks": weeks,
            "columns": columns,
            "course_run": course_run,
        },
    )


def _get_next_not_yet_passed_test(course, user):
    """
    Find the lowest-numbered test in the course for which the user has no
    recorded passing result. A passing result requires attended=True and
    passed=True on some TestResult linked to a registration of this user
    for that test.
    """
    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    if not tests:
        return None

    # Find tests that have a passing result for this user
    passed_test_ids = set(
        TestRegistration.objects.filter(
            user=user, test__course=course
        )
        .filter(result__attended=True, result__passed=True)
        .values_list("test_id", flat=True)
    )

    for test in tests:
        if test.id not in passed_test_ids:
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

    Also allows adding walk-in participants and changing the test of a
    registration.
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
        save_errors = []
        for reg in registrations:
            prefix = f"reg_{reg.id}"
            attended = request.POST.get(f"{prefix}_attended") == "on"
            percentage_str = request.POST.get(f"{prefix}_percentage", "").strip()
            passed_str = request.POST.get(f"{prefix}_passed", "")
            notes = request.POST.get(f"{prefix}_notes", "").strip()

            student_name = reg.user.get_full_name() or reg.user.username

            percentage = None
            if percentage_str:
                with contextlib.suppress(ValueError):
                    percentage = float(percentage_str)
                if percentage is not None and (percentage < 0 or percentage > 100):
                    save_errors.append(
                        f"{student_name}: score must be between 0 and 100 "
                        f"(got {percentage_str})."
                    )
                    percentage = None

            passed = None
            if passed_str == "true":
                passed = True
            elif passed_str == "false":
                passed = False

            TestResult.objects.update_or_create(
                test_registration=reg,
                defaults={
                    "attended": attended,
                    "percentage": percentage,
                    "passed": passed,
                    "notes": notes,
                    "recorded_by": request.user,
                },
            )

        if save_errors:
            for err in save_errors:
                messages.error(request, err)
        else:
            messages.success(request, "Test results saved successfully.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    # Gather context for walk-in and change-test UI
    course_tests = list(Test.objects.filter(course=course).order_by("running_number"))

    # All course participants (the add form lists all; backend checks duplicates)
    all_participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .select_related("user")
        .order_by("user__username")
    )

    # Build mapping: user_id -> next-not-yet-passed test_id (for JS default in add form)
    available_default_tests = {}
    for cu in all_participants:
        nxt = _get_next_not_yet_passed_test(course, cu.user)
        if nxt is not None:
            available_default_tests[cu.user_id] = nxt.id

    # Build mapping: registration user_id -> next-not-yet-passed test_id (for change-test default)
    registration_default_tests = {}
    for reg in registrations:
        nxt = _get_next_not_yet_passed_test(course, reg.user)
        if nxt is not None:
            registration_default_tests[reg.user_id] = nxt.id

    return render(
        request,
        "courses/instructor/record_test_results.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": f"run_{test_date.course_run.id}",
            "instructor_runs": _get_instructor_runs(course, request.user),
            "test_date": test_date,
            "registrations": registrations,
            "course_tests": course_tests,
            "available_participants": all_participants,
            "available_default_tests": json.dumps(available_default_tests),
            "registration_default_tests": registration_default_tests,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def add_walk_in(
    request,
    slug,
    test_date_id,
    ctx = None,
):
    """
    Register a walk-in participant for a test on this date.

    The participant is chosen from course participants not yet registered
    for this test date. The test defaults to the participant's next
    not-yet-passed test but the instructor may choose any test.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method != "POST":
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run__course=course
    )

    user_id = request.POST.get("user_id")
    test_id = request.POST.get("test_id", "")

    if not user_id:
        messages.error(request, "Please select a participant.")
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    user = get_object_or_404(User, id=user_id)

    # Verify the user is a course participant
    if not CourseUser.objects.filter(
        course=course, user=user, is_participant=True
    ).exists():
        messages.error(request, f"{user.username} is not a participant of this course.")
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    # Resolve test: explicit choice or next not-yet-passed
    chosen_test = None
    if test_id:
        try:
            chosen_test = Test.objects.get(id=test_id, course=course)
        except (Test.DoesNotExist, ValueError):
            pass

    if chosen_test is None:
        # Default to next not-yet-passed test
        chosen_test = _get_next_not_yet_passed_test(course, user)

    if chosen_test is None:
        messages.error(
            request,
            f"Cannot add {user.username}: no next not-yet-passed test and no test selected.",
        )
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    # Check for duplicate registration
    if TestRegistration.objects.filter(
        user=user, test=chosen_test, test_date=test_date
    ).exists():
        messages.error(
            request,
            f"{user.username} is already registered for {chosen_test.title} on this date.",
        )
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    # Create registration
    TestRegistration.objects.create(
        user=user, test=chosen_test, test_date=test_date
    )

    messages.success(
        request,
        f"Registered {user.username} for {chosen_test.title}.",
    )

    return redirect(
        "courses:record_test_results", slug=slug, test_date_id=test_date_id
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
    Change the test a registration is for (on the same test date).

    The new test defaults to the participant's next not-yet-passed test but
    the instructor may choose any test. Any existing score, pass/fail,
    attendance, and notes are preserved.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method != "POST":
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run__course=course
    )

    reg_id = request.POST.get("registration_id")
    test_id = request.POST.get("test_id", "")

    if not reg_id:
        messages.error(request, "Please select a registration.")
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    registration = get_object_or_404(
        TestRegistration, id=reg_id, test_date=test_date, test__course=course
    )

    # Resolve test: explicit choice or next not-yet-passed
    chosen_test = None
    if test_id:
        try:
            chosen_test = Test.objects.get(id=test_id, course=course)
        except (Test.DoesNotExist, ValueError):
            pass

    if chosen_test is None:
        # Default to next not-yet-passed test
        chosen_test = _get_next_not_yet_passed_test(course, registration.user)

    if chosen_test is None:
        messages.error(
            request,
            f"Cannot change test for {registration.user.username}: no next not-yet-passed test and no test selected.",
        )
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    # Check for duplicate (same user, same test, same date)
    if registration.test_id == chosen_test.id:
        messages.info(
            request,
            f"{registration.user.username} is already registered for {chosen_test.title} on this date.",
        )
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    if TestRegistration.objects.filter(
        user=registration.user, test=chosen_test, test_date=test_date
    ).exists():
        messages.error(
            request,
            f"{registration.user.username} is already registered for {chosen_test.title} on this date.",
        )
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    old_test_title = registration.test.title
    registration.test = chosen_test
    registration.save(update_fields=["test"])

    messages.success(
        request,
        f"Moved {registration.user.username}'s registration from {old_test_title} to {chosen_test.title}.",
    )

    return redirect(
        "courses:record_test_results", slug=slug, test_date_id=test_date_id
    )


@login_required
@with_course_context()
def run_overview(
    request, slug, course_run_id, ctx = None
):
    """
    Instructor overview of participants enrolled in a specific course run.

    Shows exactly the participants enrolled in that run — not all participants
    of the underlying course. Each row shows progress data and status badge.

    Supports CSV export via ?format=csv query parameter.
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
        filename = f"run_{course_run_id}_overview.csv"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'

        writer = csv.writer(response)
        writer.writerow([
            "Name",
            "Username",
            "Email",
            "Pace",
            "Units Completed",
            "Units Due",
            "Units %",
            "Tests Completed",
            "Tests Due",
            "Tests %",
            "Test Failures",
            "Open Failures",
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
                p.units_completed,
                p.units_due,
                f"{p.units_percentage}%",
                p.tests_completed,
                p.tests_due,
                f"{p.tests_percentage}%",
                p.total_test_failures,
                p.open_failures if p.open_failures is not None else "",
                p.days_since_last_attended if p.days_since_last_attended is not None else "",
                "Yes" if p.has_future_registration else "",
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

    # Build next-test summary: one row per course test
    all_tests = list(Test.objects.filter(course=course).order_by("running_number"))
    next_test_summary = []
    for test in all_tests:
        up_next = 0
        second_or_later = 0
        for p in participants:
            if p.next_test_number == test.running_number:
                up_next += 1
                if p.open_failures is not None and p.open_failures > 0:
                    second_or_later += 1
        next_test_summary.append({
            "test": test,
            "up_next": up_next,
            "second_or_later": second_or_later,
        })

    return render(
        request,
        "courses/run_overview.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": f"run_{course_run_id}",
            "instructor_runs": _get_instructor_runs(course, request.user),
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
def run_enrollments(
    request, slug, course_run_id, ctx = None
):
    """
    Manage enrollments for a specific course run.

    Lists enrolled participants with their emails and provides controls to
    enroll new participants, remove existing ones, and move them to another run.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    # Enrolled participants in this run
    enrolled_enrollments = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .order_by("user__username")
    )

    # Participants not yet enrolled in this run (available to enroll)
    enrolled_user_ids = {e.user_id for e in enrolled_enrollments}
    available_participants = (
        CourseUser.objects.filter(
            course=course, is_participant=True
        ).exclude(user_id__in=enrolled_user_ids).select_related("user").order_by("user__username")
    )

    # Build per-user candidate run lists for the move control:
    # runs they're not already enrolled in (and not the current run)
    enrollment_candidates = {}
    for enrollment in enrolled_enrollments:
        user_run_ids = set(CourseRunEnrollment.objects.filter(
            user=enrollment.user, course_run__course=course
        ).values_list("course_run_id", flat=True))
        candidates = CourseRun.objects.filter(
            course=course
        ).exclude(id__in=user_run_ids).order_by("start_date")
        if candidates.exists():
            enrollment_candidates[enrollment.id] = list(candidates)

    return render(
        request,
        "courses/run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": f"run_{course_run_id}",
            "instructor_runs": _get_instructor_runs(course, request.user),
            "course_run": course_run,
            "enrolled_enrollments": enrolled_enrollments,
            "available_participants": available_participants,
            "enrollment_candidates": enrollment_candidates,
        },
    )


@login_required
@with_course_context()
def enroll_in_run(
    request, slug, course_run_id, ctx = None
):
    """
    Enroll a course participant in a specific course run.

    POST handler: selects a participant and adds them to the run.
    Only instructors (or staff) may perform this action.
    """
    assert ctx is not None

    if request.method != "POST":
        return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)

    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    course_user_id = request.POST.get("course_user_id")
    if not course_user_id:
        messages.error(request, "Please select a participant.")
        return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)

    course_user = get_object_or_404(
        CourseUser, id=course_user_id, course=course, is_participant=True
    )

    # Check if already enrolled in this run
    if CourseRunEnrollment.objects.filter(
        user=course_user.user, course_run=course_run
    ).exists():
        messages.info(
            request,
            f"{course_user.user.username} is already enrolled in {course_run.title}.",
        )
    else:
        # Determine sequence: next available number for this user
        existing_sequences = list(
            CourseRunEnrollment.objects.filter(user=course_user.user).values_list("sequence", flat=True)
        )
        next_seq = max(existing_sequences, default=0) + 1

        CourseRunEnrollment.objects.create(
            user=course_user.user, course_run=course_run, sequence=next_seq
        )
        messages.success(
            request,
            f"Enrolled {course_user.user.username} in {course_run.title}.",
        )

    return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)


@login_required
@with_course_context()
def remove_from_run(
    request, slug, course_run_id, enrollment_id, ctx = None
):
    """
    Remove a participant from a specific course run.

    POST handler: removes the enrollment but keeps their course-level participation.
    Only instructors (or staff) may perform this action.
    """
    assert ctx is not None

    if request.method != "POST":
        return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)

    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    enrollment = get_object_or_404(
        CourseRunEnrollment, id=enrollment_id, course_run=course_run
    )

    username = enrollment.user.username
    enrollment.delete()

    messages.success(
        request,
        f"Removed {username} from {course_run.title}.",
    )

    return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)


@login_required
@with_course_context()
def move_to_run(
    request, slug, course_run_id, enrollment_id, ctx = None
):
    """
    Move a participant from one course run to another.

    The participant's test results are preserved (aggregated by test number
    across runs). The move reports "Moved <username> to <title>."
    Only instructors (or staff) may perform this action.
    """
    assert ctx is not None

    if request.method != "POST":
        return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)

    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)

    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    enrollment = get_object_or_404(
        CourseRunEnrollment, id=enrollment_id, course_run=course_run
    )

    target_run_id = request.POST.get("target_run_id")
    if not target_run_id:
        messages.error(request, "Please select a target run.")
        return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)

    target_run = get_object_or_404(CourseRun, id=target_run_id, course=course)

    # Ensure user is not already enrolled in the target run
    if CourseRunEnrollment.objects.filter(
        user=enrollment.user, course_run=target_run
    ).exists():
        messages.error(
            request,
            f"{enrollment.user.username} is already enrolled in {target_run.title}.",
        )
        return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)

    username = enrollment.user.username

    # Determine sequence for the target run
    existing_sequences = list(
        CourseRunEnrollment.objects.filter(user=enrollment.user).values_list("sequence", flat=True)
    )
    next_seq = max(existing_sequences, default=0) + 1

    # Remove from source run and add to target run
    enrollment.delete()
    CourseRunEnrollment.objects.create(
        user=enrollment.user, course_run=target_run, sequence=next_seq
    )

    messages.success(
        request,
        f"Moved {username} to {target_run.title}.",
    )

    return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)


@login_required
@with_course_context(require_instructor=True)
def student_detail(
    request, slug, user_id, ctx = None
):
    """
    Read-only detail page for a single student.

    Shows the student's headline statistics, course run enrollments,
    unit progress, and complete test history across their whole history
    in the course.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    from django.utils import timezone as dj_timezone

    from .services import ProgressCalculator

    # Fetch the student user; ensure they are a participant of this course
    student_user = get_object_or_404(
        User, id=user_id
    )
    course_user_obj = get_object_or_404(
        CourseUser,
        user=student_user,
        course=course,
        is_participant=True,
    )

    # --- Statistics (reuse the ProgressCalculator to match run overview) ---
    calc = ProgressCalculator(course)

    # Unit progress statuses for this student
    unit_statuses = calc.get_statuses_for_user(student_user)

    # Compute statistics from unit progress
    now = dj_timezone.now()

    # Count due/completed/overdue etc. — mirror run_overview logic
    units_completed = sum(
        1 for u in unit_statuses
        if u.status.value in ("completed", "completed_late") and u.due_date is not None and u.due_date <= now
    )
    units_due = sum(
        1 for u in unit_statuses
        if u.due_date is not None and u.due_date <= now
    )
    overdue_units_count = units_due - units_completed

    # Test registrations — full history across all runs
    all_registrations = (
        TestRegistration.objects.filter(
            user=student_user, test__course=course
        )
        .select_related("test", "test_date", "result")
        .order_by("test_date__scheduled_at", "test__running_number")
    )

    # Compute test statistics (match run overview)
    all_tests = list(Test.objects.filter(course=course).order_by("running_number"))
    tests_completed_count = 0
    tests_due_count = 0
    overdue_tests_count = 0

    test_schedule = calc._build_test_schedule(course_user_obj.pace, user=student_user)
    for test in all_tests:
        due_date = test_schedule.get(test.id)
        # Find the latest registration with a result for this test
        regs_for_test = [r for r in all_registrations if r.test_id == test.id]
        best_reg = None
        for r in regs_for_test:
            if hasattr(r, "result") and r.result:
                if r.result.passed:
                    best_reg = r
                    break
        if best_reg is None:
            best_reg = regs_for_test[-1] if regs_for_test else None

        is_passed = (
            best_reg
            and hasattr(best_reg, "result")
            and best_reg.result
            and best_reg.result.passed
        )

        if due_date and due_date <= now:
            tests_due_count += 1
            if is_passed:
                tests_completed_count += 1
            elif best_reg is None:
                overdue_tests_count += 1

    # Next test (not yet passed)
    next_test_obj = _get_next_not_yet_passed_test(course, student_user)

    # Course runs enrollment info
    enrollments = (
        CourseRunEnrollment.objects.filter(
            user=student_user, course_run__course=course
        )
        .select_related("course_run")
        .order_by("sequence")
    )

    # Count valid (non-demo) runs
    valid_enrollments = calc._get_valid_enrollments_for_user(student_user.id, course=course)
    course_runs_count = len(valid_enrollments)

    # Total test failures — count ALL failed sittings
    total_test_failures = 0
    for reg in all_registrations:
        if hasattr(reg, "result") and reg.result:
            if reg.result.attended and reg.result.passed is False:
                total_test_failures += 1

    # Open failures — failed sittings of next test only
    open_failures = None
    if next_test_obj is not None:
        next_test_regs = [r for r in all_registrations if r.test_id == next_test_obj.id]
        open_failures = sum(
            1 for reg in next_test_regs
            if hasattr(reg, "result") and reg.result
            and reg.result.attended and reg.result.passed is False
        )

    # Days since last attended
    days_since_last_attended = None
    last_attended_date = None
    for reg in all_registrations:
        if hasattr(reg, "result") and reg.result and reg.result.attended:
            if reg.test_date and reg.test_date.scheduled_at:
                if last_attended_date is None or reg.test_date.scheduled_at > last_attended_date:
                    last_attended_date = reg.test_date.scheduled_at
    if last_attended_date is not None:
        delta = now - last_attended_date
        days_since_last_attended = delta.days

    # Has future registration?
    has_future_registration = any(
        reg.test_date and reg.test_date.scheduled_at > now
        for reg in all_registrations
    )

    # Overall status
    if overdue_units_count >= 4 or overdue_tests_count >= 2:
        from .services.progress import ParticipantStatus as PS
        overall_status = PS.RED
    elif overdue_units_count >= 2 or overdue_tests_count >= 1:
        from .services.progress import ParticipantStatus as PS
        overall_status = PS.YELLOW
    else:
        from .services.progress import ParticipantStatus as PS
        overall_status = PS.GREEN

    # Units/Tests percentage
    units_percentage = round(units_completed / units_due * 100) if units_due > 0 else 0
    tests_percentage = round(tests_completed_count / tests_due_count * 100) if tests_due_count > 0 else 0

    # Build finished and in-progress unit lists
    units_finished = [u for u in unit_statuses if u.finished_at is not None]
    units_in_progress = [u for u in unit_statuses if u.started_at is not None and u.finished_at is None]

    return render(
        request,
        "courses/student_detail.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "participant_overview",
            "instructor_runs": _get_instructor_runs(course, request.user),
            "student_user": student_user,
            "course_user_obj": course_user_obj,
            # Statistics
            "course_runs_count": course_runs_count,
            "units_completed": units_completed,
            "units_due": units_due,
            "units_percentage": units_percentage,
            "tests_completed": tests_completed_count,
            "tests_due": tests_due_count,
            "tests_percentage": tests_percentage,
            "total_test_failures": total_test_failures,
            "open_failures": open_failures,
            "days_since_last_attended": days_since_last_attended,
            "has_future_registration": has_future_registration,
            "next_test_obj": next_test_obj,
            "pace": course_user_obj.pace,
            "overall_status": overall_status,
            # Course runs
            "enrollments": enrollments,
            # Unit progress
            "units_finished": sorted(units_finished, key=lambda u: u.unit_number),
            "units_in_progress": sorted(units_in_progress, key=lambda u: u.unit_number),
            # Test history
            "all_registrations": all_registrations,
        },
    )
