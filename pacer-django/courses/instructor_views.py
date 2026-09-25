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
from django.db.models import Count, Prefetch, Q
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


def _get_instructor_active_runs(course: Course, user_id: int) -> list[CourseRun]:
    """Get active course runs where the user is the assigned instructor."""
    return (
        CourseRun.objects.filter(
            course=course,
            status='active',
            instructor_id=user_id
        )
        .order_by('-start_date')
    )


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
            "instructor_active_runs": _get_instructor_active_runs(course, request.user.id),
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
            "instructor_active_runs": _get_instructor_active_runs(ctx.course, request.user.id),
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
            "instructor_active_runs": _get_instructor_active_runs(ctx.course, request.user.id),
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
    course_runs_qs = (
        CourseRun.objects.filter(course=course)
        .select_related("instructor")
        .annotate(num_test_dates=Count("test_dates"))
        .annotate(num_enrollments=Count("enrollments"))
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
            "active_tab": "manage_courseruns",
            "course_runs": course_runs_qs,
            "status_filter": status_filter,
            "scope": scope,
            "current_user": request.user,
            "instructor_active_runs": _get_instructor_active_runs(course, request.user.id),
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
            "active_tab": "manage_courseruns",
            "instructor_active_runs": _get_instructor_active_runs(course, request.user.id),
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
            "active_tab": "manage_courseruns",
            "course_run": course_run,
            "instructor_active_runs": _get_instructor_active_runs(course, request.user.id),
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
            "active_tab": "manage_courseruns",
            "course_run": course_run,
            "test_dates": test_dates,
            "form": form,
            "instructor_active_runs": _get_instructor_active_runs(course, request.user.id),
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
            "active_tab": "manage_courseruns",
            "course_run_id": course_run_id,
            "instructor_active_runs": _get_instructor_active_runs(ctx.course, request.user.id),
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
            "active_tab": "manage_courseruns",
            "weeks": weeks,
            "columns": columns,
            "course_run": course_run,
            "instructor_active_runs": _get_instructor_active_runs(course, request.user.id),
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
    Instructor overview of participants enrolled in a specific course run.

    Shows a table with participant data including:
    - Name and email
    - Unit and test completion with percentages
    - Failed tests count
    - Next unit and test
    - Overall status (On track / Behind / At risk)

    Supports CSV export via ?format=csv query parameter.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    # Get enrollments for this specific run
    run_enrollments = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .order_by("user__username")
    )
    enrolled_user_ids = [e.user_id for e in run_enrollments]

    # Build participant overview data scoped to this run
    from courses.models import TestRegistration, UnitProgress

    calc = ProgressCalculator(course)

    if not enrolled_user_ids:
        participants = []
    else:
        # Get all course users for these participants
        course_users = CourseUser.objects.filter(
            course=course,
            user_id__in=enrolled_user_ids,
            is_participant=True
        ).select_related("user")

        participants = _build_run_participants(
            calc, course_users, [course_run]
        )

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
            "Failed",
            "Next Unit",
            "Next Test",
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
            "active_tab": "manage_courseruns",
            "course_run": course_run,
            "participants": participants,
            "stats": {
                "total": total,
                "green": green_count,
                "yellow": yellow_count,
                "red": red_count,
            },
            "instructor_active_runs": _get_instructor_active_runs(course, request.user.id),
        },
    )


@login_required
@with_course_context(require_instructor=True)
def course_run_enrollments(
    request: HttpRequest,
    slug: str,
    course_run_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponse:
    """
    Manage enrollments for a specific course run.

    Shows participants enrolled in this run with options to:
    - Enroll new participants (from course participant pool)
    - Remove existing enrollments
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    # Handle enrollment form submission
    if request.method == "POST" and "enroll_participant" in request.POST:
        course_user_id = request.POST.get("course_user_id")
        if course_user_id:
            try:
                course_user = CourseUser.objects.get(
                    id=int(course_user_id),
                    course=course,
                    is_participant=True
                )
                # Check if already enrolled in this run
                existing = CourseRunEnrollment.objects.filter(
                    user=course_user.user, course_run=course_run
                ).exists()
                if not existing:
                    CourseRunEnrollment.objects.create(
                        user=course_user.user, course_run=course_run
                    )
                    messages.success(
                        request,
                        f"Enrolled {course_user.user.username} in {course_run.title}."
                    )
                else:
                    messages.warning(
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

    # Handle removal form submission
    if request.method == "POST" and "remove_participant" in request.POST:
        enrollment_id = request.POST.get("enrollment_id")
        if enrollment_id:
            try:
                enrollment = CourseRunEnrollment.objects.get(
                    id=int(enrollment_id), course_run=course_run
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

    # Get enrollments for this run
    run_enrollments = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .order_by("user__username")
    )

    # Get course participants NOT enrolled in this run (for enrollment select)
    all_participants = (
        CourseUser.objects.filter(
            course=course, is_participant=True
        ).select_related("user")
    )
    enrolled_user_ids = set(e.user_id for e in run_enrollments)
    available_for_enrollment = [
        cu for cu in all_participants if cu.user_id not in enrolled_user_ids
    ]

    return render(
        request,
        "courses/course_run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_courseruns",
            "course_run": course_run,
            "enrolled_participants": run_enrollments,
            "available_for_enrollment": available_for_enrollment,
            "instructor_active_runs": _get_instructor_active_runs(course, request.user.id),
        },
    )


def _build_run_participants(
    calc: ProgressCalculator,
    course_users,
    runs: list[CourseRun],
) -> list:
    """
    Build participant overview rows for a specific run's enrolled participants.

    Args:
        calc: ProgressCalculator instance
        course_users: QuerySet of CourseUser objects
        runs: List of CourseRuns to base schedule on (for this spec, just one run)

    Returns:
        List of participant data dicts with all required fields
    """
    from courses.models import Test, TestRegistration, Unit, UnitProgress

    participants = list(course_users)
    if not participants:
        return []

    participant_ids = [p.user_id for p in participants]

    # Load all units and tests
    units = list(Unit.objects.filter(course=calc.course).order_by("running_number"))
    tests = list(Test.objects.filter(course=calc.course).order_by("running_number"))

    # Batch load all unit progress records
    all_progress = UnitProgress.objects.filter(
        unit__course=calc.course, user_id__in=participant_ids
    )
    progress_lookup: dict[tuple[int, int], UnitProgress] = {
        (p.user_id, p.unit_id): p for p in all_progress
    }

    # Batch load all test registrations with results
    all_registrations = TestRegistration.objects.filter(
        test__course=calc.course,
        user_id__in=participant_ids,
    ).select_related("result", "test", "test_date")

    # Build lookups for test data: {user_id: {test_id: registration}}
    registration_lookup: dict[int, dict[int, TestRegistration]] = {}
    for reg in all_registrations:
        if reg.user_id not in registration_lookup:
            registration_lookup[reg.user_id] = {}
        existing = registration_lookup[reg.user_id].get(reg.test_id)
        if existing is None or (reg.test_date and existing.test_date and
                                reg.test_date.scheduled_at > existing.test_date.scheduled_at):
            registration_lookup[reg.user_id][reg.test_id] = reg

    # Get pace for each user
    pace_by_user: dict[int, str] = {cu.user_id: cu.pace or "normal" for cu in participants}

    from django.utils import timezone
    now = timezone.now()

    results = []
    for cu in participants:
        user = cu.user
        pace = pace_by_user.get(user.id, "normal")

        # Build schedules for this single run
        unit_schedule = calc._build_schedule(pace, runs=runs)
        test_schedule = calc._build_test_schedule(pace, runs=runs)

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

            if due_date and due_date >= now:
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

            is_passed = reg and hasattr(reg, "result") and reg.result and reg.result.passed
            is_failed = reg and hasattr(reg, "result") and reg.result and not reg.result.passed

            if is_failed:
                tests_failed += 1

            if due_date and due_date >= now:
                tests_due += 1
                if is_passed:
                    tests_completed += 1
                elif not reg:
                    overdue_tests += 1

            if not is_passed and next_test_number is None:
                next_test_number = test.running_number
                next_test_title = test.title

        # Determine overall status
        from courses.services.progress import ParticipantStatus

        if overdue_units >= 4 or overdue_tests >= 2:
            status = ParticipantStatus.RED
        elif overdue_units >= 2 or overdue_tests >= 1:
            status = ParticipantStatus.YELLOW
        else:
            status = ParticipantStatus.GREEN

        from courses.services.progress import ParticipantOverviewRow

        results.append(
            ParticipantOverviewRow(
                user_id=user.id,
                username=user.username,
                first_name=user.first_name,
                last_name=user.last_name,
                email=user.email,
                pace=pace,
                earliest_course_run=None,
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

    GET: Shows form pre-filled with existing results.
    POST: Creates or updates TestResult for each registration.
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

    return render(
        request,
        "courses/instructor/record_test_results.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_courseruns",
            "test_date": test_date,
            "registrations": registrations,
            "instructor_active_runs": _get_instructor_active_runs(course, request.user.id),
        },
    )
