"""
Instructor-specific views for course management.

All views in this file require instructor role, enforced by
@with_course_context(require_instructor=True).

The ctx object provides:
- ctx.course: The course being managed
- ctx.is_instructor: Always True in this file
- ctx.is_staff, ctx.is_superuser: Global permissions
"""

from __future__ import annotations

import contextlib
import csv
import json
import math
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Max, Prefetch, Q
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render

from .decorators import with_course_context
from .forms import CourseRunForm, CreateTestDatesForm
from .models import (
    Course,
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

if TYPE_CHECKING:
    from .context import CourseContext


@login_required
@with_course_context(require_instructor=True)
def instructor_dashboard(
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse:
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

    pace_breakdown: dict[str, int] = {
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
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse:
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
    request: HttpRequest, slug: str, request_id: int, ctx: CourseContext | None = None
) -> HttpResponseRedirect:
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
    request: HttpRequest, slug: str, request_id: int, ctx: CourseContext | None = None
) -> HttpResponseRedirect:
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
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse:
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
    request: HttpRequest, slug: str, course_user_id: int, ctx: CourseContext | None = None
) -> HttpResponseRedirect:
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
    request: HttpRequest, slug: str, course_user_id: int, ctx: CourseContext | None = None
) -> HttpResponseRedirect:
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
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    View and manage course runs.

    Lists all course runs with identity attributes, test date counts,
    enrollment counts, and provides filters for status and scope.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    # Get all runs for this course
    # Annotate enrollment count excluding staff users and demo runs
    non_staff_enrollments = Count(
        "enrollments__user",
        filter=~Q(enrollments__user__is_staff=True)
    )
    course_runs_qs = (
        CourseRun.objects.filter(course=course)
        .select_related("instructor")
        .annotate(num_test_dates=Count("test_dates"))
        .annotate(num_enrollments=non_staff_enrollments)
    )

    # Status filter
    status_filter = request.GET.get("status", "all")
    if status_filter and status_filter != "all":
        course_runs_qs = course_runs_qs.filter(status=status_filter)

    # Scope filter (My runs vs All runs)
    scope = request.GET.get("scope", "all")
    if scope == "my_runs":
        course_runs_qs = course_runs_qs.filter(instructor=request.user)

    # Sort: semester descending, study program ascending, course level ascending
    # Runs with null semester sort last
    from django.db.models import Case, IntegerField, Value, When

    has_semester = ~Q(semester__isnull=True) & ~Q(semester="")
    semester_sort = Case(
        When(has_semester, then=Value(0)),
        default=Value(1),
        output_field=IntegerField(),
    )
    course_runs_qs = course_runs_qs.annotate(_sem_sort=semester_sort).order_by(
        "_sem_sort",
        "-semester",
        "study_program",
        "course_level",
    )

    return render(
        request,
        "courses/manage_course_runs.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_runs": course_runs_qs,
            "status_filter": status_filter,
            "scope": scope,
            "current_user": request.user,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def create_course_run(
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse | HttpResponseRedirect:
    """
    Create a new course run.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if request.method == "POST":
        form = CourseRunForm(request.POST, course=course)
        if form.is_valid():
            # Parse excluded weeks
            excluded_weeks_list = []
            ew_str = form.cleaned_data.get("excluded_weeks", "")
            if ew_str.strip():
                try:
                    excluded_weeks_list = [
                        int(w.strip()) for w in ew_str.split(",") if w.strip()
                    ]
                except ValueError:
                    pass

            # Get instructor user if selected
            instructor_id = form.cleaned_data.get("instructor", "")
            instructor = None
            if instructor_id:
                try:
                    from accounts.models import User

                    instructor = User.objects.get(id=int(instructor_id))
                except (User.DoesNotExist, ValueError):
                    pass

            CourseRun.objects.create(
                course=course,
                title=form.cleaned_data["title"],
                semester=form.cleaned_data.get("semester") or None,
                study_program=form.cleaned_data.get("study_program") or None,
                course_level=form.cleaned_data.get("course_level") or None,
                instructor=instructor,
                status=form.cleaned_data.get("status", "active"),
                start_date=form.cleaned_data["start_date"],
                end_date=form.cleaned_data["end_date"],
                weeks=form.cleaned_data.get("weeks", 12),
                excluded_weeks=excluded_weeks_list,
                test_date_count=form.cleaned_data.get("test_date_count", 6),
            )
            messages.success(request, "Course run created.")
            return redirect(
                "courses:manage_course_runs",
                slug=course.slug,
            )
    else:
        form = CourseRunForm(course=course)

    return render(
        request,
        "courses/create_course_run.html",
        {
            "form": form,
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
        },
    )


@login_required
@with_course_context(require_instructor=True)
def edit_course_run(
    request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None
) -> HttpResponse | HttpResponseRedirect:
    """
    Edit an existing course run.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if request.method == "POST":
        form = CourseRunForm(
            request.POST, course=course, instance=course_run
        )
        if form.is_valid():
            # Parse excluded weeks
            excluded_weeks_list = []
            ew_str = form.cleaned_data.get("excluded_weeks", "")
            if ew_str.strip():
                try:
                    excluded_weeks_list = [
                        int(w.strip()) for w in ew_str.split(",") if w.strip()
                    ]
                except ValueError:
                    pass

            # Get instructor user if selected
            instructor_id = form.cleaned_data.get("instructor", "")
            instructor = None
            if instructor_id:
                try:
                    from accounts.models import User

                    instructor = User.objects.get(id=int(instructor_id))
                except (User.DoesNotExist, ValueError):
                    pass

            course_run.title = form.cleaned_data["title"]
            course_run.semester = form.cleaned_data.get("semester") or None
            course_run.study_program = (
                form.cleaned_data.get("study_program") or None
            )
            course_run.course_level = (
                form.cleaned_data.get("course_level") or None
            )
            course_run.instructor = instructor
            course_run.status = form.cleaned_data.get("status", "active")
            course_run.start_date = form.cleaned_data["start_date"]
            course_run.end_date = form.cleaned_data["end_date"]
            course_run.weeks = form.cleaned_data.get("weeks", 12)
            course_run.excluded_weeks = excluded_weeks_list
            course_run.test_date_count = form.cleaned_data.get("test_date_count", 6)
            course_run.save()
            messages.success(request, "Course run updated.")
            return redirect(
                "courses:manage_course_runs",
                slug=course.slug,
            )
    else:
        form = CourseRunForm(course=course, instance=course_run)

    return render(
        request,
        "courses/edit_course_run.html",
        {
            "form": form,
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_run": course_run,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def course_run_test_dates(
    request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    Display test dates for a specific course run.

    Shows the run's test dates in a table with recording results and
    exporting registrations actions. Offers generating new test dates.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    # Handle form submission for creating new test dates
    if request.method == "POST" and "first_date" in request.POST:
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
            messages.success(request, "Test dates created successfully.")
            return redirect(
                "courses:course_run_test_dates",
                slug=slug,
                course_run_id=course_run_id,
            )
    else:
        form = CreateTestDatesForm()

    test_dates = (
        TestDate.objects.filter(course_run=course_run)
        .prefetch_related(
            Prefetch(
                "registrations",
                queryset=TestRegistration.objects.select_related("user", "test").order_by(
                    "user__username"
                ),
            )
        ).order_by("scheduled_at")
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
    request: HttpRequest, slug: str, course_run_id: int, ctx: CourseContext | None = None
) -> HttpResponse | HttpResponseRedirect:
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
            messages.success(request, "Test dates created successfully.")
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
            "course_run_id": course_run_id,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def export_test_date_registrations(
    request: HttpRequest, slug: str, test_date_id: int, ctx: CourseContext | None = None
) -> HttpResponse:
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
    past_registrations_by_user: dict[int, list[TestRegistration]] = {}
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
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse:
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


@dataclass
class WeekScheduleCell:
    """A cell in the schedule grid showing what's due for a pace/run combination."""

    units: list[Unit]
    tests: list[Test]


@dataclass
class WeekRow:
    """A row in the schedule grid representing one calendar week."""

    week_number: int  # 1-based week number within course run
    sunday_date: date
    is_excluded: bool
    # Cells keyed by column name (e.g., "normal_1", "sprint", "marathon_2")
    cells: dict[str, WeekScheduleCell]


def _build_schedule_grid(
    course: Course, course_run: CourseRun
) -> tuple[list[WeekRow], list[str]]:
    """
    Build a grid showing what's due each week for each pace/run combination.

    The grid shows:
    - Rows: Calendar weeks of the specified course run
    - Columns: Different pace/run combinations
    - Cells: Units and tests due that week for that pace/run

    The schedule is calculated assuming all course runs have the same structure
    (same number of weeks, same excluded weeks) as the specified course run.

    Args:
        course: The course
        course_run: The specific course run to build the schedule for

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
    weeks: list[WeekRow] = []
    for week_num in range(1, weeks_per_run + 1):
        sunday_date = first_sunday + timedelta(days=(week_num - 1) * 7)
        is_excluded = week_num in excluded_weeks_set

        cells: dict[str, WeekScheduleCell] = {}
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
        week_mapping: list[tuple[int, int]] = []
        for run_idx in range(num_course_runs):
            for calendar_week in non_excluded_weeks:
                week_mapping.append((run_idx, calendar_week))

        # Distribute units across logical weeks
        # Marathon uses ceiling (more time per unit), others use floor
        # Also build a mapping of unit_id -> (run_idx, calendar_week) for test placement
        unit_week_mapping: dict[int, tuple[int, int]] = {}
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
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponse:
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


def _get_next_not_yet_passed_test(
    user: Any, course: Course
) -> Test | None:
    """
    Get the next not-yet-passed test for a participant in a course.

    A test is considered passed only if the participant has a recorded result
    where they attended and were graded as having passed.

    Returns the lowest-numbered test that hasn't been passed yet, or None
    if all tests have been passed (or no tests exist).
    """
    from courses.models import TestRegistration

    tests = list(Test.objects.filter(course=course).order_by("running_number"))

    # Get all registrations with results for this user in this course
    registrations = TestRegistration.objects.filter(
        user=user, test__course=course
    ).select_related("result", "test")

    # Build a lookup: test_id -> passed (bool or None)
    passed_tests: dict[int, bool] = {}
    for reg in registrations:
        if hasattr(reg, "result") and reg.result is not None:
            result = reg.result
            # A test is passed only if attended AND graded as passing
            if result.attended and result.passed == True:
                passed_tests[reg.test_id] = True
            else:
                passed_tests[reg.test_id] = False

    # Find the first test that hasn't been passed
    for test in tests:
        if not passed_tests.get(test.id, False):
            return test

    return None


@login_required
@with_course_context(require_instructor=True)
def add_participant_to_test_date(
    request: HttpRequest,
    slug: str,
    test_date_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """
    Add a walk-in participant to a test date.

    Registers a chosen participant for a chosen test at the given test date.
    Uses next not-yet-passed test as default if no specific test is chosen.
    """
    assert ctx is not None and request.method == "POST"
    course = ctx.course
    assert course is not None

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run__course=course
    )

    participant_id_str = request.POST.get("participant", "")
    test_id_str = request.POST.get("test_addition", "")

    if not participant_id_str:
        messages.error(request, "Please select a participant.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    try:
        from accounts.models import User

        participant = User.objects.get(id=int(participant_id_str))
    except (User.DoesNotExist, ValueError):
        messages.error(request, "Invalid participant selected.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    # Check participant is enrolled in the course
    if not CourseUser.objects.filter(
        user=participant, course=course, is_participant=True
    ).exists():
        messages.error(
            request,
            f"{participant.username} is not a participant of this course.",
        )
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    # Determine which test to register for
    target_test: Test | None = None
    if test_id_str:
        try:
            target_test = Test.objects.get(id=int(test_id_str), course=course)
        except (Test.DoesNotExist, ValueError):
            messages.error(request, "Invalid test selected.")
            return redirect(
                "courses:record_test_results",
                slug=slug,
                test_date_id=test_date_id,
            )
    else:
        # Default to next not-yet-passed test
        target_test = _get_next_not_yet_passed_test(participant, course)

    if target_test is None:
        messages.error(
            request,
            f"{participant.username} has no tests to register for "
            "(all passed or no tests available). Please select a specific test.",
        )
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    # Check for duplicate registration
    if TestRegistration.objects.filter(
        user=participant, test=target_test, test_date=test_date
    ).exists():
        messages.warning(
            request,
            f"{participant.username} is already registered for "
            f"{target_test.title} on this date.",
        )
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    # Create the registration
    TestRegistration.objects.create(
        user=participant, test=target_test, test_date=test_date
    )

    messages.success(
        request,
        f"{participant.username} registered for {target_test.title}.",
    )
    return redirect(
        "courses:record_test_results",
        slug=slug,
        test_date_id=test_date_id,
    )


@login_required
@with_course_context(require_instructor=True)
def change_registration_test(
    request: HttpRequest,
    slug: str,
    test_date_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """
    Change the test for an existing registration on a test date.

    The registration stays on the same test date; only the test changes.
    Any recorded result (score, pass/fail, attendance, notes) is preserved.
    """
    assert ctx is not None and request.method == "POST"
    course = ctx.course
    assert course is not None

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run__course=course
    )

    registration_id_str = request.POST.get("registration_id", "")
    new_test_id_str = request.POST.get("new_test_select", "")

    if not registration_id_str:
        messages.error(request, "No registration specified.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    try:
        registration = TestRegistration.objects.get(id=int(registration_id_str))
    except (TestRegistration.DoesNotExist, ValueError):
        messages.error(request, "Invalid registration.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    # Verify the registration is on this test date
    if registration.test_date_id != test_date.id:
        messages.error(request, "Registration not found for this test date.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    # Determine which test to change to
    target_test: Test | None = None
    if new_test_id_str:
        try:
            target_test = Test.objects.get(id=int(new_test_id_str), course=course)
        except (Test.DoesNotExist, ValueError):
            messages.error(request, "Invalid test selected.")
            return redirect(
                "courses:record_test_results",
                slug=slug,
                test_date_id=test_date_id,
            )
    else:
        # Default to next not-yet-passed test
        target_test = _get_next_not_yet_passed_test(registration.user, course)

    if target_test is None:
        messages.error(
            request,
            f"{registration.user.username} has no tests available "
            "(all passed). Please select a specific test.",
        )
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    # Check if this is the same test (no change needed)
    if target_test.id == registration.test_id:
        messages.info(
            request,
            f"{registration.user.username} is already registered for "
            f"{target_test.title} on this date.",
        )
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    # Check for duplicate registration with the new test
    if TestRegistration.objects.filter(
        user=registration.user, test=target_test, test_date=test_date
    ).exists():
        messages.warning(
            request,
            f"{registration.user.username} is already registered for "
            f"{target_test.title} on this date.",
        )
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    # Update the registration's test (preserves all other data including result)
    # The TestResult is linked to TestRegistration, not directly to Test,
    # so it stays intact when we change the test.
    old_test_title = registration.test.title
    registration.test = target_test
    registration.save(update_fields=["test"])

    messages.success(
        request,
        f"{registration.user.username} moved from {old_test_title} to "
        f"{target_test.title}.",
    )
    return redirect(
        "courses:record_test_results",
        slug=slug,
        test_date_id=test_date_id,
    )


@login_required
@with_course_context(require_instructor=True)
def record_test_results(
    request: HttpRequest,
    slug: str,
    test_date_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponse | HttpResponseRedirect:
    """
    Record or edit test results for all registrations on a test date.

    GET: Shows form pre-filled with existing results plus controls for
         adding walk-ins and changing registrations.
    POST: Creates or updates TestResult for each registration.

    Supports correction actions (add walk-in, change registration test) via
    separate forms that do not interfere with the grade grid save.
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

    # Get all course participants for the walk-in select
    course_participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .select_related("user")
        .order_by("user__username")
    )

    # Get all tests for the course
    all_tests = list(Test.objects.filter(course=course).order_by("running_number"))

    if request.method == "POST":
        # Check which type of action was submitted
        if "participant" in request.POST:
            # Walk-in addition
            return add_participant_to_test_date(request, slug, test_date_id, ctx)
        elif "registration_id" in request.POST:
            # Test change
            return change_registration_test(request, slug, test_date_id, ctx)
        else:
            # Grade save
            for reg in registrations:
                prefix = f"reg_{reg.id}"
                attended = request.POST.get(f"{prefix}_attended") == "on"
                percentage_str = request.POST.get(f"{prefix}_percentage", "").strip()
                passed_str = request.POST.get(f"{prefix}_passed", "")
                notes = request.POST.get(f"{prefix}_notes", "").strip()

                percentage: float | None = None
                if percentage_str:
                    with contextlib.suppress(ValueError):
                        parsed = float(percentage_str)
                        if 0 <= parsed <= 100:
                            percentage = parsed
                        else:
                            messages.error(
                                request,
                                f"Score for {reg.user.get_full_name() or reg.user.username} "
                                f"must be between 0 and 100. Got {percentage_str}. Saved value unchanged.",
                            )
                            continue

                passed: bool | None = None
                if passed_str == "true":
                    passed = True
                elif passed_str == "false":
                    passed = False
                else:
                    # Keep pass/fail unset if no explicit selection
                    passed = None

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

            messages.success(request, "Test results saved successfully.")
            return redirect(
                "courses:record_test_results",
                slug=slug,
                test_date_id=test_date_id,
            )

    # Build per-participant default test for change-test selects
    participant_next_tests: dict[str, int | None] = {}
    for cu in course_participants:
        student = cu.user
        next_test = _get_next_not_yet_passed_test(student, course)
        if next_test:
            participant_next_tests[student.username] = next_test.id

    # Build per-registered-participant default test (for change-test selects)
    reg_default_tests: dict[int, int | None] = {}
    for reg in registrations:
        participant_next_tests_val = _get_next_not_yet_passed_test(reg.user, course)
        if participant_next_tests_val:
            reg_default_tests[reg.id] = participant_next_tests_val.id

    # Determine which participants are NOT yet registered (for walk-in select)
    registered_user_ids = set(r.user_id for r in registrations)
    available_for_walkin = [
        cu for cu in course_participants
        if cu.user_id not in registered_user_ids
    ]

    return render(
        request,
        "courses/instructor/record_test_results.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "test_date": test_date,
            "registrations": registrations,
            "all_tests": all_tests,
            "available_for_walkin": available_for_walkin,
            "participant_next_tests": participant_next_tests,
            "reg_default_tests": reg_default_tests,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def course_run_overview(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponse:
    """
    Instructor overview for a specific course run.

    Shows exactly the participants enrolled in that run (not all participants
    of the underlying course), with their unit-completion, test-completion,
    failed test count, next unit/test, and overall Status badge.
    
    Supports CSV export via ?format=csv query parameter.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    from .services import ProgressCalculator

    # Get all participants enrolled in this specific run, excluding staff users
    enrolled_users = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .exclude(user__is_staff=True)
        .order_by("user__username")
    )
    
    # Get user IDs of enrolled users
    enrolled_user_ids = [e.user_id for e in enrolled_users]
    
    if not enrolled_user_ids:
        participants = []
    else:
        # Calculate progress for just these specific users
        calc = ProgressCalculator(course)
        all_participants = calc.get_instructor_overview()
        # Filter to only those enrolled in this specific run (and exclude staff)
        enrolled_user_set = set(enrolled_user_ids)
        participants = [p for p in all_participants if p.user_id in enrolled_user_set]

    # Pre-compute course runs count for each participant (total enrollments across course)
    enrollment_counts = (
        CourseRunEnrollment.objects.filter(
            user_id__in=enrolled_user_ids, course_run__course=course
        ).values("user_id").annotate(count=Count("id"))
    )
    course_runs_count_map: dict[int, int] = {
        item["user_id"]: item["count"] for item in enrollment_counts
    }

    # Handle CSV export
    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        filename = f"{course.slug}_{course_run.title}_overview.csv"
        filename = filename.replace(" ", "_")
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
            "Failed",
            "Next Unit",
            "Next Test",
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
                p.tests_failed,
                f"Unit {p.next_unit_number}" if p.next_unit_number else "",
                f"Test {p.next_test_number}" if p.next_test_number else "",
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
        "courses/course_run_overview.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "courserun_overview",
            "course_run": course_run,
            "participants": participants,
            "course_runs_count_map": course_runs_count_map,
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
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponse:
    """
    Manage enrollments for a specific course run.

    Shows participants enrolled in this run, allows enrolling new participants
    from the course participant pool, and removing existing enrollments.
    Only instructors can modify enrollments; non-instructors see the roster
    with no controls and a message explaining why.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    # Check if user has permission to modify enrollments
    can_modify_enrollments = ctx.is_instructor

    # Handle enrollment (POST with course_user_id)
    if request.method == "POST" and not can_modify_enrollments:
        messages.error(request, "Only instructors can change enrollments.")
        return redirect(
            "courses:course_run_enrollments",
            slug=slug,
            course_run_id=course_run_id,
        )

    if request.method == "POST" and "course_user_id" in request.POST:
        try:
            course_user = CourseUser.objects.get(
                id=int(request.POST["course_user_id"]),
                course=course,
                is_participant=True
            )
            # Check if already enrolled
            existing = CourseRunEnrollment.objects.filter(
                user=course_user.user, course_run=course_run
            ).exists()
            
            if not existing:
                # Determine next sequence number
                max_seq = CourseRunEnrollment.objects.filter(
                    user=course_user.user, course_run__course=course
                ).aggregate(max_seq=Max("sequence"))
                next_seq = (max_seq["max_seq"] or 0) + 1

                CourseRunEnrollment.objects.create(
                    user=course_user.user,
                    course_run=course_run,
                    sequence=next_seq,
                )
                messages.success(
                    request,
                    f"Enrolled {course_user.user.username} in {course_run.title}."
                )
            else:
                messages.info(
                    request,
                    f"{course_user.user.username} is already enrolled in this run."
                )
        except (CourseUser.DoesNotExist, ValueError):
            messages.error(request, "Invalid participant selected.")

        return redirect(
            "courses:course_run_enrollments",
            slug=slug,
            course_run_id=course_run_id,
        )

    # Handle removal (POST with unenroll_user_id)
    if request.method == "POST" and "unenroll_user_id" in request.POST:
        try:
            user_id = int(request.POST["unenroll_user_id"])
            enrollment = CourseRunEnrollment.objects.get(
                user_id=user_id, course_run=course_run
            )
            username = enrollment.user.username
            enrollment.delete()
            messages.success(
                request,
                f"Removed {username} from {course_run.title}."
            )
        except (CourseRunEnrollment.DoesNotExist, ValueError):
            messages.error(request, "Invalid enrollment.")

        return redirect(
            "courses:course_run_enrollments",
            slug=slug,
            course_run_id=course_run_id,
        )

    # Handle move (POST with target_run_id and move_user_id)
    if request.method == "POST" and "move_user_id" in request.POST:
        try:
            user_id = int(request.POST["move_user_id"])
            target_run_id = int(request.POST["target_run_id"])
            
            # Verify the user is enrolled in the current run
            enrollment = CourseRunEnrollment.objects.get(
                user_id=user_id, course_run=course_run
            )
            username = enrollment.user.username
            
            # Get target run
            target_run = CourseRun.objects.get(id=target_run_id, course=course)
            
            # Check if already enrolled in target run
            existing_in_target = CourseRunEnrollment.objects.filter(
                user_id=user_id, course_run=target_run
            ).exists()
            
            if not existing_in_target:
                # Delete enrollment from current run
                enrollment.delete()
                # Create enrollment in target run
                max_seq = CourseRunEnrollment.objects.filter(
                    user_id=user_id, course_run__course=course
                ).aggregate(max_seq=Max("sequence"))
                next_seq = (max_seq["max_seq"] or 0) + 1
                CourseRunEnrollment.objects.create(
                    user_id=user_id,
                    course_run=target_run,
                    sequence=next_seq,
                )
                messages.success(
                    request,
                    f"Moved {username} to {target_run.title}."
                )
            else:
                messages.info(
                    request,
                    f"{username} is already enrolled in {target_run.title}."
                )
        except (CourseRunEnrollment.DoesNotExist, CourseRun.DoesNotExist, ValueError):
            messages.error(request, "Invalid move operation.")

        return redirect(
            "courses:course_run_enrollments",
            slug=slug,
            course_run_id=course_run_id,
        )

    # Get enrollments for this run
    enrollments = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .order_by("user__username")
    )

    # Get all course participants not enrolled in this run
    all_participant_ids = set(
        CourseUser.objects.filter(
            course=course, is_participant=True
        ).values_list("user_id", flat=True)
    )
    enrolled_ids = set(e.user_id for e in enrollments)
    available_users = CourseUser.objects.filter(
        course=course,
        is_participant=True,
        user_id__in=all_participant_ids - enrolled_ids
    ).select_related("user").order_by("user__username")

    # Get all runs for this course (for move target selection)
    all_course_runs = CourseRun.objects.filter(course=course)

    # For each enrollment, compute:
    # 1. The set of run IDs they are already enrolled in (including current run)
    # 2. Candidate runs for move (all other runs minus those they're enrolled in, minus current run)
    enrollments_with_move_options: list[tuple[CourseRunEnrollment, list[CourseRun]]] = []
    enrollment_user_ids = [e.user_id for e in enrollments]
    if enrollment_user_ids:
        # Get all enrollments for these users across this course
        user_course_enrollments = (
            CourseRunEnrollment.objects.filter(
                user_id__in=enrollment_user_ids, course_run__course=course
            )
        )
        # Build map: user_id -> set of run IDs they're enrolled in
        user_enrolled_runs: dict[int, set[int]] = {}
        for ue in user_course_enrollments:
            if ue.user_id not in user_enrolled_runs:
                user_enrolled_runs[ue.user_id] = set()
            user_enrolled_runs[ue.user_id].add(ue.course_run_id)

        # Get IDs of all runs in the course for quick lookup
        all_run_ids = set(all_course_runs.values_list("id", flat=True))

        for enrollment in enrollments:
            user_id = enrollment.user_id
            already_enrolled_in = user_enrolled_runs.get(user_id, set())
            # Candidate runs: all runs minus current run minus runs user is enrolled in
            candidate_run_ids = (all_run_ids - {course_run.id}) - already_enrolled_in
            candidate_runs = list(
                CourseRun.objects.filter(id__in=candidate_run_ids).order_by("id")
            )
            enrollments_with_move_options.append((enrollment, candidate_runs))
    else:
        enrollments_with_move_options = []

    return render(
        request,
        "courses/course_run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "courserun_enrollments",
            "course_run": course_run,
            "enrollments": enrollments,
            "enrollments_with_move_options": enrollments_with_move_options,
            "available_users": available_users,
            "can_modify_enrollments": can_modify_enrollments,
        },
    )
