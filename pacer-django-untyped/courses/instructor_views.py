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
from django.db.models import Case, Count, IntegerField, Q, Value, When
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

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
from .services import ParticipantStatus, ProgressCalculator


def get_next_not_yet_passed_test(course, user):
    """
    Find the participant's next not-yet-passed test.

    This is the lowest-numbered test in the course for which the user has
    no recorded passing result (attended=True and passed=True).
    Returns None if the participant has passed every test.
    """
    all_tests = list(Test.objects.filter(course=course).order_by("running_number"))
    if not all_tests:
        return None

    # Get all registrations with results for this user in this course
    passing_test_ids = set()
    registrations_with_results = TestRegistration.objects.filter(
        user=user, test__course=course
    ).select_related("test", "result")
    for reg in registrations_with_results:
        if hasattr(reg, "result") and reg.result.attended and reg.result.passed:
            passing_test_ids.add(reg.test_id)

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
    Course-run list view.

    Shows every run of the course in a sortable, filterable table.
    Supports status filter and scope (My runs / All runs).
    Defaults to showing every run with no filter applied.
    """
    assert ctx is not None
    course = ctx.course

    qs = CourseRun.objects.filter(course=course).select_related(
        "instructor"
    ).annotate(
        num_test_dates=Count("test_dates"),
        num_enrolled=Count(
            Case(
                When(
                    ~Q(enrollments__course_run__status="demo"),
                    enrollments__user__is_staff=False,
                    then=Value(1),
                ),
                output_field=IntegerField(),
            ),
            distinct=True,
        ),
    )

    # Status filter
    status_filter = request.GET.get("status", "all")
    if status_filter and status_filter != "all":
        qs = qs.filter(status=status_filter)

    # Scope filter: My runs vs All runs
    scope = request.GET.get("scope", "all")
    if scope == "my" and not (request.user.is_staff or request.user.is_superuser):
        qs = qs.filter(instructor=request.user)

    # Sort: semester descending (empty last), study program ascending, course level ascending
    qs = qs.annotate(
        has_semester=Case(
            When(semester="", then=Value(0)),
            default=Value(1),
        ),
        sort_semester=Case(
            When(semester="", then=Value("")),
            default="semester",
        ),
    ).order_by("-has_semester", "-sort_semester", "study_program", "course_level")

    return render(
        request,
        "courses/manage_course_runs.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_runs": qs,
            "status_filter": status_filter,
            "scope": scope,
            "status_choices": CourseRun.Status.choices,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def create_course_run(
    request, slug, ctx = None
):
    """Create a new course run through an in-application form."""
    assert ctx is not None
    course = ctx.course

    if request.method == "POST":
        form = CourseRunForm(course, request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            CourseRun.objects.create(
                course=course,
                title=cd["title"],
                semester=cd.get("semester", ""),
                study_program=cd.get("study_program", ""),
                course_level=cd.get("course_level", ""),
                instructor=cd.get("instructor"),
                status=cd["status"],
                start_date=cd["start_date"],
                end_date=cd["end_date"],
                weeks=cd["weeks"],
                excluded_weeks=cd["excluded_weeks"],
                test_date_count=cd["test_date_count"],
            )
            messages.success(request, "Course run created.")
            return redirect("courses:manage_course_runs", slug=slug)
    else:
        form = CourseRunForm(course)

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
def edit_course_run(
    request, slug, course_run_id, ctx = None
):
    """Edit an existing course run."""
    assert ctx is not None
    course = ctx.course

    run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if request.method == "POST":
        form = CourseRunForm(course, data=request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            run.title = cd["title"]
            run.semester = cd.get("semester", "")
            run.study_program = cd.get("study_program", "")
            run.course_level = cd.get("course_level", "")
            run.instructor = cd.get("instructor")
            run.status = cd["status"]
            run.start_date = cd["start_date"]
            run.end_date = cd["end_date"]
            run.weeks = cd["weeks"]
            run.excluded_weeks = cd["excluded_weeks"]
            run.test_date_count = cd["test_date_count"]
            run.save()
            messages.success(request, "Course run updated.")
            return redirect("courses:manage_course_runs", slug=slug)
    else:
        form = CourseRunForm(
            course,
            initial={
                "title": run.title,
                "semester": run.semester,
                "study_program": run.study_program,
                "course_level": run.course_level,
                "instructor": run.instructor_id,
                "status": run.status,
                "start_date": run.start_date,
                "end_date": run.end_date,
                "weeks": run.weeks,
                "excluded_weeks": ", ".join(str(w) for w in (run.excluded_weeks or [])),
                "test_date_count": run.test_date_count,
            },
        )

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
@with_course_context(require_instructor=True)
def run_test_dates(
    request, slug, course_run_id, ctx = None
):
    """
    Run-scoped test dates page.

    Lists the run's test dates and offers:
    - Recording results (per test date)
    - Exporting registrations (per test date)
    - Generating new test dates
    """
    assert ctx is not None
    course = ctx.course

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)
    test_dates = (
        TestDate.objects.filter(course_run=course_run)
        .annotate(num_registrations=Count("registrations"))
        .order_by("scheduled_at")
    )

    return render(
        request,
        "courses/run_test_dates.html",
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
    request, slug, course_run_id, ctx = None
):
    """
    Generate test dates for a course run.

    Handles form submission to bulk-create test dates with regular intervals.
    Redirects to the run's test-dates page on success.
    """
    assert ctx is not None
    course_run = get_object_or_404(CourseRun, id=course_run_id)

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
            messages.success(request, "Test dates created.")
            return redirect(
                "courses:run_test_dates", slug=slug, course_run_id=course_run_id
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
@with_course_context()
def run_overview(
    request,
    slug,
    course_run_id,
    ctx = None,
):
    """
    Run-scoped participant overview.

    Shows exactly the participants enrolled in this run — not all participants
    of the underlying course — with their unit-completion and test-completion
    figures, failed count, next unit/test, and overall status badge.
    """
    assert ctx is not None
    course = ctx.course

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    calc = ProgressCalculator(course)
    participants = calc.get_run_overview(course_run)

    # Handle CSV export
    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        filename = f"{course.slug}_run_{course_run_id}_overview.csv"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'

        writer = csv.writer(response)
        writer.writerow([
            "Name",
            "Email",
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
        ])

        for p in participants:
            writer.writerow([
                p.display_name,
                p.email,
                p.pace,
                p.units_completed,
                p.units_due,
                f"{p.units_percentage}%",
                p.tests_completed,
                p.tests_due,
                f"{p.tests_percentage}%",
                p.total_test_failures,
                p.open_failures if p.open_failures is not None else "—",
                p.days_since_last_attended if p.days_since_last_attended is not None else "—",
                "Yes" if p.registered_ahead else "",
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
        up_next_count = 0
        second_plus_try = 0
        for p in participants:
            if p.next_test_id == test.id:
                up_next_count += 1
                if (p.open_failures is not None and p.open_failures > 0):
                    second_plus_try += 1
        next_test_summary.append({
            "test": test,
            "up_next": up_next_count,
            "second_plus_try": second_plus_try,
        })

    return render(
        request,
        "courses/run_overview.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": f"run_{course_run_id}",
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

    Lists participants enrolled in this run and allows adding, removing,
    or moving them to another run.
    """
    assert ctx is not None
    course = ctx.course

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    # Participants currently enrolled in this run
    enrolled = CourseRunEnrollment.objects.filter(
        course_run=course_run
    ).select_related("user").order_by("user__username")

    # All course participants not yet in this run (available to enroll)
    enrolled_user_ids = {e.user_id for e in enrolled}
    available = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .exclude(user_id__in=enrolled_user_ids)
        .select_related("user")
        .order_by("user__username")
    )

    # All course runs for this course (for move destination)
    all_course_runs = list(
        CourseRun.objects.filter(course=course).order_by("start_date")
    )

    # For each enrolled user, find which runs they are NOT in yet
    # (excluding the current run and any they're already enrolled in)
    move_options_map = {}  # enrollment_id -> list of candidate CourseRun objects
    if enrolled_user_ids:
        existing_enrollments = CourseRunEnrollment.objects.filter(
            course_run__course=course, user_id__in=enrolled_user_ids
        ).values_list("user_id", "course_run_id")
        user_run_ids = {}
        for uid, cr_id in existing_enrollments:
            if uid not in user_run_ids:
                user_run_ids[uid] = set()
            user_run_ids[uid].add(cr_id)

        # Build move options per enrollment
        for enrollment in enrolled:
            uid = enrollment.user_id
            enrolled_in = user_run_ids.get(uid, set())
            candidates = [
                r for r in all_course_runs
                if r.id != course_run.id and r.id not in enrolled_in
            ]
            move_options_map[enrollment.id] = candidates

    return render(
        request,
        "courses/run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": f"run_{course_run_id}",
            "course_run": course_run,
            "enrolled": enrolled,
            "available": available,
            "move_options_map": move_options_map,
        },
    )


@login_required
@with_course_context()
def run_enroll_participant(
    request, slug, course_run_id, ctx = None
):
    """
    Enroll a participant in this course run.

    POST: selects a course_user_id from the participants not yet enrolled.
    """
    assert ctx is not None
    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=ctx.course)

    if request.method != "POST":
        return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)

    course_user_id = request.POST.get("course_user_id")
    if not course_user_id:
        messages.error(request, "No participant selected.")
        return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)

    course_user = get_object_or_404(
        CourseUser, id=course_user_id, course=ctx.course, is_participant=True
    )

    # Check not already enrolled in this run
    if CourseRunEnrollment.objects.filter(
        user=course_user.user, course_run=course_run
    ).exists():
        messages.warning(
            request, f"{course_user.user.username} is already enrolled in {course_run.title}."
        )
    else:
        CourseRunEnrollment.objects.create(
            user=course_user.user, course_run=course_run
        )
        messages.success(
            request, f"Enrolled {course_user.user.username} in {course_run.title}."
        )

    return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)


@login_required
@with_course_context()
def run_remove_participant(
    request, slug, course_run_id, ctx = None
):
    """
    Remove a participant from this course run.

    POST: removes the CourseRunEnrollment record.
    """
    assert ctx is not None
    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=ctx.course)

    if request.method != "POST":
        return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)

    enrollment_id = request.POST.get("enrollment_id")
    if not enrollment_id:
        messages.error(request, "No enrollment selected.")
        return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)

    enrollment = get_object_or_404(
        CourseRunEnrollment, id=enrollment_id, course_run=course_run
    )

    username = enrollment.user.username
    enrollment.delete()
    messages.success(request, f"Removed {username} from {course_run.title}.")

    return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)


@login_required
@with_course_context()
def run_move_participant(
    request, slug, course_run_id, ctx = None
):
    """
    Move a participant from this course run to another.

    POST: removes the CourseRunEnrollment from this run and creates one in the target run.
    Test results are preserved because they are not tied to enrollments.
    """
    assert ctx is not None
    if not ctx.is_instructor:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)

    course = ctx.course
    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if request.method != "POST":
        return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)

    enrollment_id = request.POST.get("enrollment_id")
    target_run_id = request.POST.get("target_run_id")

    if not enrollment_id or not target_run_id:
        messages.error(request, "Missing enrollment or target run.")
        return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)

    enrollment = get_object_or_404(
        CourseRunEnrollment, id=enrollment_id, course_run=course_run
    )
    target_run = get_object_or_404(CourseRun, id=target_run_id, course=course)

    # Don't allow moving to the same run or a run the user is already in
    if target_run.id == course_run.id:
        messages.warning(request, f"Participant is already in {target_run.title}.")
        return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)

    if CourseRunEnrollment.objects.filter(
        user=enrollment.user, course_run=target_run
    ).exists():
        messages.warning(
            request, f"{enrollment.user.username} is already enrolled in {target_run.title}."
        )
        return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)

    username = enrollment.user.username

    # Remove from source run
    enrollment.delete()

    # Create enrollment in target run
    CourseRunEnrollment.objects.create(
        user=enrollment.user, course_run=target_run
    )

    messages.success(request, f"Moved {username} to {target_run.title}.")

    return redirect("courses:run_enrollments", slug=slug, course_run_id=course_run_id)


class _StudentStats:
    """Holds computed statistics for one student in one course."""

    def __init__(
        self,
        course_runs_count,
        units_completed,
        units_due,
        tests_completed,
        tests_due,
        total_test_failures,
        open_failures,
        days_since_last_attended,
        registered_ahead,
        next_test_number,
        next_test_title,
        pace,
        status,
    ):
        self.course_runs_count = course_runs_count
        self.units_completed = units_completed
        self.units_due = units_due
        self.tests_completed = tests_completed
        self.tests_due = tests_due
        self.total_test_failures = total_test_failures
        self.open_failures = open_failures
        self.days_since_last_attended = days_since_last_attended
        self.registered_ahead = registered_ahead
        self.next_test_number = next_test_number
        self.next_test_title = next_test_title
        self.pace = pace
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


@login_required
@with_course_context()
def student_detail(
    request, slug, user_id, ctx = None,
):
    """
    Read-only detail page for a single student.

    Shows the student's statistics, course runs, unit progress, and full
    test history — aggregated across their whole history in the course.
    """
    assert ctx is not None
    course = ctx.course

    from courses.models import CourseRunEnrollment

    student_user = get_object_or_404(get_user_model(), id=user_id)

    # Ensure the student is a participant of this course
    course_user = get_object_or_404(
        CourseUser,
        user=student_user,
        course=course,
        is_participant=True,
    )

    pace = course_user.pace or "normal"

    # ---- Gather statistics (same logic as get_run_overview) ----
    calc = ProgressCalculator(course)

    # Load enrollments for this user
    all_enrollments_for_user = CourseRunEnrollment.objects.filter(
        course_run__course=course,
        user=student_user,
    ).select_related("course_run")
    user_runs = list(all_enrollments_for_user.values_list("course_run", flat=True))
    user_runs_qs = CourseRun.objects.filter(id__in=user_runs)
    user_runs_objects = list(user_runs_qs)

    # Non-demo run count
    non_demo_count = sum(
        1 for r in user_runs_objects if r.status != CourseRun.Status.DEMO
    )

    # Load units and tests
    units = list(Unit.objects.filter(course=course).order_by("running_number"))
    tests = list(Test.objects.filter(course=course).order_by("running_number"))

    # Unit progress
    all_progress = UnitProgress.objects.filter(
        unit__course=course, user=student_user
    )
    progress_lookup = {p.unit_id: p for p in all_progress}

    # Test registrations with results — across ALL runs
    all_regs = TestRegistration.objects.filter(
        test__course=course, user=student_user,
    ).select_related("result", "test", "test_date")

    # Build registration lookup preferring passed results
    reg_lookup = {}  # test_id -> best registration
    for reg in all_regs:
        tid = reg.test_id
        existing = reg_lookup.get(tid)
        new_is_passed = (
            hasattr(reg, "result") and reg.result is not None and reg.result.passed
        )
        old_is_passed = (
            existing is not None and hasattr(existing, "result")
            and existing.result is not None and existing.result.passed
        )
        if new_is_passed or not old_is_passed:
            reg_lookup[tid] = reg

    # Build schedule
    unit_schedule = calc._build_schedule(pace, runs=user_runs_objects)
    test_schedule = calc._build_test_schedule(pace, runs=user_runs_objects)

    now = timezone.now()

    # Calculate unit stats
    units_completed = 0
    units_due = 0
    overdue_units = 0
    for unit in units:
        due_date = unit_schedule.get(unit.id)
        progress = progress_lookup.get(unit.id)
        is_finished = progress and progress.finished_at
        if due_date and due_date <= now:
            units_due += 1
            if is_finished:
                units_completed += 1
            else:
                overdue_units += 1

    # Calculate test stats
    tests_completed = 0
    tests_due = 0
    overdue_tests = 0
    total_test_failures = 0
    next_test_number = None
    next_test_title = None
    next_test_id_val = None

    # Total test failures across all registrations
    for reg in all_regs:
        if (hasattr(reg, "result") and reg.result is not None
                and reg.result.attended and reg.result.passed is False):
            total_test_failures += 1

    # Days since last attended
    last_attended_dt = None
    for reg in all_regs:
        if (hasattr(reg, "result") and reg.result is not None
                and reg.result.attended):
            dt = reg.test_date.scheduled_at
            if last_attended_dt is None or dt > last_attended_dt:
                last_attended_dt = dt

    days_since_last_attended = None
    if last_attended_dt is not None:
        days_since_last_attended = (now - last_attended_dt).days

    # Registered ahead?
    registered_ahead_flag = False
    for reg in all_regs:
        if reg.test_date.scheduled_at > now:
            registered_ahead_flag = True
            break

    for test in tests:
        due_date = test_schedule.get(test.id)
        reg = reg_lookup.get(test.id)
        is_passed = (reg and hasattr(reg, "result")
                     and reg.result and reg.result.passed)

        if due_date and due_date <= now:
            tests_due += 1
            if is_passed:
                tests_completed += 1
            elif not reg:
                overdue_tests += 1

        if not is_passed and next_test_number is None:
            next_test_number = test.running_number
            next_test_title = test.title
            next_test_id_val = test.id

    # Open failures
    open_failures = None
    if next_test_id_val is not None:
        open_failures = 0
        for reg in all_regs:
            if (reg.test_id == next_test_id_val and hasattr(reg, "result")
                    and reg.result is not None and reg.result.attended
                    and reg.result.passed is False):
                open_failures += 1

    # Overall status
    if overdue_units >= 4 or overdue_tests >= 2:
        overall_status = ParticipantStatus.RED
    elif overdue_units >= 2 or overdue_tests >= 1:
        overall_status = ParticipantStatus.YELLOW
    else:
        overall_status = ParticipantStatus.GREEN

    stats = _StudentStats(
        course_runs_count=non_demo_count,
        units_completed=units_completed,
        units_due=units_due,
        tests_completed=tests_completed,
        tests_due=tests_due,
        total_test_failures=total_test_failures,
        open_failures=open_failures,
        days_since_last_attended=days_since_last_attended,
        registered_ahead=registered_ahead_flag,
        next_test_number=next_test_number,
        next_test_title=next_test_title,
        pace=pace,
        status=overall_status,
    )

    # ---- Course runs the student is enrolled in ----
    enrollments = (
        CourseRunEnrollment.objects.filter(
            course_run__course=course, user=student_user,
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
            "status_css": run.status_css,
            "sequence": enrollment.sequence,
        })

    # ---- Unit progress ----
    finished_units = []
    in_progress_units = []
    for unit in units:
        progress = progress_lookup.get(unit.id)
        if not progress:
            continue
        if progress.finished_at:
            finished_units.append({
                "number": unit.running_number,
                "title": unit.title,
                "finished_at": progress.finished_at,
            })
        elif progress.started_at:
            in_progress_units.append({
                "number": unit.running_number,
                "title": unit.title,
                "started_at": progress.started_at,
            })

    # ---- Test history (one row per registration) ----
    registrations_ordered = TestRegistration.objects.filter(
        test__course=course, user=student_user,
    ).select_related("test", "test_date", "result").order_by(
        "test_date__scheduled_at", "test__running_number",
    )

    sittings = []
    for reg in registrations_ordered:
        has_result = hasattr(reg, "result") and reg.result is not None
        sitting = {
            "test": reg.test,
            "test_date": reg.test_date.scheduled_at,
            "has_result": has_result,
        }
        if has_result:
            result = reg.result
            sitting["attended"] = result.attended
            sitting["percentage"] = result.percentage
            sitting["passed"] = result.passed
            sitting["notes"] = result.notes
        sittings.append(sitting)

    return render(
        request,
        "courses/student_detail.html",
        {
            "course": course,
            "ctx": ctx,
            "student_user": student_user,
            "stats": stats,
            "run_list": run_list,
            "finished_units": finished_units,
            "in_progress_units": in_progress_units,
            "sittings": sittings,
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

    # Gather all participants for walk-in (duplicates are checked per user+test+date)
    participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .select_related("user")
        .order_by("user__username")
    )
    all_tests = list(Test.objects.filter(course=course).order_by("running_number"))
    test_by_id = {t.id: t for t in all_tests}

    # Build a mapping of user_id → next_not_yet_passed_test_id for the template
    registered_user_ids = set(registrations.values_list("user_id", flat=True))
    all_relevant_user_ids = registered_user_ids | {
        cu.user_id for cu in participants
    }
    test_passing_users = (
        TestRegistration.objects
        .filter(user_id__in=all_relevant_user_ids, test__course=course)
        .select_related("test", "result")
    )
    passing_test_ids_by_user = {}  # user_id → set of test_ids with passing results
    for reg in test_passing_users:
        if hasattr(reg, "result") and reg.result.attended and reg.result.passed:
            passing_test_ids_by_user.setdefault(reg.user_id, set()).add(reg.test_id)

    next_tests_by_user = {}
    all_test_ids_ordered = [t.id for t in all_tests]
    for uid in all_relevant_user_ids:
        passed_set = passing_test_ids_by_user.get(uid, set())
        for tid in all_test_ids_ordered:
            if tid not in passed_set:
                next_tests_by_user[uid] = tid
                break

    if request.method == "POST":
        errors = []
        for reg in registrations:
            prefix = f"reg_{reg.id}"
            attended = request.POST.get(f"{prefix}_attended") == "on"
            percentage_str = request.POST.get(f"{prefix}_percentage", "").strip()
            passed_str = request.POST.get(f"{prefix}_passed", "")
            notes = request.POST.get(f"{prefix}_notes", "").strip()

            defaults = {
                "attended": attended,
                "notes": notes,
                "recorded_by": request.user,
            }

            if percentage_str:
                try:
                    percentage = float(percentage_str)
                except ValueError:
                    student_name = reg.user.get_full_name() or reg.user.username
                    errors.append(
                        f"{student_name}: score must be a number between 0 and 100."
                    )
                    continue

                if percentage < 0 or percentage > 100:
                    student_name = reg.user.get_full_name() or reg.user.username
                    errors.append(
                        f"{student_name}: score must be between 0 and 100 "
                        f"(got {percentage})."
                    )
                    continue

                defaults["percentage"] = percentage

            if passed_str == "true":
                defaults["passed"] = True
            elif passed_str == "false":
                defaults["passed"] = False

            TestResult.objects.update_or_create(
                test_registration=reg,
                defaults=defaults,
            )

        if errors:
            for err in errors:
                messages.error(request, err)
        else:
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
            "participants": participants,
            "all_tests": all_tests,
            "test_by_id": test_by_id,
            "next_tests_by_user": next_tests_by_user,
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
    Register a walk-in participant for the current test date.

    POST: adds a TestRegistration for the chosen user and test on this test date.
    The registration is created with no result — attendance unmarked, score empty,
    pass/fail unset.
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

    user_id = request.POST.get("user_id")
    test_id = request.POST.get("test_id")

    if not user_id:
        messages.error(request, "No participant selected.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    user = get_object_or_404(get_user_model(), id=user_id)

    # Verify the user is a course participant
    if not CourseUser.objects.filter(
        course=course, user=user, is_participant=True
    ).exists():
        messages.error(request, f"{user.username} is not a participant of this course.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    # Default to next not-yet-passed test if no specific test chosen
    if not test_id:
        next_test = get_next_not_yet_passed_test(course, user)
        if next_test is None:
            messages.error(
                request,
                f"{user.username} has passed every test. Please choose a test.",
            )
            return redirect(
                "courses:record_test_results",
                slug=slug,
                test_date_id=test_date_id,
            )
        test = next_test
    else:
        test = get_object_or_404(Test, id=test_id, course=course)

    # Check for duplicate registration
    if TestRegistration.objects.filter(
        user=user, test=test, test_date=test_date
    ).exists():
        messages.warning(
            request,
            f"{user.username} is already registered for {test.title} on this date.",
        )
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    TestRegistration.objects.create(
        user=user, test=test, test_date=test_date
    )

    messages.success(
        request,
        f"Registered {user.username} for {test.title} on this date.",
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
    registration_id,
    ctx = None,
):
    """
    Change which test a registration is for (on the same test date).

    POST: changes the test on an existing registration. The registration stays
    on the same test date; only the test changes. Any existing score, pass/fail,
    attendance and note are preserved.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method != "POST":
        return redirect("courses:instructor_dashboard", slug=slug)

    test_id = request.POST.get("test_id")
    if not test_id:
        messages.error(request, "No test selected.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=request.POST.get("test_date_id"),
        )

    registration = get_object_or_404(
        TestRegistration, id=registration_id
    )

    # Verify the registration's test_date belongs to this course
    if registration.test_date.course_run.course_id != course.id:
        messages.error(request, "This registration does not belong to this course.")
        return redirect("courses:instructor_dashboard", slug=slug)

    new_test = get_object_or_404(Test, id=test_id, course=course)

    # Check for duplicate registration on this date
    if TestRegistration.objects.filter(
        user=registration.user, test=new_test, test_date=registration.test_date
    ).exists():
        messages.warning(
            request,
            f"{registration.user.username} is already registered for "
            f"{new_test.title} on this date.",
        )
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=registration.test_date_id,
        )

    old_test = registration.test
    registration.test = new_test
    registration.save()

    messages.success(
        request,
        f"Moved {registration.user.username}'s registration from "
        f"{old_test.title} to {new_test.title}.",
    )

    return redirect(
        "courses:record_test_results",
        slug=slug,
        test_date_id=registration.test_date_id,
    )
