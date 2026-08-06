"""
Instructor-specific views for course management.

All views in this file require instructor role, enforced by
@with_course_context(require_instructor=True).

The ctx object provides:
- ctx.course: The course being managed
- ctx.is_instructor: Always True in this file
- ctx.is_staff, ctx.is_superuser: Global permissions
"""


from django.utils import timezone
import csv
import json
import math
from datetime import timedelta

from django.contrib import messages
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
from .services.progress import ParticipantStatus
from django.contrib.auth import get_user_model
User = get_user_model()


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

    # Staff user IDs (to exclude from counts)
    staff_ids = set(User.objects.filter(is_staff=True).values_list("id", flat=True))

    course_runs_qs = (
        CourseRun.objects.filter(course=ctx.course)
        .select_related("instructor")
        .annotate(
            num_test_dates=Count("test_dates", distinct=True),
        )
    )

    status_choices = CourseRun.Status.choices
    valid_statuses = {value for value, _ in status_choices}

    status_filter = request.GET.get("status", "all")
    if status_filter in valid_statuses:
        course_runs_qs = course_runs_qs.filter(status=status_filter)
    else:
        status_filter = "all"

    scope = request.GET.get("scope", "all")
    if scope == "mine":
        course_runs_qs = course_runs_qs.filter(instructor_id=ctx.user_id)
    else:
        scope = "all"

    # Build the final list with enrollment counts.
    crs_list = []
    for cr in course_runs_qs.order_by("-semester", "study_program", "course_level"):
        enrolled_ids = set(
            CourseRunEnrollment.objects.filter(course_run=cr).values_list("user_id", flat=True)
        )
        # Exclude staff users from count.
        non_staff_ids = [uid for uid in enrolled_ids if uid not in staff_ids]
        cr.num_enrolled = len(non_staff_ids)
        crs_list.append(cr)

    return render(
        request,
        "courses/manage_course_runs.html",
        {
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_runs": crs_list,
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


# -- New views for run-specific overview and enrollments ----


class _RunParticipantRow:
    """Helper row for the course-run-overview participant table."""

    def __init__(self, user_id, username, email, units_completed,
                 units_due, tests_completed, tests_failed,
                 next_unit_number, next_unit_title, next_test_number,
                 next_test_title, status, tests_due,
                 course_runs_count=0):
        self.user_id = user_id
        self.username = username
        self.email = email
        self.units_completed = units_completed
        self.units_due = units_due
        self.tests_completed = tests_completed
        self.tests_due = tests_due
        self.tests_failed = tests_failed
        self.next_unit_number = next_unit_number
        self.next_unit_title = next_unit_title
        self.next_test_number = next_test_number
        self.next_test_title = next_test_title
        self.status = status
        self.course_runs_count = course_runs_count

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
        return f"{self.username}"


@login_required
@with_course_context(require_instructor=True)
def course_run_overview(
    request,
    slug,
    course_run_id,
    ctx=None,
):
    """
    A run's overview page.

    Shows the run's title, instructor + status badge, links to schedule /
    test-dates / enrollments, and a table of exactly the participants enrolled
    in this run.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(
        CourseRun, id=course_run_id, course=course
    )

    # Fetch enrolled users for this run.
    enrollments = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user", "course_run")
        .order_by("user__username")
    )
    enrolled_user_ids = {
        e.user_id for e in enrollments
    }

    calc = ProgressCalculator(course)

    participants = []
    if enrolled_user_ids:
        overview_for_run, eligible_user_ids = _compute_run_participants(
            course, enrolled_user_ids, course_run, calc
        )
        # Build ordered list by enrollment order (or alpha fallback)
        by_id = {r.user_id: r for r in overview_for_run}
        for e in enrollments:
            if e.user_id in by_id:
                participants.append(by_id[e.user_id])
    else:
        eligible_user_ids = set()

    total = len(participants)
    green_count = sum(1 for p in participants if p.status.name == "GREEN")
    yellow_count = sum(1 for p in participants if p.status.name == "YELLOW")
    red_count = sum(1 for p in participants if p.status.name == "RED")

    # Handle CSV export.
    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        filename = f"{course.slug}_run_{course_run_id}_participants.csv"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'

        writer = csv.writer(response)
        writer.writerow([
            "Name",
            "Username",
            "Email",
            "Units Completed",
            "Units Due",
            "Units %",
            "Tests Completed",
            "Tests Due",
            "Tests %",
            "Failed",
            "Next Unit",
            "Next Test",
            "Status",
        ])

        for p in participants:
            writer.writerow([
                p.display_name,
                p.username,
                p.email,
                p.units_completed,
                p.units_due,
                f"{p.units_percentage}%",
                p.tests_completed,
                p.tests_due,
                f"{p.tests_percentage}%",
                p.tests_failed,
                p.next_unit_title or "—",
                p.next_test_title or "—",
                p.status.label,
            ])
        return response

    # Determine instructor display.
    if course_run.instructor:
        instructor_display = course_run.instructor.username
    else:
        instructor_display = "Needs review"

    status_css_map = {
        CourseRun.Status.ACTIVE: "status-green",
        CourseRun.Status.COMPLETED: "status-grey",
        CourseRun.Status.DEMO: "status-yellow",
    }
    return render(
        request,
        "courses/course_run_overview.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": None,
            "course_run": course_run,
            "participants": participants,
            "stats": {
                "total": total,
                "green": green_count,
                "yellow": yellow_count,
                "red": red_count,
            },
            "instructor_display": instructor_display,
            "status_css": status_css_map.get(course_run.status, ""),
            "status_label": course_run.get_status_display(),
            "run_enrolled_user_ids": enrolled_user_ids,
            "eligible_for_move": eligible_user_ids,
        },
    )


def _compute_course_runs_counts_for_participants(participant_user_ids):
    """Return {user_id: count} for each user_id in the given set (non-Demo runs only)."""
    if not participant_user_ids:
        return {}
    enrollments = CourseRunEnrollment.objects.filter(
        user_id__in=participant_user_ids
    ).values_list("user_id", "course_run_id")
    user_run_sets = {}
    for uid, run_id in enrollments:
        user_run_sets.setdefault(uid, set()).add(run_id)
    if not user_run_sets:
        return {uid: 0 for uid in participant_user_ids}
    all_run_ids = set()
    for s in user_run_sets.values():
        all_run_ids.update(s)
    run_statuses = dict(
        CourseRun.objects.filter(id__in=all_run_ids).values_list("id", "status")
    )
    result = {}
    for uid, rids in user_run_sets.items():
        count = sum(1 for rid in rids if run_statuses.get(rid) != CourseRun.Status.DEMO)
        result[uid] = count
    return result


def _compute_run_participants(course, enrolled_user_ids, course_run, calc):
    """
    Compute per-participant stats.

    * Test results are aggregated by test number across every non-Demo run the
      participant has ever been enrolled in (R2/R9).
     * Progression figures exclude staff-role users and Demo-run enrollments (R6).   """
    units = list(Unit.objects.filter(course=course).order_by("running_number"))
    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    enrolled_user_ids_set = set(enrolled_user_ids)

    # --- Which non-Demo runs each enrolled user is in? ---
    all_enrollments = (
        CourseRunEnrollment.objects.select_related("course_run")
        .filter(course_run__course=course)
    )
    user_course_runs = {}  # uid -> list of non-demo course runs
    for e in all_enrollments:
        uid = e.user_id
        if uid not in enrolled_user_ids_set:
            continue
        if e.course_run.status != CourseRun.Status.DEMO:
            user_course_runs.setdefault(uid, []).append(e.course_run)

    # --- Every non-demo run's test-result data per user. ---
    demo_run_ids = set(CourseRun.objects.filter(
        course=course, status=CourseRun.Status.DEMO
    ).values_list("id", flat=True))
    demo_test_date_ids = (
        TestDate.objects.filter(course_run_id__in=demo_run_ids)
        .values_list("id", flat=True)
    ) if demo_run_ids else []
    reg_qs = (
        TestRegistration.objects.filter(
            test__course=course, user_id__in=enrolled_user_ids_set
        ).select_related("test", "result")
    )
    # filter out registrations from Demo runs' test dates
    if demo_test_date_ids:
        reg_qs = reg_qs.exclude(test_date_id__in=demo_test_date_ids)
    registrations_by_user_test = {}
    for r in reg_qs:
        registrations_by_user_test.setdefault(r.user_id, {}).setdefault(
            r.test_id, r
        )

    # --- Unit progress (not run-specific). ---
    progress_records = UnitProgress.objects.filter(
        unit__course=course, user_id__in=enrolled_user_ids_set
    ).select_related("unit")
    progress_by_user = {}
    for pr in progress_records:
        progress_by_user.setdefault(pr.user_id, {})[pr.unit_id] = pr

    # --- Pace map. ---
    pace_map = dict(
        CourseUser.objects.filter(
            course=course,
            user_id__in=enrolled_user_ids_set,
            is_participant=True,
        ).values_list("user_id", "pace")
    )
    for uid in enrolled_user_ids_set:
        if uid not in pace_map:
            pace_map[uid] = "normal"

    # --- Eligible users: non-staff with at least one non-Demo enrollment. ---
    staff_ids = set(User.objects.filter(is_staff=True).values_list("id", flat=True))
    eligible_user_ids = {
        uid for uid, runs in user_course_runs.items()
        if runs and uid not in staff_ids
    }

    now = timezone.now()
    results = []
    for user_id in enrolled_user_ids_set:
        if user_id not in eligible_user_ids:
            continue
        username = User.objects.filter(id=user_id).values_list("username", flat=True).first() or ""
        email = User.objects.filter(id=user_id).values_list("email", flat=True).first() or ""
        pace = pace_map.get(user_id, "normal")
        sched_runs = user_course_runs.get(user_id, [course_run])
        unit_schedule = calc._build_schedule(pace, runs=sched_runs)
        test_schedule = calc._build_test_schedule(pace, runs=sched_runs)
        progress_for_user = progress_by_user.get(user_id, {})
        regs_for_user = registrations_by_user_test.get(user_id, {})

        units_completed = 0
        units_due = 0
        overdue_units = 0
        next_unit_number = None
        next_unit_title = None
        for unit in units:
            due_date = unit_schedule.get(unit.id)
            prog = progress_for_user.get(unit.id)
            is_finished = bool(prog and prog.finished_at)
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
            reg = regs_for_user.get(test.id)
            has_passed = False
            is_failed = False
            if reg and hasattr(reg, "result") and reg.result:
                res = reg.result
                if res.passed is True:
                    has_passed = True
                elif res.passed is False:
                    is_failed = True
            if is_failed:
                tests_failed += 1
            if due_date and due_date <= now:
                tests_due += 1
                if has_passed:
                    tests_completed += 1
                elif not reg:
                    overdue_tests += 1
            if not has_passed and next_test_number is None:
                next_test_number = test.running_number
                next_test_title = test.title

        if overdue_units >= 4 or overdue_tests >= 2:
            status = ParticipantStatus.RED
        elif overdue_units >= 2 or overdue_tests >= 1:
            status = ParticipantStatus.YELLOW
        else:
            status = ParticipantStatus.GREEN
        course_runs_count = len(user_course_runs.get(user_id, []))
        results.append(_RunParticipantRow(
            user_id=user_id,
            username=username,
            email=email,
            units_completed=units_completed,
            units_due=units_due,
            tests_completed=tests_completed,
            tests_failed=tests_failed,
            next_unit_number=next_unit_number,
            next_unit_title=next_unit_title,
            next_test_number=next_test_number,
            next_test_title=next_test_title,
            status=status,
            tests_due=tests_due,
            course_runs_count=course_runs_count,
        ))
    return results, eligible_user_ids


@login_required
@with_course_context(require_instructor=True)
def course_run_enrollments(
    request,
    slug,
    course_run_id,
    ctx=None,
):
    """
    Enroll-remove participants on the run's own enrollments page.

    GET shows existing rosters + enrollment form.
    POST enrolls (add *course_user_id*), removes (POST per row), or moves
    a participant to another run.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(
        CourseRun, id=course_run_id, course=course
    )

    title = course_run.title or "Needs review"

    # Existing enrolled participants on this run.
    enrollments = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .order_by("user__username")
    )
    enrolled_user_ids = {e.user_id for e in enrollments}

    # All *other* course participants who are not yet in this run.
    all_participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .select_related("user")
        .order_by("user__username")
    )
    available_for_enrollment = [
        cu for cu in all_participants if cu.user_id not in enrolled_user_ids
    ]

    # Pre-fetch counts (non-Demo) for each enrolled participant.
    enrollment_counts = _compute_course_runs_counts_for_participants(enrolled_user_ids)

    # Candidate runs for the move select: non-Demo runs of this course that the participant
    # is NOT already enrolled in (excluding current run itself).
    for e in enrollments:
        if enrollment_counts.get(e.user.id, 0) <= 1:
            continue
        # Get runs user is in (non-demo only)
        user_runs = CourseRunEnrollment.objects.filter(
            user=e.user
        ).values_list("course_run_id", flat=True).distinct()
        e.eligible_target_runs = list(all_course_runs.exclude(
            id__in=user_runs,
            id=course_run.id,
        ))

    if request.method == "POST":
        # Check move-to-another-run action first.
        moved_id_str = request.POST.get("_move_user_id")
        target_run_id_str = request.POST.get("target_run_id")
        if moved_id_str and target_run_id_str:
            try:
                moved_user_id = int(moved_id_str)
                target_run_id = int(target_run_id_str)
            except ValueError:
                messages.error(request, "Invalid parameters.")
            else:
                if moved_user_id not in enrolled_user_ids:
                    messages.error(request, "User not enrolled in this run.")
                else:
                    try:
                        target_run = CourseRun.objects.get(
                            id=target_run_id, course=course
                        )
                    except (CourseRun.DoesNotExist, ValueError):
                        messages.error(request, "Invalid target run.")
                    else:
                        if CourseRunEnrollment.objects.filter(
                            user_id=moved_user_id, course_run=target_run
                        ).exists():
                            messages.warning(
                                request,
                                f"{target_run.title}: already enrolled.",
                            )
                        else:
                            target_title = target_run.title or "a run"
                            enrolled_enrollment = get_object_or_404(
                                CourseRunEnrollment,
                                course_run=course_run,
                                user_id=moved_user_id,
                            )
                            username = enrolled_enrollment.user.username
                            CourseRunEnrollment.objects.create(
                                user=enrolled_enrollment.user,
                                course_run=target_run,
                            )
                            enrolled_enrollment.delete()
                            messages.success(
                                request, f"Moved {username} to {target_title}."
                            )
            return redirect(
                "courses:course_run_enrollments",
                slug=slug,
                course_run_id=course_run_id,
            )

        # Check remove action.
        removed_id_str = request.POST.get("_remove_user_id")
        if removed_id_str:
            enrollment = get_object_or_404(
                CourseRunEnrollment,
                course_run=course_run,
                user_id=int(removed_id_str),
            )
            username = enrollment.user.username
            enrollment.delete()
            messages.success(
                request, f"Removed {username} from {title}."
            )
            return redirect(
                "courses:course_run_enrollments",
                slug=slug,
                course_run_id=course_run_id,
            )

        # Check enroll action.
        course_user_id_str = request.POST.get("course_user_id")
        if course_user_id_str:
            try:
                cu = CourseUser.objects.select_related("user").get(
                    id=int(course_user_id_str), course=course
                )
            except (CourseUser.DoesNotExist, ValueError):
                messages.error(request, "Participant not found.")
            else:
                if CourseRunEnrollment.objects.filter(
                    user=cu.user, course_run=course_run
                ).exists():
                    messages.warning(
                        request, f"{cu.user.username} is already enrolled in this run."
                    )
                else:
                    CourseRunEnrollment.objects.create(
                        user=cu.user,
                        course_run=course_run,
                    )
                    messages.success(
                        request, f"Enrolled {cu.user.username} in {title}."
                    )
            return redirect(
                "courses:course_run_enrollments",
                slug=slug,
                course_run_id=course_run_id,
            )

    return render(
        request,
        "courses/course_run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": None,
            "course_run": course_run,
            "enrollments": enrollments,
            "available_for_enrollment": available_for_enrollment,
            "all_course_runs": all_course_runs,
            "enrollment_counts": enrollment_counts,
        },
    )


def _compute_course_runs_counts_for_participants(participant_user_ids):
    """Return {user_id: count} for each user_id in the given set (non-Demo runs only)."""
    if not participant_user_ids:
        return {}
    enrollments = CourseRunEnrollment.objects.filter(
        user_id__in=participant_user_ids
    ).values_list("user_id", "course_run_id")
    user_run_sets = {}
    for uid, run_id in enrollments:
        user_run_sets.setdefault(uid, set()).add(run_id)
    if not user_run_sets:
        return {uid: 0 for uid in participant_user_ids}
    all_run_ids = set()
    for s in user_run_sets.values():
        all_run_ids.update(s)
    run_statuses = dict(
        CourseRun.objects.filter(id__in=all_run_ids).values_list("id", "status")
    )
    result = {}
    for uid, rids in user_run_sets.items():
        count = sum(1 for rid in rids if run_statuses.get(rid) != CourseRun.Status.DEMO)
        result[uid] = count
    return result
